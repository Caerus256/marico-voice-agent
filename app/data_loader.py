"""Schema-resilient, hot-reloadable Excel loader with dynamic pack parsing and multi-row history aggregation."""

from __future__ import annotations

import re
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl

from app.config import EXCEL_PATH


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or str(val).strip() == "":
        return default
    return int(round(float(val)))


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or str(val).strip() == "":
        return default
    number = float(val)
    if not math.isfinite(number):
        raise ValueError("Numeric workbook values must be finite")
    return number


def _to_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    return str(val).strip()


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _col(row: dict[str, Any], *aliases: str, default: Any = None) -> Any:
    """Resolve column value by normalized header aliases."""
    norm_map = {_norm_key(k): v for k, v in row.items()}
    for alias in aliases:
        nk = _norm_key(alias)
        if nk in norm_map and norm_map[nk] is not None and str(norm_map[nk]).strip() != "":
            return norm_map[nk]
    return default


def parse_pack_measure(pack_size: str) -> tuple[float | None, str | None]:
    """Parse pack size string (e.g. '500 ml', '1 litre', '1 kg', '250 g') into normalized amount & base UOM."""
    text = (pack_size or "").strip().lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ml|l|litre|litres|liter|liters|g|gm|gms|grams|kg|pcs|pc|piece|pieces|pack|sachet)", text)
    if not m:
        return None, None
    val = float(m.group(1))
    unit = m.group(2)
    if unit == "ml":
        return val, "ml"
    if unit in {"l", "litre", "litres", "liter", "liters"}:
        return val * 1000.0, "ml"
    if unit in {"g", "gm", "gms", "grams"}:
        return val, "g"
    if unit == "kg":
        return val * 1000.0, "g"
    return val, "unit"


def parse_selling_unit_multiplier(selling_unit: str) -> tuple[int, str | None]:
    """Parse multi-unit pack expressions like '5-litre pack' -> (5, 'litre')."""
    text = (selling_unit or "").strip().lower()
    m = re.search(r"(\d+)\s*[-\s]*(litre|liter|l|kg|ml|g)\s*(?:pack|jar|bottle|can|bag)?", text)
    if m:
        mult = int(m.group(1))
        uom = m.group(2)
        if uom in {"l", "liter"}:
            uom = "litre"
        return max(1, mult), uom
    return 1, None


@dataclass
class Retailer:
    retailer_id: str
    retailer_name: str
    city: str
    state: str
    preferred_language: str
    outlet_type: str
    retailer_segment: str
    distributor_id: str
    synthetic_contact_id: str
    estimated_monthly_sales_inr: float


@dataclass
class ProductSKU:
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    category: str
    mrp_inr: float
    distributor_billing_price_inr: float
    selling_unit: str
    moq_units: int

    @property
    def normalized_amount(self) -> float | None:
        amt, _ = parse_pack_measure(self.pack_size)
        return amt

    @property
    def base_uom(self) -> str | None:
        _, uom = parse_pack_measure(self.pack_size)
        return uom

    @property
    def pack_multiplier(self) -> tuple[int, str | None]:
        return parse_selling_unit_multiplier(self.selling_unit)

    @property
    def retail_margin_inr(self) -> float:
        return round(self.mrp_inr - self.distributor_billing_price_inr, 2)

    @property
    def retail_margin_pct(self) -> float:
        if self.mrp_inr <= 0:
            return 0.0
        return round(((self.mrp_inr - self.distributor_billing_price_inr) / self.mrp_inr) * 100, 1)


@dataclass
class PurchaseRecord:
    transaction_id: str
    retailer_id: str
    sku_id: str
    order_date: str
    last_order_quantity_units: int
    previous_order_quantity_units: int
    average_monthly_quantity_units: int
    days_since_last_order: int


@dataclass
class InventoryRecord:
    distributor_id: str
    sku_id: str
    available_stock_units: int
    stock_status: str
    last_updated: str


@dataclass
class RetailerPreference:
    retailer_id: str
    preferred_calling_window: str
    preferred_language: str
    preferred_brands: list[str]
    purchase_frequency_days: int
    typical_order_value_inr: float
    cross_sell_opportunity: str
    do_not_call_flag: bool
    synthesized: bool = False


@dataclass
class CallScenario:
    scenario_id: str
    scenario_name: str
    retailer_statement_or_setup: str
    expected_agent_behaviour: str
    pass_criteria: str


class MaricoDataStore:
    """In-memory relational index over any conforming GT Excel workbook with live reload & overrides."""

    def __init__(self, excel_path: Path = EXCEL_PATH) -> None:
        self._persistence = None
        self.dataset_key = ""
        self.excel_path = Path(excel_path)
        self.dataset_name = self.excel_path.name
        self.retailers: dict[str, Retailer] = {}
        self.products: dict[str, ProductSKU] = {}
        self._product_id_index: dict[str, str] = {}
        self.purchase_history: list[PurchaseRecord] = []
        self.history_by_retailer: dict[str, list[PurchaseRecord]] = {}
        self.inventory: dict[tuple[str, str], InventoryRecord] = {}
        self.preferences: dict[str, RetailerPreference] = {}
        self.scenarios: list[CallScenario] = []

        self._stock_overrides: dict[tuple[str, str], int] = {}
        self._dnc_overrides: dict[str, bool] = {}

        self._load()

    def _find_sheet_name(self, wb: openpyxl.Workbook, *aliases: str) -> str | None:
        sheet_map = {_norm_key(s): s for s in wb.sheetnames}
        for alias in aliases:
            nk = _norm_key(alias)
            if nk in sheet_map:
                return sheet_map[nk]
        return None

    def _read_sheet_dicts(self, wb: openpyxl.Workbook, *aliases: str) -> list[dict[str, Any]]:
        name = self._find_sheet_name(wb, *aliases)
        if not name:
            return []
        ws = wb[name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [_to_str(h) for h in rows[0]]
        records: list[dict[str, Any]] = []
        for row in rows[1:]:
            if all(v is None or str(v).strip() == "" for v in row):
                continue
            padded = list(row) + [None] * max(0, len(headers) - len(row))
            records.append(dict(zip(headers, padded)))
        return records

    def _clear_all(self) -> None:
        self.retailers.clear()
        self.products.clear()
        self._product_id_index.clear()
        self.purchase_history.clear()
        self.history_by_retailer.clear()
        self.inventory.clear()
        self.preferences.clear()
        self.scenarios.clear()
        self._stock_overrides.clear()
        self._dnc_overrides.clear()

    def load_workbook_path(self, excel_path: Path, dataset_name: str | None = None) -> dict[str, Any]:
        """Hot-reload the entire store in place from a new .xlsx file."""
        candidate = MaricoDataStore(Path(excel_path))
        if not candidate.retailers or not candidate.products:
            raise ValueError("Workbook must have non-empty retailer and product sheets")
        candidate.dataset_name = dataset_name or candidate.excel_path.name
        persistence = self._persistence
        if persistence:
            persistence.bind_store(candidate)
        self.__dict__.update(candidate.__dict__)
        return {"dataset_name": self.dataset_name, "summary": self.dataset_summary()}

    def _compute_days_since(self, raw_days: Any, order_date_str: str) -> int:
        if raw_days is not None and str(raw_days).strip() != "":
            return _to_int(raw_days, 15)
        if order_date_str:
            for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
                try:
                    dt = datetime.strptime(order_date_str[:10], fmt).replace(tzinfo=timezone.utc)
                    return max(0, (datetime.now(timezone.utc) - dt).days)
                except ValueError:
                    continue
        return 15

    def _load(self) -> None:
        wb = openpyxl.load_workbook(self.excel_path, read_only=True, data_only=True)
        try:
            for r in self._read_sheet_dicts(wb, "Retailer_Master", "Retailers", "Outlets"):
                rid = _to_str(_col(r, "Retailer_ID", "Outlet_ID", "ID"))
                if not rid:
                    continue
                obj = Retailer(
                    retailer_id=rid,
                    retailer_name=_to_str(_col(r, "Retailer_Name", "Outlet_Name", "Shop_Name", "Name"), rid),
                    city=_to_str(_col(r, "City", "Town"), ""),
                    state=_to_str(_col(r, "State", "Region"), ""),
                    preferred_language=_to_str(_col(r, "Preferred_Language", "Language"), "English"),
                    outlet_type=_to_str(_col(r, "Outlet_Type", "Store_Type", "Type"), "General Store"),
                    retailer_segment=_to_str(_col(r, "Retailer_Segment", "Segment", "Tier"), "Medium"),
                    distributor_id=_to_str(_col(r, "Distributor_ID", "Dist_ID"), "D001"),
                    synthetic_contact_id=_to_str(_col(r, "Synthetic_Contact_ID", "Contact_ID", "Phone"), ""),
                    estimated_monthly_sales_inr=_to_float(
                        _col(r, "Estimated_Monthly_Sales_INR", "Estimated_Monthly_Sales", "Monthly_Sales_INR", "Monthly_Sales"),
                        50000.0,
                    ),
                )
                self.retailers[obj.retailer_id] = obj
                self.history_by_retailer[obj.retailer_id] = []

            for p in self._read_sheet_dicts(wb, "Product_Master", "Products", "SKU_Master", "Catalog"):
                sid = _to_str(_col(p, "SKU_ID", "Product_ID", "Item_ID"))
                if not sid:
                    continue
                mrp = _to_float(_col(p, "MRP_INR", "MRP"), 0.0)
                billing = _to_float(
                    _col(
                        p,
                        "Distributor_Billing_Price_INR",
                        "Distributor_Billing_Price",
                        "Billing_Price_INR",
                        "Billing_Price",
                        "PTR_INR",
                        "PTR",
                        "Price",
                    ),
                    mrp,
                )
                obj = ProductSKU(
                    sku_id=sid,
                    brand=_to_str(_col(p, "Brand"), "Generic"),
                    product_name=_to_str(_col(p, "Product_Name", "SKU_Name", "Item_Name", "Name"), sid),
                    pack_size=_to_str(_col(p, "Pack_Size", "Size", "Pack"), ""),
                    category=_to_str(_col(p, "Category"), "General"),
                    mrp_inr=mrp if mrp > 0 else billing,
                    distributor_billing_price_inr=billing,
                    selling_unit=_to_str(_col(p, "Selling_Unit", "Unit", "UOM"), "piece"),
                    moq_units=max(1, _to_int(_col(p, "MOQ_Units", "MOQ", "Min_Order_Qty"), 1)),
                )
                self.products[obj.sku_id] = obj
                self._product_id_index[obj.sku_id.upper()] = obj.sku_id

            # Aggregate multiple rows per (Retailer_ID, SKU_ID) if raw transaction logs are supplied
            grouped_history: dict[tuple[str, str], list[PurchaseRecord]] = {}
            for idx, h in enumerate(self._read_sheet_dicts(wb, "Purchase_History", "Transactions", "Order_History"), start=1):
                rid = _to_str(_col(h, "Retailer_ID", "Outlet_ID"))
                raw_sid = _to_str(_col(h, "SKU_ID", "Product_ID", "Item_ID"))
                sid = self._product_id_index.get(raw_sid.upper(), raw_sid)
                if not rid or not sid:
                    continue
                order_date = _to_str(_col(h, "Order_Date", "Date"), "")
                last_q = _to_int(
                    _col(h, "Last_Order_Quantity_Units", "Last_Order_Quantity", "Order_Quantity", "Quantity", "Qty"),
                    1,
                )
                prev_q = _to_int(
                    _col(h, "Previous_Order_Quantity_Units", "Previous_Order_Quantity"),
                    last_q,
                )
                avg_q = _to_int(
                    _col(h, "Average_Monthly_Quantity_Units", "Average_Monthly_Quantity", "Avg_Monthly_Qty"),
                    last_q,
                )
                days = self._compute_days_since(
                    _col(h, "Days_Since_Last_Order", "Days_Since_Last_Purchase"),
                    order_date,
                )
                rec = PurchaseRecord(
                    transaction_id=_to_str(_col(h, "Transaction_ID", "Txn_ID"), f"T{idx:05d}"),
                    retailer_id=rid,
                    sku_id=sid,
                    order_date=order_date,
                    last_order_quantity_units=last_q,
                    previous_order_quantity_units=prev_q,
                    average_monthly_quantity_units=avg_q,
                    days_since_last_order=days,
                )
                grouped_history.setdefault((rid, sid), []).append(rec)

            for (rid, sid), recs in grouped_history.items():
                if len(recs) == 1:
                    agg = recs[0]
                else:
                    recs_sorted = sorted(recs, key=lambda r: (r.days_since_last_order, r.order_date))
                    latest = recs_sorted[0]
                    second = recs_sorted[1]
                    mean_q = round(sum(r.last_order_quantity_units for r in recs) / len(recs))
                    agg = PurchaseRecord(
                        transaction_id=latest.transaction_id,
                        retailer_id=rid,
                        sku_id=sid,
                        order_date=latest.order_date,
                        last_order_quantity_units=latest.last_order_quantity_units,
                        previous_order_quantity_units=second.last_order_quantity_units,
                        average_monthly_quantity_units=mean_q,
                        days_since_last_order=latest.days_since_last_order,
                    )
                self.purchase_history.append(agg)
                self.history_by_retailer.setdefault(rid, []).append(agg)

            for d in self._read_sheet_dicts(wb, "Distributor_Inventory", "Inventory", "Stock"):
                did = _to_str(_col(d, "Distributor_ID", "Dist_ID"), "D001")
                raw_sid = _to_str(_col(d, "SKU_ID", "Product_ID", "Item_ID"))
                sid = self._product_id_index.get(raw_sid.upper(), raw_sid)
                if not sid:
                    continue
                qty = _to_int(_col(d, "Available_Stock_Units", "Available_Stock", "Stock_Units", "Stock", "Inventory"), 0)
                status = _to_str(_col(d, "Stock_Status", "Status"), "Out of stock" if qty <= 0 else ("Low stock" if qty <= 15 else "Available"))
                obj = InventoryRecord(
                    distributor_id=did,
                    sku_id=sid,
                    available_stock_units=qty,
                    stock_status=status,
                    last_updated=_to_str(_col(d, "Last_Updated", "Updated_At"), ""),
                )
                self.inventory[(obj.distributor_id, obj.sku_id)] = obj

            for pref in self._read_sheet_dicts(wb, "Retailer_Preferences", "Preferences"):
                rid = _to_str(_col(pref, "Retailer_ID", "Outlet_ID"))
                if not rid:
                    continue
                ret = self.retailers.get(rid)
                brands_raw = _to_str(_col(pref, "Preferred_Brands", "Brands"), "")
                brands = [b.strip() for b in brands_raw.split(",") if b.strip()]
                dnc_raw = _to_str(_col(pref, "Do_Not_Call_Flag", "Do_Not_Call", "DNC"), "no").lower()
                obj = RetailerPreference(
                    retailer_id=rid,
                    preferred_calling_window=_to_str(_col(pref, "Preferred_Calling_Window", "Calling_Window"), "10:00-19:00"),
                    preferred_language=_to_str(_col(pref, "Preferred_Language", "Language"), ret.preferred_language if ret else "English"),
                    preferred_brands=brands,
                    purchase_frequency_days=max(1, _to_int(_col(pref, "Purchase_Frequency_Days", "Frequency_Days"), 15)),
                    typical_order_value_inr=_to_float(_col(pref, "Typical_Order_Value_INR", "Typical_Order_Value"), 0.0),
                    cross_sell_opportunity=_to_str(_col(pref, "Cross_Sell_Opportunity", "Cross_Sell"), ""),
                    do_not_call_flag=dnc_raw in {"yes", "true", "1", "y"},
                    synthesized=False,
                )
                self.preferences[obj.retailer_id] = obj

            # Synthesize default preferences for any retailer missing from Retailer_Preferences
            for rid, ret in self.retailers.items():
                if rid not in self.preferences:
                    bought_brands = sorted(
                        {
                            self.products[h.sku_id].brand
                            for h in self.history_by_retailer.get(rid, [])
                            if h.sku_id in self.products
                        }
                    )
                    self.preferences[rid] = RetailerPreference(
                        retailer_id=rid,
                        preferred_calling_window="10:00-19:00",
                        preferred_language=ret.preferred_language,
                        preferred_brands=bought_brands,
                        purchase_frequency_days=15,
                        typical_order_value_inr=0.0,
                        cross_sell_opportunity="",
                        do_not_call_flag=False,
                        synthesized=True,
                    )

            for cs in self._read_sheet_dicts(wb, "Call_Scenarios", "Scenarios"):
                sc_id = _to_str(_col(cs, "Scenario_ID", "ID"))
                if not sc_id:
                    continue
                self.scenarios.append(
                    CallScenario(
                        scenario_id=sc_id,
                        scenario_name=_to_str(_col(cs, "Scenario_Name", "Name"), sc_id),
                        retailer_statement_or_setup=_to_str(_col(cs, "Retailer_Statement_or_Setup", "Setup", "Statement"), ""),
                        expected_agent_behaviour=_to_str(_col(cs, "Expected_Agent_Behaviour", "Expected_Behaviour"), ""),
                        pass_criteria=_to_str(_col(cs, "Pass_Criteria", "Criteria"), ""),
                    )
                )
        finally:
            wb.close()

    def get_product(self, sku_id: str) -> ProductSKU | None:
        if not sku_id:
            return None
        canonical = self._product_id_index.get(sku_id.strip().upper(), sku_id.strip())
        return self.products.get(canonical)

    def available_languages(self) -> list[str]:
        langs = {r.preferred_language for r in self.retailers.values() if r.preferred_language}
        return sorted(langs)

    def available_brands(self) -> list[str]:
        return sorted({p.brand for p in self.products.values() if p.brand})

    def get_stock(self, distributor_id: str, sku_id: str) -> int:
        canonical = self._product_id_index.get(sku_id.strip().upper(), sku_id.strip())
        key = (distributor_id, canonical)
        if self._persistence:
            return self._persistence.stock(self.dataset_key, distributor_id, canonical)
        if key in self._stock_overrides:
            return self._stock_overrides[key]
        rec = self.inventory.get(key)
        return rec.available_stock_units if rec else 0

    def get_stock_status(self, distributor_id: str, sku_id: str) -> str:
        qty = self.get_stock(distributor_id, sku_id)
        if qty <= 0:
            return "Out of stock"
        if qty <= 15:
            return "Low stock"
        return "Available"

    def set_stock_override(self, distributor_id: str, sku_id: str, new_qty: int) -> int:
        canonical = self._product_id_index.get(sku_id.strip().upper(), sku_id.strip())
        qty = max(0, int(new_qty))
        if self._persistence:
            self._persistence.set_stock(self.dataset_key, distributor_id, canonical, qty)
        self._stock_overrides[(distributor_id, canonical)] = qty
        return qty

    def deduct_stock(self, distributor_id: str, sku_id: str, qty: int) -> int:
        canonical = self._product_id_index.get(sku_id.strip().upper(), sku_id.strip())
        current = self.get_stock(distributor_id, canonical)
        updated = max(0, current - max(0, int(qty)))
        self._stock_overrides[(distributor_id, canonical)] = updated
        return updated

    def is_do_not_call(self, retailer_id: str) -> bool:
        if self._persistence:
            return self._persistence.is_dnc(self.dataset_key, retailer_id)
        if retailer_id in self._dnc_overrides:
            return self._dnc_overrides[retailer_id]
        pref = self.preferences.get(retailer_id)
        return pref.do_not_call_flag if pref else False

    def set_dnc_flag(self, retailer_id: str, flag: bool) -> None:
        if self._persistence:
            self._persistence.set_dnc(self.dataset_key, retailer_id, flag)
        self._dnc_overrides[retailer_id] = bool(flag)

    def reset_overrides(self) -> None:
        if self._persistence:
            self._persistence.reset_state(self)
        self._stock_overrides.clear()
        self._dnc_overrides.clear()

    def dataset_summary(self) -> dict[str, int]:
        return {
            "retailers": len(self.retailers),
            "products": len(self.products),
            "purchase_history": len(self.purchase_history),
            "distributor_inventory": len(self.inventory),
            "preferences": len(self.preferences),
            "scenarios": len(self.scenarios),
        }
