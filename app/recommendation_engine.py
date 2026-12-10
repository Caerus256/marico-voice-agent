"""Pre-call prioritization, stock-safe replenishment, and catalog-agnostic cross-sell engine."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from app.data_loader import MaricoDataStore, ProductSKU, PurchaseRecord, parse_pack_measure

SEGMENT_WEIGHTS: dict[str, float] = {
    "High": 1.3,
    "Medium": 1.1,
    "Rural / Semi-urban": 1.0,
    "Low": 0.9,
}

CROSS_SELL_STOP_WORDS = {
    "replenishment", "cross", "sell", "opportunity", "trade", "up", "to", "from",
    "and", "or", "the", "a", "an", "for", "with", "clear", "no",
}


INTERCHANGEABLE_CATEGORIES = {"edible oil", "coconut oil"}


class RecommendationEngine:
    """Deterministic business logic for call eligibility, replenishment, and cross-sell."""

    def __init__(self, store: MaricoDataStore, record_sink=None) -> None:
        self.store = store
        self.record_sink = record_sink

    def purchase_history(self, retailer_id: str) -> list[PurchaseRecord]:
        """Overlay verified OMS purchases; drafts and other datasets are not purchases."""
        history = {h.sku_id: h for h in self.store.history_by_retailer.get(retailer_id, [])}
        if self.record_sink is None:
            return list(history.values())
        records = self.record_sink.records_for_dataset(getattr(self.store, "dataset_key", None))
        orders = []
        now = datetime.now(timezone.utc)
        for order in records:
            if (order.get("retailer_id") != retailer_id or order.get("record_type") != "OMS_SALES_ORDER"
                    or order.get("confirmation_status") != "CONFIRMED"):
                continue
            try:
                occurred = datetime.fromisoformat(str(order.get("timestamp") or "").replace("Z", "+00:00"))
                occurred = occurred.replace(tzinfo=occurred.tzinfo or timezone.utc)
            except ValueError:
                continue
            if occurred > now:
                continue
            orders.append((occurred, order))
        for occurred, order in sorted(orders, key=lambda pair: pair[0]):
            for line in order.get("line_items") or []:
                sid, quantity = line.get("sku_id"), line.get("quantity_units")
                if sid not in self.store.products or type(quantity) is not int or quantity <= 0:
                    continue
                previous = history.get(sid)
                if previous:
                    try:
                        previous_date = datetime.fromisoformat(previous.order_date.replace("Z", "+00:00"))
                        if occurred < previous_date.replace(tzinfo=previous_date.tzinfo or timezone.utc):
                            continue
                    except ValueError:
                        pass
                    history[sid] = replace(previous, transaction_id=order.get("order_id") or "",
                        order_date=occurred.isoformat(), last_order_quantity_units=quantity,
                        previous_order_quantity_units=previous.last_order_quantity_units,
                        days_since_last_order=max(0, (now - occurred).days))
                else:
                    history[sid] = PurchaseRecord(order.get("order_id") or "", retailer_id, sid,
                        occurred.isoformat(), quantity, 0, 0, max(0, (now - occurred).days))
        return list(history.values())

    @staticmethod
    def parse_calling_window(window: str) -> tuple[int, int]:
        """Parse 'HH:MM-HH:MM' into (start_hour, end_hour)."""
        try:
            start_s, end_s = window.split("-")
            return int(start_s.split(":")[0]), int(end_s.split(":")[0])
        except Exception:
            return 10, 19

    @classmethod
    def compute_callback_schedule(
        cls,
        preferred_time_text: str,
        calling_window: str = "10:00-19:00",
        simulated_hour: int = 11,
        prior_attempts: int = 0,
        cutoff_buffer_min: int = 15,
        default_delay_min: int = 30,
        max_attempts: int = 3,
        now_epoch_ms: int | None = None,
        day_offset: int | None = None,
        target_weekday: str | None = None,
        target_hour_24: int | None = None,
        target_minute: int | None = None,
        relative_delay_minutes: int | None = None,
    ) -> dict[str, Any]:
        """Compute window-aware callback timing with pre-close cutoff buffer and daily max redial cap.

        - Enforces a minimum 15-minute cooldown buffer (default 30 min when no exact time is given).
        - Protects a 15-minute pre-close cutoff buffer before `calling_window` ends; if a relative
          redial would spill past `window_end - cutoff_buffer_min`, rolls cleanly to the next
          preferred window (`Tomorrow start + 15 min`).
        - Respects an explicit clock time requested by the retailer (e.g., "after 5 PM"), flagging
          whether it falls inside or outside their normal window.
        - Enforces a maximum automated redial cap (`max_attempts = 3`) before recommending TSM handoff.
        """
        import time as _time

        start_h, end_h = cls.parse_calling_window(calling_window)
        start_min = start_h * 60
        end_min = end_h * 60
        cutoff_min = max(start_min, end_min - cutoff_buffer_min)
        now_min = simulated_hour * 60
        now_ms = int(_time.time() * 1000) if now_epoch_ms is None else now_epoch_ms
        attempt_number = prior_attempts + 1
        max_reached = attempt_number >= max_attempts

        raw = (preferred_time_text or "").strip()
        low = raw.lower()
        # Normalize non-ASCII Indic digits to ASCII for parsing
        norm = "".join(str(int(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in low)

        # Finding 8: Distinguish N-day offsets, weekdays, and day-after-tomorrow (+2 days) BEFORE tomorrow (+1 day)!
        day_after_terms = (
            "day after tomorrow", "two days from now", "in 2 days", "after 2 days", "2 days later",
            "parso", "parson", "परसों", "परवा", "પરમદિવસે",
            "ఎల్లుండి", "நாளை மறுநாள்", "ನಾಡಿದ್ದು", "മറ്റന്നാൾ",
            "পরশু", "ପରଦିନ", "পৰহি", "ਪਰਸੋਂ",
        )
        tomorrow_terms = (
            "tomorrow", "next day", "kal", "कल", "రేపు", "நாளை", "ನಾಳೆ", "നാളെ",
            "उद्या", "આવતીકાલે", "আগামীকাল", "ଆସନ୍ତାକାଲି", "কাইলৈ", "ਕੱਲ੍ਹ",
        )
        m_days = re.search(
            r"\b(\d{1,2})\s*(?:days?|दिन|दिवस|రోజుల|రోజు|நாட்கள்|நாள்|ದಿನ|ദിവസം|দিন|ଦିନ|ਦਿਨ)\b",
            norm,
        )
        weekday_display = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        weekday_canon = tuple(w.lower() for w in weekday_display)
        weekday_synonyms: tuple[tuple[str, ...], ...] = (
            ("monday", "somvar", "somwar", "सोमवार", "సోమవారం", "திங்கள்", "சோமவாரம்", "ಸೋಮವಾರ", "തിങ്കൾ", "തിങ്കളാഴ്ച", "સોમવાર", "সোমবার", "ସୋମବାର", "সোমবাৰ", "ਸੋਮਵਾਰ"),
            ("tuesday", "mangalvar", "mangalwar", "मंगलवार", "मंगळवार", "మంగళవారం", "செவ்வாய்", "ಮಂಗಳವಾರ", "ചൊവ്വ", "મંગળવાર", "মঙ্গলবার", "ମଙ୍ଗଳବାର", "মঙলবাৰ", "ਮੰਗਲਵਾਰ"),
            ("wednesday", "budhvar", "budhwar", "बुधवार", "బుధవారం", "புதன்", "ಬುಧವಾರ", "ബുധൻ", "બુધવાર", "বুধবার", "ବୁଧବାର", "বুধবাৰ", "ਬੁੱਧਵਾਰ"),
            ("thursday", "guruvar", "guruwar", "brihaspativar", "veervar", "गुरुवार", "बृहस्पतिवार", "वीरवार", "గురువారం", "வியாழன்", "ಗುರುವಾರ", "വ്യാഴം", "ગુરુવાર", "বৃহস্পতিবার", "ଗୁରୁବାର", "বৃহস্পতিবাৰ", "ਵੀਰਵਾਰ"),
            ("friday", "shukravar", "shukrawar", "शुक्रवार", "శుక్రవారం", "வெள்ளி", "ಶುಕ್ರವಾರ", "വെള്ളി", "શુક્રવાર", "শুক্রবার", "ଶୁକ୍ରବାର", "শুক্ৰবাৰ", "ਸ਼ੁੱਕਰਵਾਰ"),
            ("saturday", "shanivar", "shaniwar", "शनिवार", "శనివారం", "சனி", "ಶನಿವಾರ", "ശനി", "શનિવાર", "শনিবার", "ଶନିବାର", "শনিবাৰ", "ਸ਼ਨੀਵਾਰ"),
            ("sunday", "ravivar", "raviwar", "itvaar", "रविवार", "इतवार", "ఆదివారం", "ஞாயிறு", "ಭಾನುವಾರ", "ഞായർ", "રવિવાર", "রবিবার", "ରବିବାର", "দেওবাৰ", "ਐਤਵਾਰ"),
        )
        # Prefer LLM-supplied canonical weekday / day_offset / clock / relative delay (language-agnostic);
        # fall back to text parsing only when structured arguments are not supplied (e.g. offline mode).
        matched_wd: int | None = None
        if isinstance(target_weekday, str) and target_weekday.strip().lower() in weekday_canon:
            matched_wd = weekday_canon.index(target_weekday.strip().lower())
        else:
            for idx, syns in enumerate(weekday_synonyms):
                for term in syns:
                    if term.isascii():
                        if re.search(rf"\b{re.escape(term)}\b", norm):
                            matched_wd = idx
                            break
                    elif term in norm:
                        matched_wd = idx
                        break
                if matched_wd is not None:
                    break
        if matched_wd is not None:
            from datetime import datetime, timedelta, timezone
            ist = timezone(timedelta(hours=5, minutes=30))
            today_wd = datetime.fromtimestamp(now_ms / 1000.0, tz=ist).weekday()
            diff = (matched_wd - today_wd) % 7
            day_offset_resolved = diff if diff > 0 else 7
        elif isinstance(day_offset, int) and not isinstance(day_offset, bool) and 0 <= day_offset <= 30:
            day_offset_resolved = day_offset
        elif any(k in norm for k in day_after_terms):
            day_offset_resolved = 2
        elif m_days and 1 <= int(m_days.group(1)) <= 30:
            day_offset_resolved = int(m_days.group(1))
        elif "next week" in norm or "अगले हफ्ते" in norm or "వచ్చే వారం" in norm:
            day_offset_resolved = 7
        elif any(k in norm for k in tomorrow_terms):
            day_offset_resolved = 1
        else:
            day_offset_resolved = 0
        day_offset = day_offset_resolved
        is_tomorrow = day_offset >= 1
        explicit_clock_min: int | None = None
        relative_delay_min: int | None = None
        if isinstance(target_hour_24, int) and not isinstance(target_hour_24, bool) and 0 <= target_hour_24 <= 23:
            mm_val = int(target_minute) if (isinstance(target_minute, int) and not isinstance(target_minute, bool) and 0 <= target_minute <= 59) else 0
            explicit_clock_min = target_hour_24 * 60 + mm_val
        elif isinstance(relative_delay_minutes, int) and not isinstance(relative_delay_minutes, bool) and 1 <= relative_delay_minutes <= 240 and day_offset == 0:
            relative_delay_min = max(15, min(relative_delay_minutes, 240))

        # 1. Check explicit relative duration ("30 mins", "half an hour", "1 hour", "आधे घंटे") when not already structured
        if explicit_clock_min is None and relative_delay_min is None:
            m_min = re.search(
                r"\b(\d{1,3})\s*(?:min|mins|minute|minutes|మినిట్స్|నిమిష|मिनट|நிமிட|ನಿಮಿಷ|മിനിറ്റ്|मिनिटे|મિનિટ|মিনিট)\b",
                norm,
            )
            m_hr = re.search(
                r"\b(\d{1,2})\s*(?:hr|hrs|hour|hours|గంట|घंट|மணி|ಗಂಟೆ|മണിക്കൂർ|तास|કલાક|ঘণ্টা)\b",
                norm,
            )
            # Note: in Telugu "5 గంటలకు" means "at 5 o'clock" (clock time!), NOT "in 5 hours", especially with day/evening cues.
            is_clock_gantalu = bool(
                m_hr and (day_offset > 0 or any(k in norm for k in ("గంటలకు", "గంటలకి", "సాయంత్రం", "ఉదయం", "మధ్యాహ్నం", "evening", "morning", "afternoon", "शाम", "सुबह", "दोपहर")))
            )
            if m_min and day_offset == 0:
                relative_delay_min = max(15, min(int(m_min.group(1)), 240))
            elif m_hr and day_offset == 0 and not is_clock_gantalu:
                relative_delay_min = max(15, min(int(m_hr.group(1)) * 60, 240))
            elif day_offset == 0 and any(k in norm for k in ("half an hour", "half hour", "आधे घंटे", "అరగంట", "அரை மணி", "ಅರ್ಧ ಗಂಟೆ")):
                relative_delay_min = 30

        # 2. Check explicit clock time ("5 PM", "17:30", "after 5", "शाम 5 बजे", "సాయంత్రం 5 గంటలకు", "সন্ধিয়া 5 বজাত")
        if explicit_clock_min is None and relative_delay_min is None:
            m_clock = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", norm)
            if m_clock:
                hh = int(m_clock.group(1))
                mm = int(m_clock.group(2) or 0)
                ampm = m_clock.group(3).replace(".", "")
                if ampm == "pm" and hh < 12:
                    hh += 12
                elif ampm == "am" and hh == 12:
                    hh = 0
                if 0 <= hh <= 23 and 0 <= mm <= 59:
                    explicit_clock_min = hh * 60 + mm
            else:
                m_24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", norm)
                if m_24:
                    explicit_clock_min = int(m_24.group(1)) * 60 + int(m_24.group(2))
                else:
                    m_baje = re.search(r"(\d{1,2})\s*(?:बजे|गंट|గంట|மணி|ಗಂಟೆ|മണി|वाजता|વાગ્યે|টায়|ଟା|বজাত|ਵਜੇ|o'?clock)", norm)
                    if not m_baje:
                        m_baje = re.search(r"\b(?:at|after|around|by)\s+(\d{1,2})\b", norm)
                    if m_baje:
                        hh = int(m_baje.group(1))
                        is_pm_cue = any(k in norm for k in ("evening", "afternoon", "शाम", "दोपहर", "సాయంత్రం", "మధ్యాహ్నం", "மாலை", "ಸಂಜೆ", "വൈകുന്നേരം", "संध्याकाळी", "સાંજે", "বিকেল", "সন্ধ্যা", "সন্ধিয়া", "ਸ਼ਾਮ"))
                        if is_pm_cue and 1 <= hh < 12:
                            hh += 12
                        elif hh < 9:
                            hh += 12
                        if 0 <= hh <= 23:
                            explicit_clock_min = hh * 60

        rolled_to_next_day = day_offset >= 1
        within_preferred_window = True
        buffer_note = ""

        if explicit_clock_min is not None:
            target_min = explicit_clock_min
            within_preferred_window = start_min <= target_min <= cutoff_min
            effective_day_offset = day_offset
            if effective_day_offset == 0 and target_min <= now_min:
                effective_day_offset = 1
                rolled_to_next_day = True
            delay_min = (effective_day_offset * 24 * 60) + (target_min - now_min)
            hh, mm = divmod(target_min % (24 * 60), 60)
            clock_str = f"{hh:02d}:{mm:02d}"
            if matched_wd is not None and effective_day_offset >= 1:
                day_name = weekday_display[matched_wd]
                scheduled_display = f"{day_name} {clock_str}"
                buffer_note = f"Scheduled for {day_name} at {clock_str} as requested (window {calling_window})."
            elif effective_day_offset == 2:
                scheduled_display = f"Day after tomorrow {clock_str}"
                buffer_note = f"Scheduled for day after tomorrow at {clock_str} as requested (window {calling_window})."
            elif effective_day_offset >= 1:
                scheduled_display = f"Tomorrow {clock_str}" if effective_day_offset == 1 else f"In {effective_day_offset} days {clock_str}"
                buffer_note = f"Scheduled for {scheduled_display} as requested (window {calling_window})."
            elif within_preferred_window:
                scheduled_display = f"{clock_str} (in {delay_min}m)" if delay_min <= 180 else clock_str
                buffer_note = f"Within preferred {calling_window} window ({cutoff_buffer_min}m pre-close cutoff at {cutoff_min // 60:02d}:{cutoff_min % 60:02d})."
            else:
                scheduled_display = f"{clock_str} (Retailer requested)"
                buffer_note = f"Retailer-consented time outside usual {calling_window} window."
        else:
            delay_min = relative_delay_min if relative_delay_min is not None else default_delay_min
            if day_offset >= 1:
                target_min = start_min + 15
                if any(k in norm for k in ("evening", "शाम", "సాయంత్రం", "மாலை", "ಸಂಜೆ", "সন্ধিয়া")):
                    target_min = max(start_min + 15, min(17 * 60 + 15, cutoff_min))
                rolled_to_next_day = True
                delay_min = day_offset * 24 * 60 + (target_min - now_min)
                hh, mm = divmod(target_min, 60)
                day_label = (
                    weekday_display[matched_wd] if matched_wd is not None
                    else "Day after tomorrow" if day_offset == 2
                    else "Tomorrow" if day_offset == 1
                    else f"In {day_offset} days"
                )
                scheduled_display = f"{day_label} {hh:02d}:{mm:02d}"
                buffer_note = f"Scheduled inside {day_label}'s {calling_window} window (+15m opening buffer)."
            else:
                target_min = now_min + delay_min
                if target_min < start_min:
                    target_min = start_min + 15
                    delay_min = target_min - now_min
                    hh, mm = divmod(target_min, 60)
                    scheduled_display = f"{hh:02d}:{mm:02d} (in {delay_min}m)"
                    buffer_note = f"Queued for {calling_window} opening (+15m buffer)."
                elif target_min <= cutoff_min:
                    hh, mm = divmod(target_min, 60)
                    scheduled_display = f"{hh:02d}:{mm:02d} (in {delay_min}m)"
                    buffer_note = f"{delay_min}m buffer — fits before {cutoff_min // 60:02d}:{cutoff_min % 60:02d} cutoff ({cutoff_buffer_min}m before {end_h:02d}:00 close)."
                else:
                    # Exceeds preferred window cutoff -> roll to next preferred window!
                    rolled_to_next_day = True
                    target_min = start_min + 15
                    delay_min = 24 * 60 - now_min + target_min
                    hh, mm = divmod(target_min, 60)
                    scheduled_display = f"Tomorrow {hh:02d}:{mm:02d}"
                    buffer_note = (
                        f"Adding {relative_delay_min or default_delay_min}m passes the {cutoff_min // 60:02d}:{cutoff_min % 60:02d} cutoff "
                        f"({cutoff_buffer_min}m before {end_h:02d}:00); rolled to tomorrow {hh:02d}:{mm:02d}."
                    )

        if max_reached:
            buffer_note += f" Max redial limit ({attempt_number}/{max_attempts}) reached — hand off to human rep if unanswered."

        return {
            "scheduled_at_display": scheduled_display,
            "delay_minutes": max(1, int(delay_min)),
            "next_call_at_epoch_ms": now_ms + max(1, int(delay_min)) * 60 * 1000,
            "preferred_calling_window": calling_window,
            "window_cutoff_time": f"{cutoff_min // 60:02d}:{cutoff_min % 60:02d}",
            "cutoff_buffer_minutes": cutoff_buffer_min,
            "within_preferred_window": within_preferred_window,
            "rolled_to_next_day": rolled_to_next_day,
            "attempt_number": attempt_number,
            "max_attempts": max_attempts,
            "max_attempts_reached": max_reached,
            "buffer_note": buffer_note,
        }

    def evaluate_call_eligibility(
        self,
        retailer_id: str,
        simulated_hour: int | None = None,
        allow_dnc_override: bool = False,
        allow_window_override: bool = False,
    ) -> dict[str, Any]:
        retailer = self.store.retailers.get(retailer_id)
        if not retailer:
            return {"eligible": False, "block_reason": "UNKNOWN_RETAILER"}

        pref = self.store.preferences.get(retailer_id)
        dnc = self.store.is_do_not_call(retailer_id)
        window_str = pref.preferred_calling_window if pref else "10:00-19:00"
        start_h, end_h = self.parse_calling_window(window_str)
        window_match = True if simulated_hour is None else (start_h <= simulated_hour < end_h)

        history = self.purchase_history(retailer_id)
        max_days = max((h.days_since_last_order for h in history), default=0)
        freq = max(pref.purchase_frequency_days if pref else 15, 1)
        overdue_ratio = max_days / freq
        seg_w = SEGMENT_WEIGHTS.get(retailer.retailer_segment, 1.0)
        sales_log = math.log10(max(retailer.estimated_monthly_sales_inr, 10.0))
        urgency_score = round(overdue_ratio * seg_w * sales_log, 2)

        if dnc and not allow_dnc_override:
            return {
                "eligible": False,
                "do_not_call": True,
                "block_reason": "DO_NOT_CALL_FLAG",
                "window_match": window_match,
                "preferred_calling_window": window_str,
                "urgency_score": urgency_score,
            }

        if not window_match and not allow_window_override:
            return {"eligible": False, "do_not_call": dnc, "block_reason": "OUTSIDE_CALLING_WINDOW",
                    "window_match": False, "preferred_calling_window": window_str, "urgency_score": urgency_score}

        return {
            "eligible": True,
            "do_not_call": dnc,
            "dnc_overridden": bool(dnc and allow_dnc_override),
            "block_reason": None,
            "window_match": window_match,
            "preferred_calling_window": window_str,
            "urgency_score": urgency_score,
        }

    def get_prioritized_call_queue(self, simulated_hour: int | None = None) -> list[dict[str, Any]]:
        queue: list[dict[str, Any]] = []
        for rid, ret in self.store.retailers.items():
            elig = self.evaluate_call_eligibility(rid, simulated_hour=simulated_hour)
            pref = self.store.preferences.get(rid)
            queue.append(
                {
                    "retailer_id": rid,
                    "retailer_name": ret.retailer_name,
                    "city": ret.city,
                    "state": ret.state,
                    "preferred_language": ret.preferred_language,
                    "outlet_type": ret.outlet_type,
                    "retailer_segment": ret.retailer_segment,
                    "distributor_id": ret.distributor_id,
                    "estimated_monthly_sales_inr": ret.estimated_monthly_sales_inr,
                    "cross_sell_opportunity": pref.cross_sell_opportunity if pref else "",
                    **elig,
                }
            )

        queue.sort(
            key=lambda x: (
                1 if x["eligible"] else 0,
                1 if x["window_match"] else 0,
                x["urgency_score"],
            ),
            reverse=True,
        )
        return queue

    def find_in_stock_substitutes(
        self, distributor_id: str, sku: ProductSKU, limit: int = 3
    ) -> list[dict[str, Any]]:
        """Prefer stocked pack variants of the same product before other category items."""
        candidates: list[tuple[int, int, float, int, ProductSKU]] = []
        for cand in self.store.products.values():
            if cand.sku_id == sku.sku_id:
                continue
            if cand.category.lower() != sku.category.lower():
                continue
            stock = self.store.get_stock(distributor_id, cand.sku_id)
            if stock < cand.moq_units:
                continue
            source_words = set(re.findall(r"[a-z]+", sku.product_name.casefold())) - set(re.findall(r"[a-z]+", sku.brand.casefold()))
            candidate_words = set(re.findall(r"[a-z]+", cand.product_name.casefold())) - set(re.findall(r"[a-z]+", cand.brand.casefold()))
            same_product = int(cand.product_name.casefold() == sku.product_name.casefold())
            same_brand = int(cand.brand.casefold() == sku.brand.casefold())
            # In interchangeable categories, a same-brand line (Saffola Active 1 litre for Saffola
            # Gold 1 litre) is a relevant substitute even though the variant names share no word.
            # Mixed categories such as Foods stay strict: peanut butter never replaces oats.
            interchangeable = same_brand and cand.category.casefold() in INTERCHANGEABLE_CATEGORIES
            if not source_words.intersection(candidate_words) and not interchangeable:
                continue
            size_distance = (
                abs(cand.normalized_amount - sku.normalized_amount)
                if cand.base_uom == sku.base_uom
                and cand.normalized_amount is not None and sku.normalized_amount is not None
                else float("inf")
            )
            candidates.append((same_product, same_brand, -size_distance, stock, cand))

        candidates.sort(key=lambda item: item[:4], reverse=True)
        out: list[dict[str, Any]] = []
        for _, _, _, stock, cand in candidates[:limit]:
            out.append(
                {
                    "sku_id": cand.sku_id,
                    "brand": cand.brand,
                    "product_name": cand.product_name,
                    "pack_size": cand.pack_size,
                    "selling_unit": cand.selling_unit,
                    "distributor_billing_price_inr": cand.distributor_billing_price_inr,
                    "mrp_inr": cand.mrp_inr,
                    "available_stock_units": stock,
                }
            )
        return out

    def _pack_value_comparison(self, target, source_sku_ids):
        if not target.normalized_amount or target.base_uom not in {"ml", "g"}:
            return None
        sources = [self.store.products[sid] for sid in source_sku_ids if sid in self.store.products]
        sources = [p for p in sources if p.product_name.casefold() == target.product_name.casefold()
                   and p.base_uom == target.base_uom and p.normalized_amount
                   and p.normalized_amount < target.normalized_amount and p.distributor_billing_price_inr > 0]
        if not sources:
            return None
        source = max(sources, key=lambda p:p.normalized_amount)
        old_cost = source.distributor_billing_price_inr / source.normalized_amount
        new_cost = target.distributor_billing_price_inr / target.normalized_amount
        return {"source_sku_id": source.sku_id, "source_product": f"{source.product_name} {source.pack_size}",
                "target_product": f"{target.product_name} {target.pack_size}", "comparison_quantity": 100,
                "comparison_unit": target.base_uom, "source_billing_cost_per_100": round(old_cost*100, 2),
                "target_billing_cost_per_100": round(new_cost*100, 2),
                "lower_unit_cost_pct": round((old_cost-new_cost)/old_cost*100, 1),
                "source_pack_billing_price_inr": source.distributor_billing_price_inr,
                "target_pack_billing_price_inr": target.distributor_billing_price_inr}

    def _pick_cross_sell(self, retailer_id: str, exclude_sku_ids=(), cart_sku_ids=()) -> dict[str, Any] | None:
        ret = self.store.retailers[retailer_id]
        pref = self.store.preferences.get(retailer_id)
        if not pref:
            return None

        did = ret.distributor_id
        excluded = set(exclude_sku_ids)
        cart_ids = set(cart_sku_ids)
        basket_categories = {self.store.products[sid].category.casefold() for sid in cart_ids if sid in self.store.products}
        opportunity_covered = False
        history = {h.sku_id: h for h in self.purchase_history(retailer_id)}

        def offerable(sku):
            previous = history.get(sku.sku_id)
            due = previous is None or previous.days_since_last_order >= max(pref.purchase_frequency_days, 1)
            return due and sku.sku_id not in excluded and self.store.get_stock(did, sku.sku_id) >= sku.moq_units
        bought_skus = set(history)
        cs_text = pref.cross_sell_opportunity.strip()
        cs_low = cs_text.lower()

        def make_payload(sku: ProductSKU, reason: str, pitch_type: str) -> dict[str, Any]:
            stock = self.store.get_stock(did, sku.sku_id)
            return {
                "sku_id": sku.sku_id,
                "brand": sku.brand,
                "cross_sell_type": "lapsed_sku" if sku.sku_id in history else "new_to_store",
                "anchor_brand": sku.brand if (sku.brand.casefold() in {b.casefold() for b in pref.preferred_brands}
                    or any(self.store.products[sid].brand.casefold() == sku.brand.casefold()
                           for sid in history if sid in self.store.products)) else None,
                "product_name": sku.product_name,
                "pack_size": sku.pack_size,
                "selling_unit": sku.selling_unit,
                "distributor_billing_price_inr": sku.distributor_billing_price_inr,
                "mrp_inr": sku.mrp_inr,
                "retail_margin_pct": sku.retail_margin_pct,
                "available_stock_units": stock,
                "recommended_qty": min(max(sku.moq_units, history[sku.sku_id].last_order_quantity_units if sku.sku_id in history else sku.moq_units), stock),
                "suggested_quantity_only": True,
                "retail_margin_inr_at_mrp": round(sku.mrp_inr - sku.distributor_billing_price_inr, 2),
                "retailer_context": {
                    "recorded_opportunity": cs_text,
                    "preferred_brand": sku.brand.casefold() in {b.casefold() for b in pref.preferred_brands},
                    "previous_order_units": history[sku.sku_id].last_order_quantity_units if sku.sku_id in history else None,
                    "days_since_last_order": history[sku.sku_id].days_since_last_order if sku.sku_id in history else None,
                    "related_purchases": [
                        {"product": f"{p.product_name} {p.pack_size}", "same_brand": p.brand.casefold() == sku.brand.casefold()}
                        for sid in history if sid != sku.sku_id
                        and (p := self.store.products.get(sid)) is not None
                        and (p.brand.casefold() == sku.brand.casefold() or p.category.casefold() == sku.category.casefold())
                    ][:2],
                },
                "pack_value_comparison": self._pack_value_comparison(sku, cart_ids or bought_skus),
                "offer_mode": "optional_addition; never replace a requested pack without explicit instruction",
                "pitch_guidance": "Use one grounded reason and one short yes/no question in the active language. Price is per sellable unit. Margin assumes resale at MRP and is not guaranteed profit. Do not claim local demand, fast sales, shelf shortage or savings without evidence. Suggested quantity is not consent; ask the retailer for their count after acceptance.",
                "pitch_type": pitch_type,
                "reason": reason,
            }

        # 1. Dynamic trade-up detection (e.g. "Brand 200 ml to 500 ml trade-up")
        if cs_text and ("trade-up" in cs_low or "trade up" in cs_low or re.search(r"\bto\s+\d+\s*(?:ml|l|litre|g|kg)\b", cs_low)):
            tokens = [t for t in re.findall(r"[a-z0-9]+", cs_low) if t not in CROSS_SELL_STOP_WORDS and not t.isdigit()]
            # Match target measurement after "to"
            m_to = re.search(r"\bto\s+([\d.]+\s*(?:ml|l|litre|liter|g|gm|kg))\b", cs_low)
            target_amt, target_uom = parse_pack_measure(m_to.group(1)) if m_to else (None, None)

            brand_skus = [
                s
                for s in self.store.products.values()
                if any(t in f"{s.brand} {s.product_name}".lower().split() for t in tokens)
            ]
            opportunity_covered = any(s.sku_id in excluded and target_amt is not None
                and s.normalized_amount == target_amt and s.base_uom == target_uom for s in brand_skus)
            target_candidates = [
                s
                for s in brand_skus
                if offerable(s)
                and (
                    target_amt is None
                    or (s.normalized_amount == target_amt and s.base_uom == target_uom)
                )
            ]
            if target_candidates:
                best_target = target_candidates[0]
                return make_payload(
                    best_target,
                    f"The recorded outlet opportunity is {cs_text}; {best_target.product_name} {best_target.pack_size} is available. Claim lower unit cost only when pack_value_comparison verifies it.",
                    "trade_up",
                )

        # 2. Dynamic token-matched cross-sell with automatic OOS category pivot
        if cs_text and "no clear" not in cs_low and not opportunity_covered:
            tokens = [t for t in re.findall(r"[a-z0-9]+", cs_low) if t not in CROSS_SELL_STOP_WORDS]
            primary_matches: list[tuple[int, ProductSKU]] = []
            category_matches: list[tuple[int, ProductSKU]] = []

            for sku in self.store.products.values():
                prod_words = set(re.findall(r"[a-z0-9]+", f"{sku.brand} {sku.product_name} {sku.pack_size}".lower()))
                cat_words = set(re.findall(r"[a-z0-9]+", sku.category.lower()))
                p_hits = sum(1 for t in tokens if t in prod_words)
                c_hits = sum(1 for t in tokens if t in cat_words)
                if p_hits > 0:
                    primary_matches.append((p_hits, sku))
                elif c_hits > 0:
                    category_matches.append((c_hits, sku))

            if primary_matches:
                max_hits = max(h for h, _ in primary_matches)
                top_primary = [s for h, s in primary_matches if h == max_hits]
                in_stock_primary = [s for s in top_primary if offerable(s)]

                if in_stock_primary:
                    in_stock_primary.sort(
                        key=lambda s: (int(s.category.casefold() in basket_categories), 1 if s.sku_id not in bought_skus else 0, self.store.get_stock(did, s.sku_id)),
                        reverse=True,
                    )
                    best = in_stock_primary[0]
                    return make_payload(
                        best,
                        f"Matches the recorded outlet opportunity: {cs_text}. {best.product_name} {best.pack_size} is available at the assigned distributor.",
                        "cross_sell",
                    )

                # All top matched SKUs are Out of Stock -> dynamically pivot to same-category in-stock peer (prefer same brand)
                target_cats = {s.category.lower() for s in top_primary}
                target_brands = {s.brand.lower() for s in top_primary}
                cat_peers = [
                    s
                    for s in self.store.products.values()
                    if s.category.lower() in target_cats and offerable(s)
                ]
                covered = any(p.sku_id in excluded and self.store.get_stock(did, p.sku_id) >= p.moq_units for p in top_primary)
                if cat_peers and not covered:
                    cat_peers.sort(
                        key=lambda s: (
                            1 if s.brand.lower() in target_brands else 0,
                            1 if s.sku_id not in bought_skus else 0,
                            self.store.get_stock(did, s.sku_id),
                        ),
                        reverse=True,
                    )
                    pivot = cat_peers[0]
                    return make_payload(
                        pivot,
                        f"The original opportunity ({cs_text}) cannot meet its selling minimum at this distributor; {pivot.product_name} {pivot.pack_size} is available in the same category.",
                        "oos_cross_sell_pivot",
                    )

            if category_matches:
                in_stock_cat = [s for _, s in category_matches if offerable(s)]
                if in_stock_cat:
                    in_stock_cat.sort(
                        key=lambda s: (int(s.category.casefold() in basket_categories), 1 if s.sku_id not in bought_skus else 0, self.store.get_stock(did, s.sku_id)),
                        reverse=True,
                    )
                    best = in_stock_cat[0]
                    return make_payload(
                        best,
                        f"In-stock {best.category} cross-sell ({best.retail_margin_pct}% retail margin) aligned with outlet profile.",
                        "cross_sell",
                    )

        # A familiar overdue line is more defensible than unrelated catalog expansion.
        if cart_ids:
            due = [h for h in history.values() if h.sku_id in self.store.products
                   and offerable(self.store.products[h.sku_id])
                   and h.days_since_last_order >= max(pref.purchase_frequency_days, 1)]
            if due:
                due.sort(key=lambda h: (h.days_since_last_order, h.last_order_quantity_units), reverse=True)
                previous = due[0]
                sku = self.store.products[previous.sku_id]
                return make_payload(sku,
                    f"Previously ordered {previous.last_order_quantity_units} units {previous.days_since_last_order} days ago; not yet in this draft. Ask whether replenishment is needed without assuming shelf stock.",
                    "replenishment_reminder")

        # 3. Fallback: Preferred_Brands not in recent purchase history
        bought_brands = {self.store.products[s].brand.lower() for s in bought_skus if s in self.store.products}
        for brand in pref.preferred_brands:
            if brand.lower() not in bought_brands:
                brand_skus = [
                    sku
                    for sku in self.store.products.values()
                    if sku.brand.lower() == brand.lower() and offerable(sku)
                ]
                if brand_skus:
                    best_sku = max(brand_skus, key=lambda s: self.store.get_stock(did, s.sku_id))
                    return make_payload(
                        best_sku,
                        f"Outlet prefers {brand} but has no recent replenishment order.",
                        "brand_gap_cross_sell",
                    )

        # Without a recorded opportunity, history gap or preference, skip an unrelated pitch.
        return None

    def build_retailer_recommendations(self, retailer_id: str) -> dict[str, Any]:
        ret = self.store.retailers.get(retailer_id)
        if not ret:
            return {"replenishment_pitch": [], "oos_history_alerts": [], "cross_sell": None}

        pref = self.store.preferences.get(retailer_id)
        freq = max(pref.purchase_frequency_days if pref else 15, 1)
        did = ret.distributor_id

        replenishment_pitch: list[dict[str, Any]] = []
        oos_history_alerts: list[dict[str, Any]] = []

        for h in self.purchase_history(retailer_id):
            sku = self.store.products.get(h.sku_id)
            if not sku:
                continue
            stock = self.store.get_stock(did, h.sku_id)
            raw_target = max(
                sku.moq_units,
                round(0.6 * h.last_order_quantity_units + 0.4 * h.average_monthly_quantity_units),
            )
            urgency = round(h.days_since_last_order / freq, 2)

            if stock < sku.moq_units:
                oos_history_alerts.append(
                    {
                        "sku_id": sku.sku_id,
                        "product_name": sku.product_name,
                        "pack_size": sku.pack_size,
                        "last_order_qty": h.last_order_quantity_units,
                        "days_since_last_order": h.days_since_last_order,
                        "available_stock_units": stock,
                        "moq_units": sku.moq_units,
                        "in_stock_substitutes": self.find_in_stock_substitutes(did, sku, limit=2),
                    }
                )
                continue

            stock_capped = stock < raw_target
            rec_qty = min(raw_target, stock)
            replenishment_pitch.append(
                {
                    "sku_id": sku.sku_id,
                    "brand": sku.brand,
                    "product_name": sku.product_name,
                    "pack_size": sku.pack_size,
                    "selling_unit": sku.selling_unit,
                    "moq_units": sku.moq_units,
                    "last_order_qty": h.last_order_quantity_units,
                    "previous_order_qty": h.previous_order_quantity_units,
                    "avg_monthly_qty": h.average_monthly_quantity_units,
                    "days_since_last_order": h.days_since_last_order,
                    "urgency_ratio": urgency,
                    "raw_target_qty": raw_target,
                    "recommended_qty": rec_qty,
                    "stock_capped": stock_capped,
                    "available_stock_units": stock,
                    "distributor_billing_price_inr": sku.distributor_billing_price_inr,
                    "mrp_inr": sku.mrp_inr,
                    "estimated_line_value_inr": round(rec_qty * sku.distributor_billing_price_inr, 2),
                }
            )

        replenishment_pitch.sort(key=lambda x: (x["urgency_ratio"], x["estimated_line_value_inr"]), reverse=True)
        cross_sell = self._pick_cross_sell(retailer_id)

        return {
            "retailer_id": retailer_id,
            "distributor_id": did,
            "replenishment_pitch": replenishment_pitch,
            "top_replenishment": replenishment_pitch[:3],
            "oos_history_alerts": oos_history_alerts,
            "cross_sell": cross_sell,
        }
