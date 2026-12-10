"""Transactional prototype journal; JSON remains an export, never the source of truth."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.config import OMS_RECORDS_PATH


class StockConflict(Exception):
    def __init__(self, sku_id: str, available: int):
        self.sku_id, self.available = sku_id, available
        super().__init__(f"Stock for {sku_id} changed to {available}; revise and read back again.")


class OMSRecordSink:
    _locks: dict[str, threading.RLock] = {}
    _guard = threading.Lock()

    def __init__(self, path: Path = OMS_RECORDS_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = self.path.with_suffix(".sqlite3")
        self.export_warning: str | None = None
        with self._guard:
            self.lock = self._locks.setdefault(str(self.db_path.resolve()), threading.RLock())
        with self.lock:
            legacy = []
            if not self.db_path.exists() and self.path.exists():
                # Fail closed: never silently replace damaged historical orders with an empty list.
                try:
                    legacy = json.loads(self.path.read_text(encoding="utf-8"))
                    if not isinstance(legacy, list) or not all(isinstance(r, dict) for r in legacy):
                        raise ValueError("Expected a list of records")
                except (OSError, ValueError) as exc:
                    raise RuntimeError(f"Cannot recover {self.path.name}: preserve it and restore valid JSON or its SQLite journal.") from exc
            with self._db() as db:
                db.executescript("""
                    PRAGMA journal_mode=DELETE;
                    CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
                    CREATE TABLE IF NOT EXISTS records (record_key TEXT PRIMARY KEY, dataset TEXT NOT NULL, payload TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS call_outcomes (session TEXT PRIMARY KEY, dataset TEXT NOT NULL, payload TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS datasets (id TEXT PRIMARY KEY);
                    CREATE TABLE IF NOT EXISTS stock (dataset TEXT, distributor TEXT, sku TEXT, quantity INTEGER CHECK(quantity >= 0), PRIMARY KEY(dataset,distributor,sku));
                    CREATE TABLE IF NOT EXISTS dnc (dataset TEXT, retailer TEXT, value INTEGER, PRIMARY KEY(dataset,retailer));
                    CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, dataset TEXT, payload TEXT);
                    CREATE TABLE IF NOT EXISTS requests (session TEXT, request TEXT, payload TEXT, PRIMARY KEY(session,request));
                """)
                if not db.execute("SELECT 1 FROM settings WHERE name='initial_import_complete'").fetchone():
                    if not legacy and self.path.exists():
                        try:
                            value = json.loads(self.path.read_text(encoding="utf-8"))
                            if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
                                raise ValueError("Invalid records export")
                            legacy = value
                        except (OSError, ValueError):
                            if not db.execute("SELECT COUNT(*) FROM records").fetchone()[0]:
                                raise RuntimeError("Cannot recover historical orders from the journal or JSON; preserve both files.")
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        for record in legacy:
                            self._insert(db, record, "")
                        db.execute("INSERT INTO settings VALUES ('initial_import_complete','1')")
                        db.execute("COMMIT")
                    except Exception:
                        db.execute("ROLLBACK")
                        raise
            if self.path.exists():
                try:
                    json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    shutil.copy2(self.path, self.path.with_name(self.path.name + ".corrupt-" + uuid.uuid4().hex[:8]))
            self._export()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.db_path, timeout=5, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        try:
            yield db
        finally:
            db.close()

    @staticmethod
    def _key(record):
        kind = record.get("record_type", "record")
        if kind == "OMS_SALES_ORDER" and record.get("session_id"):
            return "order:" + record["session_id"]
        identity = next((record[k] for k in ("order_id", "callback_id", "ticket_id", "insight_id") if record.get(k)), None)
        return kind + ":" + str(identity or hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest())

    def _insert(self, db, record, dataset):
        db.execute("INSERT OR IGNORE INTO records VALUES (?,?,?)", (self._key(record), dataset, json.dumps(record, ensure_ascii=False)))

    @property
    def records(self):
        with self._db() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT payload FROM records ORDER BY rowid")]

    def records_for_dataset(self, dataset_key: str | None) -> list[dict[str, Any]]:
        """Return only OMS/CRM records belonging to the active workbook dataset (prevents cross-workbook leaks)."""
        with self._db() as db:
            if dataset_key:
                rows = db.execute("SELECT payload FROM records WHERE dataset=? ORDER BY rowid", (dataset_key,)).fetchall()
            else:
                rows = db.execute("SELECT payload FROM records ORDER BY rowid").fetchall()
            return [json.loads(row[0]) for row in rows]

    def _flush(self):
        temporary = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps(self.records, indent=2, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def call_outcomes_for_dataset(self, dataset_key):
        with self._db() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM call_outcomes WHERE dataset=? ORDER BY rowid", (dataset_key,))]

    def _export_outcomes(self):
        with self._db() as db:
            records = [json.loads(row[0]) for row in db.execute("SELECT payload FROM call_outcomes ORDER BY rowid")]
        path = self.path.with_name(self.path.stem + "_call_outcomes.json")
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _export(self):
        try:
            self._flush()
            self._export_outcomes()
            self.export_warning = None
        except OSError:
            # The transaction is durable; export failure must not undo or repeat a committed order.
            self.export_warning = "Orders are saved in SQLite; the JSON export could not be refreshed."

    def append(self, record):
        with self.lock, self._db() as db:
            self._insert(db, record, "")
            self._export()

    def bind_store(self, store):
        key = hashlib.sha256(store.excel_path.read_bytes()).hexdigest()
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                fresh = db.execute("INSERT OR IGNORE INTO datasets VALUES (?)", (key,)).rowcount
                if fresh:
                    for (did, sku), item in store.inventory.items():
                        qty = store._stock_overrides.get((did, sku), item.available_stock_units)
                        db.execute("INSERT INTO stock VALUES (?,?,?,?)", (key, did, sku, qty))
                    for rid, pref in store.preferences.items():
                        db.execute("INSERT INTO dnc VALUES (?,?,?)", (key, rid, int(pref.do_not_call_flag)))
                    # Adopt historical JSON once. Subsequent datasets have their own inventory and DNC state.
                    for row in db.execute("SELECT record_key,payload FROM records WHERE dataset='' ").fetchall():
                        record = json.loads(row[1])
                        if record.get("retailer_id") not in store.retailers:
                            continue
                        if record.get("record_type") == "OMS_SALES_ORDER":
                            for item in record.get("line_items", []):
                                db.execute("UPDATE stock SET quantity=MAX(0,quantity-?) WHERE dataset=? AND distributor=? AND sku=?",
                                           (int(item["quantity_units"]), key, record["distributor_id"], item["sku_id"]))
                        if record.get("record_type") == "DNC_PREFERENCE_UPDATE":
                            db.execute("INSERT OR REPLACE INTO dnc VALUES (?,?,1)", (key, record["retailer_id"]))
                        db.execute("UPDATE records SET dataset=? WHERE record_key=?", (key, row[0]))
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        store._persistence, store.dataset_key = self, key

    def stock(self, dataset, distributor, sku):
        with self._db() as db:
            row = db.execute("SELECT quantity FROM stock WHERE dataset=? AND distributor=? AND sku=?", (dataset, distributor, sku)).fetchone()
            return int(row[0]) if row else 0

    def set_stock(self, dataset, distributor, sku, quantity):
        with self.lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO stock VALUES (?,?,?,?)", (dataset, distributor, sku, quantity))

    def is_dnc(self, dataset, retailer):
        with self._db() as db:
            row = db.execute("SELECT value FROM dnc WHERE dataset=? AND retailer=?", (dataset, retailer)).fetchone()
            return bool(row and row[0])

    def set_dnc(self, dataset, retailer, value):
        with self.lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO dnc VALUES (?,?,?)", (dataset, retailer, int(value)))

    def reset_state(self, store):
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM stock WHERE dataset=?", (store.dataset_key,))
                db.execute("DELETE FROM dnc WHERE dataset=?", (store.dataset_key,))
                db.executemany("INSERT INTO stock VALUES (?,?,?,?)", [(store.dataset_key,did,sku,r.available_stock_units) for (did,sku),r in store.inventory.items()])
                db.executemany("INSERT INTO dnc VALUES (?,?,?)", [(store.dataset_key,rid,int(p.do_not_call_flag)) for rid,p in store.preferences.items()])
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise

    def commit(self, store, session, records=(), request_id=None, response=None):
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for record in records:
                    existing = db.execute("SELECT payload FROM records WHERE record_key=?", (self._key(record),)).fetchone()
                    if existing:
                        record.clear()
                        record.update(json.loads(existing[0]))
                        continue
                    if record.get("record_type") == "OMS_SALES_ORDER":
                        for item in record["line_items"]:
                            row = db.execute("SELECT quantity FROM stock WHERE dataset=? AND distributor=? AND sku=?", (store.dataset_key, session.distributor_id, item["sku_id"])).fetchone()
                            available = int(row[0]) if row else 0
                            if item["quantity_units"] > available:
                                raise StockConflict(item["sku_id"], available)
                        for item in record["line_items"]:
                            db.execute("UPDATE stock SET quantity=quantity-? WHERE dataset=? AND distributor=? AND sku=?", (item["quantity_units"], store.dataset_key, session.distributor_id, item["sku_id"]))
                    if record.get("record_type") == "DNC_PREFERENCE_UPDATE":
                        db.execute("INSERT OR REPLACE INTO dnc VALUES (?,?,1)", (store.dataset_key, session.retailer_id))
                    self._insert(db, record, store.dataset_key)
                outcome = session.call_outcome_record()
                if outcome is not None:
                    db.execute("INSERT OR IGNORE INTO call_outcomes VALUES (?,?,?)", (session.session_id, store.dataset_key, json.dumps(outcome, ensure_ascii=False)))
                db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?,?)", (session.session_id, store.dataset_key, json.dumps(session.to_storage(), ensure_ascii=False)))
                if response is not None and request_id:
                    response["session"] = session.snapshot()
                    db.execute("INSERT OR IGNORE INTO requests VALUES (?,?,?)", (session.session_id, request_id, json.dumps(response, ensure_ascii=False)))
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
            if records or outcome is not None:
                self._export()

    def cached_response(self, session_id, request_id):
        if not request_id:
            return None
        with self._db() as db:
            row = db.execute("SELECT payload FROM requests WHERE session=? AND request=?", (session_id, request_id)).fetchone()
            return json.loads(row[0]) if row else None

    def restore_sessions(self, store):
        from app.state_machine import CallSession
        with self._db() as db:
            return [CallSession.from_storage(json.loads(r[0])) for r in db.execute("SELECT payload FROM sessions WHERE dataset=?", (store.dataset_key,))]

    def reset_demo(self, store):
        """Back up the journal, then atomically reset generated data for this dataset."""
        from datetime import datetime, timezone
        directory = self.path.parent / "reset_backups" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6])
        with self.lock, self._db() as db:
            directory.mkdir(parents=True)
            with sqlite3.connect(directory / self.db_path.name) as backup:
                db.backup(backup)
            dataset = store.dataset_key
            counts = {table: db.execute("SELECT COUNT(*) FROM " + table + " WHERE dataset=?", (dataset,)).fetchone()[0]
                      for table in ("records", "sessions", "call_outcomes")}
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM requests WHERE session IN (SELECT id FROM sessions WHERE dataset=?)", (dataset,))
                for table in ("records", "sessions", "call_outcomes", "stock", "dnc"):
                    db.execute("DELETE FROM " + table + " WHERE dataset=?", (dataset,))
                db.executemany("INSERT INTO stock VALUES (?,?,?,?)", [(dataset,did,sku,r.available_stock_units) for (did,sku),r in store.inventory.items()])
                db.executemany("INSERT INTO dnc VALUES (?,?,?)", [(dataset,rid,int(p.do_not_call_flag)) for rid,p in store.preferences.items()])
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
            store._stock_overrides.clear()
            store._dnc_overrides.clear()
            self._export()
        return {"cleared": counts, "backup_path": str(directory), "dataset": dataset}

    def clear(self):
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for table in ("records", "requests", "sessions", "call_outcomes"):
                db.execute("DELETE FROM " + table)
            db.execute("COMMIT")
            self._export()
