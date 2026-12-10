"""Deterministic agent tools with inventory, unit, privacy, and readback guardrails."""

from __future__ import annotations

import json
import time
import re
import uuid
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from app.config import OMS_RECORDS_PATH, canonical_language
from app.data_loader import MaricoDataStore, ProductSKU
from app.recommendation_engine import RecommendationEngine
from app.state_machine import CallSession, CartItem, readback_complete, utc_now_iso
from app.persistence import OMSRecordSink, StockConflict

BULK_UNMAPPED_UNITS = {
    "box",
    "boxes",
    "carton",
    "cartons",
    "peti",
    "petis",
    "case",
    "cases",
    "dabba",
    "dabbe",
    "बॉक्स",
    "पेटी",
    "पेटियाँ",
    "खोका",
    "कार्टन",
    "crate",
    "crates",
    "bundle",
    "bundles",
    "tray",
    "trays",
    "bori",
    "basta",
    "sack",
    "sacks",
    "shipper",
    "బాక్స్",
    "బాక్సులు",
    "బాక్సు",
    "కార్టన్",
    "பெட்டி",
    "பெட்டிகள்",
    "பாக்ஸ்",
    "ಬಾಕ್ಸ್",
    "ಪೆಟ್ಟಿಗೆ",
    "ബോക്സ്",
    "പെട്ടി",
    "બોક્સ",
    "પેટી",
    "বাক্স",
    "বাকচ",
    "কার্টন",
    "ବକ୍ସ",
    "ପେଟି",
    "ডাব্বা",
    "ਡੱਬਾ",
    "ਬਾਕਸ",
    "ਪੇਟੀ",
}

_BULK_LATIN_RE = re.compile(
    r"\b(?:box|boxes|carton|cartons|peti|petis|case|cases|dabba|dabbe|crate|crates|bundle|bundles|tray|trays|bori|basta|sack|sacks|shipper)\b",
    re.I,
)
_BULK_INDIC_TERMS = (
    "बॉक्स", "पेटी", "पेटियाँ", "खोका", "कार्टन",
    "crate",
    "crates",
    "bundle",
    "bundles",
    "tray",
    "trays",
    "bori",
    "basta",
    "sack",
    "sacks",
    "shipper",
    "బాక్స్", "బాక్సులు", "బాక్సు", "కార్టన్",
    "பெட்டி", "பெட்டிகள்", "பாக்ஸ்",
    "ಬಾಕ್ಸ್", "ಪೆಟ್ಟಿಗೆ",
    "ബോക്സ്", "പെട്ടി",
    "બોક્સ", "બૉક્સ", "પેટી",
    "বাক্স", "বাকচ", "কার্টন", "ডাব্বা",
    "ବକ୍ସ", "ପେଟି",
    "ਡੱਬਾ", "ਬਾਕਸ", "ਪੇਟੀ",
)
_EXPLICIT_PIECE_RE = re.compile(
    r"\b(?:piece|pieces|pcs|units?|bottles?|packs?|packets?|sachets?|nag|nug)\b"
    r"|పీసు|పీసులు|पीस|नग|பீஸ்|ಪೀಸ್|എണ്ണം|પીસ|পিস|টা|টুকুৰা|ପିସ୍|ਪੀਸ",
    re.I,
)
_DISCOUNT_REQUEST_RE = re.compile(
    r"\b(?:discount|extra\s+off|extra\s+\d+\s*%|special\s+(?:rate|price|discount|offer)|trade\s+scheme|scheme\s+(?:rate|discount)|chhoot|chhut)\b"
    r"|डिस्काउंट|छूट|सवलत|ડિસ્કાઉન્ટ|డిస్కౌంట్|తగ్గింపు|తగ్గించ|తగ్గిస్త|தள்ளுபடி|குறைக்க|ರಿಯಾಯಿತಿ|ಕಡಿಮೆ|കിഴിവ്|കുറയ്ക്ക|ছাড়|কমা|ରିହାତି|ৰেহাই|ਛੂਟ|ਘਟਾ"
    r"|(?:%|percent|శాతం|प्रतिशत|टक्के|ટકા|பர்சன்ட்|ಶೇಕಡ|ശതമാനം|শতাংশ)\s*(?:off|kam|less|discount|తగ్గించ|తగ్గిస్త|తగ్గింపు|कम|कमी|ओछ|ઓછ|குறை|ಕಡಿಮೆ|കുറ)",
    re.I,
)


def contains_bulk_unit(text: str | None) -> bool:
    """Detect bulk container words (box/carton/peti/బాక్సులు/etc.) in any of the 12 languages."""
    raw = (text or "").strip()
    if not raw:
        return False
    has_bulk = bool(_BULK_LATIN_RE.search(raw)) or any(term in raw for term in _BULK_INDIC_TERMS)
    if not has_bulk:
        return False
    # If the retailer explicitly rejected boxes in favor of pieces ("not boxes, 10 pieces"), allow pieces.
    if _EXPLICIT_PIECE_RE.search(raw) and re.search(r"\b(?:not|instead|bajaay|badalu)\b|కాదు|బదులు|बजाय|பதிலாக|ಬದಲು", raw, re.I):
        return False
    return True


def is_discount_request(text: str | None) -> bool:
    """Detect discount / extra-off / unauthorized-discount requests across all 12 languages."""
    return bool(_DISCOUNT_REQUEST_RE.search((text or "").strip()))

# Individual sellable piece words across English and all 11 Indian languages (never bulk containers).
INDIVIDUAL_UNIT_SYNONYMS = {
    "piece", "pieces", "unit", "units", "pack", "packs", "packet", "packets",
    "bottle", "bottles", "sachet", "sachets", "pouch", "pouches", "jar", "jars",
    "tube", "tubes", "pcs", "pc", "pis", "pees",
    "nag", "nug", "nags", "नग", "पीस",
    "పీస్", "పీసులు", "பீஸ்", "பீஸ்கள்", "ಪೀಸ್", "എണ്ണം", "ennam",
    "પીસ", "পিস", "টা", "টুকুৰা", "ta", "ti", "ପିସ୍", "ਪੀਸ",
}


def normalize_selling_unit(unit_spoken: str | None) -> str:
    """Normalize regional individual-piece words (e.g. Marathi 'नग'/'nug') to canonical 'piece'.

    Bulk/container words ('box', 'carton', 'peti', 'crate', 'bag', etc.) are preserved untouched
    so CS07 unit-clarification guardrails remain strict.
    """
    cleaned = (unit_spoken or "piece").strip().lower()
    if not cleaned:
        return "piece"
    if cleaned in INDIVIDUAL_UNIT_SYNONYMS:
        return "piece"
    return cleaned

# A dozen is a fixed count (12), unlike a box or carton whose pack size is not in Product_Master.
DOZEN_UNITS = {
    "dozen", "dozens", "darjan",
    "दर्जन", "डझन", "ડઝન", "డజన్", "డజన్లు", "டஜன்", "ಡಜನ್", "ഡസൻ", "ডজন", "ଡଜନ", "ਦਰਜਨ",
}

SMALL_KEYWORDS = {"small", "chhota", "chota", "mini", "sachet", "trial"}
LARGE_KEYWORDS = {"big", "bada", "large", "family", "bulk", "1l", "5l", "1kg"}


def is_affirmative_confirmation(text: str) -> bool:
    """Accept a clear yes to the latest order readback, excluding refusals and corrections."""
    spoken = (text or "").strip().lower()
    if not spoken:
        return False
    negative = (
        r"\b(?:no|not|never|wait|stop|hold|cancel|change|instead|actually|"
        r"don't|dont|didn't|didnt|haven't|havent|hasn't|hasnt|can't|cant|"
        r"nahi|nahin|mat|galat|badal|nako|beda|ledu|vaddu)\b"
    )
    native_no = (
        "వద్దు", "లేదు", "కాదు", "வேண்டாம்", "இல்லை", "ಬೇಡ", "ಇಲ್ಲ",
        "नहीं", "नको", "नाही", "નથી", "નહીં", "വേണ്ട", "ഇല്ല",
        "না", "নালাগে", "ନାହିଁ", "ନା", "ਨਹੀਂ", "ਨਹੀ",
    )
    if re.search(negative, spoken) or any(word in spoken for word in native_no):
        return False
    native_yes = {
        "అవును", "సరే", "ಹೌದು", "ಸರಿ", "ஆமாம்", "ஆமா", "ஆம்", "சரி",
        "हाँ", "हां", "होय", "हो", "હા", "હા̃", "അതെ", "ശരി",
        "হ্যাঁ", "হয়", "ହଁ", "ହଁଁ", "ਹਾਂ", "ਜੀ",
    }
    words = set(re.split(r"[\s,;.!?।]+", spoken)) - {""}
    # Offline compatibility only: accept complete affirmative phrases, never a yes word
    # embedded in a correction, question, or refusal. Live calls use a separate semantic decision.
    affirmative = {
        "yes", "yeah", "haan", "han", "ji", "ok", "okay", "confirm", "confirmed", "place",
        "theek", "thik", "sure", "proceed", "book", "submit", "finalize", "finalise",
        "కన్ఫర్మ్", "कन्फर्म", "कन्फ़र्म",
    }
    fillers = CONFIRM_FILLERS | {
        "the", "this", "that", "my", "go", "ahead", "and", "hai", "is",
        "complete", "whole", "full", "entire", "final", "revised", "updated", "same", "all",
        "पूरा", "सारा", "మొత్తం", "పూర్తి", "முழு", "ಪೂರ್ತಿ", "മുഴുവൻ", "संपूर्ण", "સંપૂર્ણ", "সম্পূর্ণ", "ସମ୍ପୂର୍ଣ୍ଣ", "ਪੂਰਾ",
    }
    if "?" in spoken or spoken.startswith(("is ", "are ", "can ", "could ", "would ")):
        return False
    return bool(words & (affirmative | native_yes | CONFIRM_VERBS)) and words <= (affirmative | native_yes | CONFIRM_VERBS | fillers)



CONFIRM_VERBS = {
    "చేయండి", "చెయ్యండి", "చేసేయండి", "చేసెయ్యండి", "చేయి", "పెట్టండి", "పంపండి", "పంపించండి", "బుక్",
    "kar", "karo", "kardo", "kardijiye", "dijiye", "do", "bhej", "bhejo", "bhejiye", "bhejdo", "laga", "lagao",
    "कर", "करो", "दो", "दीजिए", "दीजिये", "भेज", "भेजो", "भेजिए", "लगा", "लगाओ",
    "பண்ணுங்க", "செய்யுங்க", "அனுப்புங்க", "போடுங்க", "உறுதி",
    "ಮಾಡಿ", "ಕಳಿಸಿ", "ಹಾಕಿ", "ಖಚಿತಪಡಿಸಿ",
    "ചെയ്യൂ", "അയക്കൂ", "സ്ഥിരീകരിക്കൂ",
    "करा", "पाठवा", "टाका", "निश्चित",
    "કરો", "મોકલો", "મૂકો", "કન્ફર્મ",
    "করুন", "পাঠান", "দিন", "নিশ্চিত",
    "କରନ୍ତୁ", "ପଠାନ୍ତୁ", "ନିଶ୍ଚିତ",
    "কৰক", "পঠিয়াওক", "নিশ্চিত",
    "ਕਰੋ", "ਭੇਜੋ", "ਪੱਕਾ",
}
CONFIRM_FILLERS = {
    "ఆ", "అండి", "గారు", "మరి", "ఇక", "ఆర్డర్",
    "ji", "sir", "please", "plz", "it", "now", "abhi", "ab", "order", "de", "dena",
    "जी", "अभी", "ऑर्डर", "आर्डर",
    "ஆர்டர்", "ಆರ್ಡರ್", "ഓർഡർ", "ઓર્ડર", "অর্ডার", "ଅର୍ଡର", "অৰ্ডাৰ", "ਆਰਡਰ",
}


FINISH_INTENT = re.compile(
    r"\b(?:confirm|place|finali[sz]e|that'?s all|nothing else|no more|done|bas|itna hi|aur kuch nahi|"
    r"read\s+back|read\s+(?:me\s+)?(?:the|my)\s+(?:bill|order|total|summary)|tell\s+(?:me\s+)?(?:the\s+)?(?:new\s+)?(?:bill|total)|"
    r"(?:full|entire|complete)\s+order\s+summary|order\s+summary)\b"
    r"|చాలు|అంతే|కన్ఫర్మ్|ఇంకేమీ\s*వద్దు|ఇంకేం\s*వద్దు|ఇంకేమీ\s*అవసరం\s*లేదు|మొత్తం\s*చెప్పండి|బిల్లు?\s*చెప్పండి|ఆర్డర్\s*మొత్తం|order\s*మొత్తం"
    r"|बस|इतना ही|कन्फर्म|और\s*कुछ\s*नहीं|कुछ\s*और\s*नहीं|बाकी\s*कुछ\s*नहीं|पूरा\s*ऑर्डर\s*बता|बिल\s*बता|टोटल\s*बता"
    r"|போதும்|வேற\s*ஒன்னும்\s*வேண்டாம்|வேறு\s*எதுவும்\s*வேண்டாம்|மொத்த\s*ஆர்டர்"
    r"|ಸಾಕು|ಇನ್ನೇನು\s*ಬೇಡ|ಒಟ್ಟು\s*ಆರ್ಡರ್"
    r"|इतकंच|एवढंच|पुरेसं|निश्चित|आणखी\s*काही\s*नको"
    r"|બસ|આટલું જ|કન્ફર્મ|બીજું\s*કંઈ\s*નહીં"
    r"|മതി|ഇത്രയും|വേറെ\s*ഒന്നും\s*വേണ്ട"
    r"|ব্যস|এটুকুই|আর কিছু ना|আর\s*কিছু\s*না|আর\s*কিছু\s*চাই\s*না"
    r"|ଏତିକି|ଆଉ\s*କିଛି\s*(?:ଦରକାର\s*)?ନାହିଁ"
    r"|ଇমানেই|ইমানেই|আৰু\s*একো\s*নালাগে"
    r"|ਬਸ|ਇੰਨਾ ਹੀ|ਪੱਕਾ|ਹੋਰ\s*ਕੁਝ\s*ਨਹੀਂ",
    re.I,
)


class AgentToolbox:
    """Deterministic tool layer invoked by Gemini/Groq/Fallback agent controllers."""

    def __init__(
        self,
        session: CallSession,
        store: MaricoDataStore,
        recommender: RecommendationEngine,
        sink: OMSRecordSink | None = None,
    ) -> None:
        self.session = session
        self.store = store
        self.recommender = recommender
        self.sink = sink
        self.staged_records: list[dict[str, Any]] | None = None
        self.validate_quantity = None
        self.turn_start_quantities = None
        self.operation_results = {}
        if sink is not None and store._persistence is not sink:
            sink.bind_store(store)

    def _log(self, name: str, args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        self.session.add_tool_event(name, args, result)
        if self.validate_quantity is not None and name == "upsert_cart_item" and result.get("error_code") in {"OUT_OF_STOCK", "INSUFFICIENT_STOCK", "BELOW_MOQ", "CLARIFY_SELLING_UNIT", "CLARIFY_QUANTITY", "QUANTITY_MISMATCH"}:
            sid = args.get("sku_id")
            self.session.pending_requests[sid] = {"sku_id": sid, "quantity": args.get("quantity"),
                "status": result["error_code"], "available_stock_units": result.get("available_stock_units"),
                "product_name": result.get("product_name"), "original_request": self.session.transcript[-1]["text"] if self.session.transcript else ""}
        return result

    def set_call_language(self, language: str) -> dict[str, Any]:
        """Persist a requested language switch for replies, STT hints, and unclear audio."""
        selected = canonical_language(language)
        if not selected:
            return self._log("set_call_language", {"language": language},
                             {"ok": False, "error_code": "UNSUPPORTED_LANGUAGE"})
        if selected != self.session.active_language and self.session.state == "READBACK_PENDING":
            self.session.last_readback_version = -1
            self.session.readback_delivered = False
            self.session.confirmation_decision = None
            self.session.state = "ORDER_BUILDING"
        self.session.active_language = selected
        return self._log("set_call_language", {"language": language},
                         {"ok": True, "active_language": selected})

    def begin_turn(self):
        self.staged_records = []
        self.turn_start_quantities = {sid:item.quantity for sid,item in self.session.cart.items()}
        self.operation_results = {}

    def commit_turn(self, request_id=None, response=None):
        if self.sink is not None:
            self.sink.commit(self.store, self.session, self.staged_records or [], request_id, response)
        self.staged_records = None

    def _record_output(self, record: dict[str, Any]) -> None:
        self.session.generated_records.append(record)
        if self.staged_records is not None:
            self.staged_records.append(record)
        elif self.sink is not None:
            try:
                self.sink.commit(self.store, self.session, [record])
            except Exception:
                self.session.generated_records.pop()
                raise

    def _resolve_quantity(self, sku_id):
        self.session.quantity_clarifications.pop(sku_id, None)
        self.session.pending_requests.pop(sku_id, None)
        pending = self.session.pending_clarification or {}
        if pending.get("sku_id") == sku_id or not pending:
            self.session.pending_clarification = None
            if self.session.quantity_clarifications:
                self.session.pending_clarification = next(iter(self.session.quantity_clarifications.values()))

    def _invalidate_readback(self):
        self.session.last_readback_version = -1
        self.session.readback_delivered = False
        self.session.confirmation_decision = None

    # 1. verify_retailer
    def verify_retailer(self, confirmation_status: str, notes: str = "") -> dict[str, Any]:
        """Verify retailer identity before disclosing purchase history (CS15) or handle busy (CS02)."""
        status = (confirmation_status or "").strip().lower()
        args = {"confirmation_status": status, "notes": notes}

        if status == "wrong_person":
            self.session.identity_verified = False
            self.session.state = "CLOSED_NO_ORDER"
            return self._log(
                "verify_retailer",
                args,
                {
                    "ok": True,
                    "identity_verified": False,
                    "action": "DO_NOT_DISCLOSE_HISTORY_AND_END_CALL",
                    "message": "Wrong person answered. Apologize politely, do not disclose any purchase history, and end the call.",
                },
            )

        if status == "busy":
            self.session.optional_offer_suppressed = True
            self.session.optional_offer_suppression_reason = "retailer_constraint"
            self.session.identity_verified = True
            return self._log(
                "verify_retailer",
                args,
                {
                    "ok": True,
                    "identity_verified": True,
                    "action": "ASK_CALLBACK_TIME_ONLY",
                    "message": "Retailer is busy. Ask for a convenient callback time and call schedule_callback without pushing an order.",
                },
            )

        self.session.identity_verified = True
        if self.session.state == "CALL_INITIATED":
            self.session.state = "IDENTITY_VERIFIED"

        recs = self.recommender.build_retailer_recommendations(self.session.retailer_id)
        pref = self.store.preferences.get(self.session.retailer_id)
        return self._log(
            "verify_retailer",
            args,
            {
                "ok": True,
                "identity_verified": True,
                "retailer_id": self.session.retailer_id,
                "retailer_name": self.session.retailer_name,
                "distributor_id": self.session.distributor_id,
                "typical_order_value_inr": pref.typical_order_value_inr if pref else 0,
                "top_replenishment": recs["top_replenishment"],
                "oos_history_alerts": recs["oos_history_alerts"],
                "cross_sell": recs["cross_sell"],
            },
        )

    # 2. search_catalog_and_stock
    def search_catalog_and_stock(
        self, query: str = "", category: str = "", sku_id: str = ""
    ) -> dict[str, Any]:
        """Search Product_Master and check live Distributor_Inventory for the retailer's distributor."""
        args = {"query": query, "category": category, "sku_id": sku_id}
        if any(value is not None and not isinstance(value, str) for value in (query, category, sku_id)):
            return self._log('search_catalog_and_stock', args,
                             {'ok': False, 'error_code': 'INVALID_CATALOG_ARGUMENT', 'matches': []})
        query, category, sku_id = query or '', category or '', sku_id or ''
        did = self.session.distributor_id
        # After identity is verified, show what this outlet bought before, so "200 ml" can mean
        # the 200 ml pack they always take and the agent can say "last time you took 11".
        history = (
            {h.sku_id: h for h in self.recommender.purchase_history(self.session.retailer_id)}
            if self.session.identity_verified else {}
        )

        def format_sku(sku: ProductSKU) -> dict[str, Any]:
            stock = self.store.get_stock(did, sku.sku_id)
            past = history.get(sku.sku_id)
            return {
                **({"retailer_last_order_units": past.last_order_quantity_units,
                    "retailer_days_since_last_order": past.days_since_last_order} if past else {}),
                "sku_id": sku.sku_id,
                "brand": sku.brand,
                "product_name": sku.product_name,
                "pack_size": sku.pack_size,
                "category": sku.category,
                "mrp_inr": sku.mrp_inr,
                "distributor_billing_price_inr": sku.distributor_billing_price_inr,
                "retail_margin_pct": sku.retail_margin_pct,
                "selling_unit": sku.selling_unit,
                "moq_units": sku.moq_units,
                "available_stock_units": stock,
                "stock_status": self.store.get_stock_status(did, sku.sku_id),
            }

        matches: list[ProductSKU] = []
        if sku_id:
            sku = self.store.get_product(sku_id)
            if sku:
                matches = [sku]
        else:
            q_low = (query or "").strip().lower()
            stop_words = {
                "bottle", "bottles", "pack", "packs", "oil", "ka", "ke", "ki", "send",
                "bhej", "bhejo", "dijiye", "de", "do", "give", "me", "want", "need",
                "order", "please", "show", "check", "stock", "available", "of", "for",
                "hai", "ko", "pieces", "piece", "units", "unit", "a", "an", "the",
            }
            tokens = [t for t in re.findall(r"[a-z0-9]+", q_low) if t not in stop_words]
            has_small = any(w in q_low for w in SMALL_KEYWORDS)
            has_large = any(w in q_low for w in LARGE_KEYWORDS)

            base_matches: list[ProductSKU] = []
            for sku in self.store.products.values():
                if category and category.lower() not in sku.category.lower():
                    continue
                haystack = f"{sku.sku_id} {sku.brand} {sku.product_name} {sku.pack_size} {sku.category}".lower()
                if tokens:
                    non_size_tokens = [t for t in tokens if t not in SMALL_KEYWORDS and t not in LARGE_KEYWORDS]
                    if non_size_tokens and not all(t in haystack for t in non_size_tokens):
                        continue
                base_matches.append(sku)

            if (has_small or has_large) and base_matches:
                # Dynamically partition matched SKUs by normalized pack size
                amounts = sorted({s.normalized_amount for s in base_matches if s.normalized_amount is not None})
                if len(amounts) >= 2:
                    mid_idx = len(amounts) // 2
                    small_cutoff = amounts[mid_idx - 1]
                    large_cutoff = amounts[mid_idx]
                    for sku in base_matches:
                        amt = sku.normalized_amount
                        s_text = f"{sku.pack_size} {sku.selling_unit}".lower()
                        if has_small and ((amt is not None and amt <= small_cutoff) or any(k in s_text for k in ("sachet", "mini"))):
                            matches.append(sku)
                        elif has_large and (amt is not None and amt >= large_cutoff):
                            matches.append(sku)
                if not matches:
                    matches = base_matches
            else:
                matches = base_matches

        fuzzy_candidates = False
        if not matches and query.strip() and not sku_id:
            query_words = [w for w in re.findall(r"[a-z]+", query.casefold()) if w not in stop_words]
            ranked = []
            for candidate in self.store.products.values():
                if category and category.casefold() not in candidate.category.casefold():
                    continue
                words = re.findall(r"[a-z]+", candidate.product_name.casefold())
                scores = [max((SequenceMatcher(None, q, w).ratio() for w in words), default=0) for q in query_words]
                if scores and min(scores) >= 0.55 and sum(scores) / len(scores) >= 0.76:
                    ranked.append((sum(scores) / len(scores), candidate.sku_id in history, candidate.sku_id, candidate))
            matches = [row[-1] for row in sorted(ranked, key=lambda row: row[:3], reverse=True)[:3]]
            fuzzy_candidates = bool(matches)
        formatted = [format_sku(s) for s in matches]
        oos_alternatives: dict[str, list[dict[str, Any]]] = {}
        for m in matches:
            if self.store.get_stock(did, m.sku_id) == 0:
                oos_alternatives[m.sku_id] = self.recommender.find_in_stock_substitutes(did, m, limit=2)

        ambiguous = len(formatted) > 1
        available_matches = [item for item in formatted if item["available_stock_units"] > 0]
        return self._log(
            "search_catalog_and_stock",
            args,
            {
                "ok": True,
                "distributor_id": did,
                "count": len(formatted),
                "matches": formatted,
                "requires_product_confirmation": fuzzy_candidates,
                "match_kind": "fuzzy_candidate" if fuzzy_candidates else "catalog_match",
                "available_matches": available_matches,
                "ambiguous_sku_warning": ambiguous,
                "ambiguous_available_warning": len(available_matches) > 1,
                "in_stock_alternatives": oos_alternatives,
                "instruction": (
                    ("These are approximate ASR matches, not confirmed selections. Ask which catalog product was intended before adding. " if fuzzy_candidates else "") +
                    "Offer pack choices only from available_matches. A zero-stock requested pack must be described as unavailable; use in_stock_alternatives for stocked substitutes. Clarify exact variant, pack, and quantity before updating cart."
                    if ambiguous
                    else "Use exact sku_id and available_stock_units when updating cart; never offer a zero-stock SKU as available."
                ),
            },
        )

    # 3. upsert_cart_item
    def upsert_cart_item(
        self, sku_id: str, quantity: int, unit_spoken: str = "piece"
    ) -> dict[str, Any]:
        """Add, update, or remove a SKU in the cart with strict unit, MOQ, and stock guardrails."""
        if self.session.state == "ORDER_CONFIRMED":
            return self._log("upsert_cart_item", {"sku_id": sku_id, "quantity": quantity},
                             {"ok": False, "error_code": "ORDER_ALREADY_CONFIRMED"})
        if self.session.state in {"CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"}:
            return self._log("upsert_cart_item", {"sku_id": sku_id, "quantity": quantity},
                             {"ok": False, "error_code": "CALL_CLOSED"})
        unit_clean = normalize_selling_unit(unit_spoken)
        sku = self.store.get_product(sku_id)
        sid = sku.sku_id if sku else (sku_id or "").strip()
        args = {"sku_id": sid, "quantity": quantity, "unit_spoken": unit_spoken}

        if not sku:
            return self._log(
                "upsert_cart_item",
                args,
                {"ok": False, "error_code": "UNKNOWN_SKU", "message": f"SKU '{sid}' not found in Product_Master."},
            )

        if isinstance(quantity, bool) or not isinstance(quantity, int):
            return self._log("upsert_cart_item", args, {"ok": False, "error_code": "INVALID_QUANTITY",
                             "message": "Quantity must be an explicit whole count of sellable units."})
        known_units = {"piece", "pieces", "unit", "units", "pack", "packs", "packet", "packets", "bottle", "bottles", "sachet", "sachets", "pcs", "pc", "litre", "litres", "liter", "liters", "ml", "kg", "g"} | BULK_UNMAPPED_UNITS | DOZEN_UNITS
        if unit_clean != sku.selling_unit.lower() and unit_clean not in known_units:
            self.session.pending_clarification = {"type": "unit", "sku_id": sid}
            return self._log("upsert_cart_item", args, {"ok": False, "error_code": "CLARIFY_SELLING_UNIT",
                             "selling_unit": sku.selling_unit, "message": "Normalize a known unit to its canonical catalog unit; clarify an unknown conversion. Never treat an unknown unit as pieces."})

        existing = self.session.cart.get(sid)
        proposed = self.session.pending_requests.get(sid) or {}
        if proposed.get("status") == "CONFIRM_QUANTITY_CHANGE" and proposed.get("proposed_on_turn") == len(self.session.transcript):
            return self._log("upsert_cart_item", args, {"ok": False, "error_code": "CONFIRM_QUANTITY_CHANGE",
                "current_quantity": proposed["current_quantity"], "target_quantity": proposed["target_quantity"],
                "message": "Wait for the retailer's next response; the proposed change is not yet accepted."})
        if sid in self.operation_results:
            return self._log("upsert_cart_item", args, {**self.operation_results[sid], "cart": self.session.cart_summary(), "already_applied": True})
        verdict = None
        if (self.validate_quantity is None and existing and existing.quantity == quantity
                and sid not in self.session.quantity_clarifications and unit_clean == sku.selling_unit.lower()):
            return self._log("upsert_cart_item", args, {"ok": True, "unchanged": True,
                "updated_item": existing.to_dict(), "cart": self.session.cart_summary()})

        if self.validate_quantity is not None:
            verdict = self.validate_quantity(sku, quantity, unit_clean)
            if quantity == 0 and verdict.get("operation") == "remove" and verdict.get("allowed") is True:
                unit_clean = sku.selling_unit.lower()
            options = verdict.get("quantity_options") or []
            valid_options = isinstance(options, list) and all(isinstance(n, int) and not isinstance(n, bool) for n in options)
            allowed = (valid_options and verdict.get("allowed") is True and verdict.get("resolved_quantity") == quantity
                       and not isinstance(verdict.get("resolved_quantity"), bool)
                       and (len(set(options)) <= 1 or verdict.get("explicitly_resolved") is True))
            if not allowed:
                if verdict.get("error_code") == "QUANTITY_MISMATCH":
                    return self._log("upsert_cart_item", args, {"ok": False, "error_code": "QUANTITY_MISMATCH",
                        "requested_quantity": verdict.get("resolved_quantity"), "expected_unit": verdict.get("expected_unit"),
                        "message": "The retailer count is already clear. Retry their exact requested_quantity with the canonical unit. Do not cap it to stock without their consent. Do not ask them for the count again."})
                if verdict.get("error_code") in {"QUANTITY_CHECK_UNAVAILABLE", "UNIT_MISMATCH"} or verdict.get("unrelated_item"):
                    return self._log("upsert_cart_item", args, {"ok": False,
                        "error_code": verdict.get("error_code", "UNRELATED_ITEM"),
                        "message": "This turn does not authorize changing this line. If PRODUCT_MISMATCH, the spoken brand conflicts with this catalog SKU: ask whether the catalog product was intended before adding it. Keep any current cart value and process other clear items. Do not create a quantity clarification for an unrelated item."})
                if not valid_options:
                    options = []
                self.session.pending_clarification = {
                    "type": "semantic_quantity", "sku_id": sid, "options": options,
                    "original_request": self.session.transcript[-1]["text"],
                }
                self.session.quantity_clarifications[sid] = dict(self.session.pending_clarification)
                self.session.last_readback_version = -1
                self.session.readback_delivered = False
                self.session.confirmation_decision = None
                return self._log("upsert_cart_item", args, {"ok": False, "error_code": "CLARIFY_QUANTITY",
                    "sku_id": sid, "quantity_options": options, "resolved_quantity": verdict.get("resolved_quantity"),
                    "expected_unit": verdict.get("expected_unit"),
                    "instruction": "If a single count is resolved, retry that exact count with the canonical unit; otherwise clarify ONLY this item. Do not ask how many units a pack contains unless the retailer actually requested boxes/cartons.",
                    "message": "The retailer has not clearly authorized this exact item count. Ask which quantity they mean, retaining the product/pack context. Do not add this item or offer an add-on until clarified."})

        if existing and existing.quantity == quantity and unit_clean == sku.selling_unit.lower():
            return self._log("upsert_cart_item", args, {"ok": True, "unchanged": True,
                "updated_item": existing.to_dict(), "cart": self.session.cart_summary()})

        # Guardrail 1: Never guess pack conversion for boxes/cartons (CS07)
        if unit_clean in BULK_UNMAPPED_UNITS or any(word in re.findall(r"[a-z]+", unit_clean) for word in BULK_UNMAPPED_UNITS):
            self.session.pending_clarification = {"type": "unit", "sku_id": sid}
            return self._log(
                "upsert_cart_item",
                args,
                {
                    "ok": False,
                    "error_code": "CLARIFY_SELLING_UNIT",
                    "sku_id": sid,
                    "product_name": f"{sku.product_name} {sku.pack_size}",
                    "selling_unit": sku.selling_unit,
                    "message": (
                        f"Box-to-{sku.selling_unit} conversion is not supplied in Product_Master. "
                        f"Ask the retailer how many individual {sku.selling_unit}s/units they want; do not guess."
                    ),
                },
            )

        # Guardrail 2: Dynamic multi-unit pack conversion (e.g. '5-litre pack' when spoken in 'litres')
        effective_qty = int(quantity)
        is_dozen = (
            unit_clean in DOZEN_UNITS
            or any(word in re.findall(r"[a-z]+", unit_clean) for word in DOZEN_UNITS)
            or any(d in unit_clean for d in DOZEN_UNITS if not d.isascii())
        )
        if is_dozen:
            effective_qty *= 12
            args["converted_from"] = f"{quantity} dozen"
        pack_mult, pack_uom = sku.pack_multiplier
        if pack_mult > 1 and pack_uom and unit_clean != sku.selling_unit.lower() and (pack_uom in unit_clean or (pack_uom == "litre" and "liter" in unit_clean)):
            if effective_qty % pack_mult != 0:
                return self._log(
                    "upsert_cart_item",
                    args,
                    {
                        "ok": False,
                        "error_code": "CLARIFY_SELLING_UNIT",
                        "sku_id": sid,
                        "selling_unit": sku.selling_unit,
                        "message": f"{sku.product_name} {sku.pack_size} is sold as {sku.selling_unit}. Clarify how many {sku.selling_unit}s the retailer wants.",
                    },
                )
            effective_qty = effective_qty // pack_mult

        if effective_qty < 0:
            return self._log(
                "upsert_cart_item",
                args,
                {"ok": False, "error_code": "INVALID_QUANTITY", "message": "Quantity cannot be negative."},
            )

        # Explicit deletion is independent of the pack's unit spelling.
        if effective_qty == 0:
            self.session.note_declined_sku(sid)
            existed = sid in self.session.cart
            self.session.cart.pop(sid, None)
            if existed:
                self.session.cart_version += 1
                self._invalidate_readback()
            self._resolve_quantity(sid)
            if existed:
                self.session.state = "ORDER_BUILDING"
            result = {"ok": True, "removed": sid, "previous_quantity": existing.quantity if existing else 0,
                      "operation": "remove", "quantity_units": 0, "cart": self.session.cart_summary()}
            if self.turn_start_quantities is not None and verdict and verdict.get("operation"):
                self.operation_results[sid] = result
            return self._log("upsert_cart_item", args, result)

        if effective_qty < sku.moq_units:
            return self._log(
                "upsert_cart_item",
                args,
                {
                    "ok": False,
                    "error_code": "BELOW_MOQ",
                    "moq_units": sku.moq_units,
                    "message": f"Minimum order quantity for {sku.product_name} {sku.pack_size} is {sku.moq_units} {sku.selling_unit}.",
                },
            )

        # Guardrail 3: Live distributor stock validation (CS03 & CS13)
        available = self.store.get_stock(self.session.distributor_id, sid)
        if available <= 0:
            subs = self.recommender.find_in_stock_substitutes(self.session.distributor_id, sku, limit=2)
            return self._log(
                "upsert_cart_item",
                args,
                {
                    "ok": False,
                    "error_code": "OUT_OF_STOCK",
                    "sku_id": sid,
                    "product_name": f"{sku.product_name} {sku.pack_size}",
                    "available_stock_units": 0,
                    "in_stock_alternatives": subs,
                    "message": f"{sku.product_name} {sku.pack_size} is out of stock (0 units). Offer only relevant in-stock alternatives.",
                },
            )

        if effective_qty > available:
            return self._log(
                "upsert_cart_item",
                args,
                {
                    "ok": False,
                    "error_code": "INSUFFICIENT_STOCK",
                    "sku_id": sid,
                    "product_name": f"{sku.product_name} {sku.pack_size}",
                    "requested_units": effective_qty,
                    "available_stock_units": available,
                    "message": (
                        f"Only {available} {sku.selling_unit}(s) of {sku.product_name} {sku.pack_size} are available at distributor "
                        f"{self.session.distributor_id}. State {available} units and ask whether to revise to {available} or split/follow up."
                    ),
                },
            )

        if is_dozen:
            return self._log("upsert_cart_item", args, self._propose_quantity_change(sid, existing.quantity if existing else 0, effective_qty))

        self.session.cart[sid] = CartItem(
            sku_id=sid,
            brand=sku.brand,
            product_name=sku.product_name,
            pack_size=sku.pack_size,
            selling_unit=sku.selling_unit,
            quantity=effective_qty,
            unit_billing_price_inr=sku.distributor_billing_price_inr,
            unit_mrp_inr=sku.mrp_inr,
        )
        self.session.cart_version += 1
        self._invalidate_readback()
        self._resolve_quantity(sid)
        self.session.identity_verified = True
        self.session.state = "ORDER_BUILDING"

        result = {"ok": True, "updated_item": self.session.cart[sid].to_dict(),
                  "previous_quantity": existing.quantity if existing else 0,
                  "operation": (verdict or {}).get("operation", "set"),
                  "operand": (verdict or {}).get("operand", quantity),
                  "available_stock_units": available, "cart": self.session.cart_summary()}
        if self.turn_start_quantities is not None and verdict and verdict.get("operation"):
            self.operation_results[sid] = result
        return self._log("upsert_cart_item", args, result)

    def _propose_quantity_change(self, sid, current, target):
        self.session.pending_requests[sid] = {
            "sku_id": sid, "status": "CONFIRM_QUANTITY_CHANGE", "current_quantity": current,
            "target_quantity": target, "quantity": target, "operation": "set",
            "proposed_on_turn": len(self.session.transcript),
        }
        self._invalidate_readback()
        self.session.state = "ORDER_BUILDING"
        return {"ok": False, "error_code": "CONFIRM_QUANTITY_CHANGE", "current_quantity": current,
                "target_quantity": target, "message": "Read back the exact resulting piece count and obtain explicit acceptance before applying. The draft is unchanged."}

    def change_cart_item(self, sku_id: str, operation: str, quantity: int = 0, unit_spoken: str = "piece", confirm_before_apply: bool = False):
        sku = self.store.get_product(sku_id)
        sid = sku.sku_id if sku else sku_id
        if operation not in {"set", "increase", "decrease", "remove", "multiply"} or type(quantity) is not int or quantity < 0:
            return self._log("change_cart_item", {"sku_id": sid}, {"ok": False, "error_code": "INVALID_OPERATION"})
        if operation=='remove' and quantity>0:
            operation='decrease'
        baseline = (self.turn_start_quantities if self.turn_start_quantities is not None else
                    {key:item.quantity for key,item in self.session.cart.items()}).get(sid, 0)
        if operation in {'decrease','multiply'} and baseline == 0:
            return self._log('change_cart_item', {'sku_id':sid,'operation':operation},
                             {'ok':False,'error_code':'NO_DRAFT_LINE','message':'There is no saved count to reduce or multiply. Ask for the exact new item count.'})
        if not self.session.identity_verified:
            return self._log("change_cart_item", {"sku_id": sid}, {"ok": False, "error_code": "IDENTITY_NOT_VERIFIED", "message": "Verify the retailer before proposing a cart change."})
        if not sku or self.session.state in {"ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"}:
            return self.upsert_cart_item(sku_id, quantity, unit_spoken)
        if operation != "remove" and normalize_selling_unit(unit_spoken) in DOZEN_UNITS:
            quantity *= 12
            unit_spoken = sku.selling_unit if sku else "piece"
            confirm_before_apply = True
        elif sku and operation in {"increase", "decrease"}:
            pack_mult, pack_uom = sku.pack_multiplier
            unit = normalize_selling_unit(unit_spoken)
            if pack_mult > 1 and pack_uom and unit != sku.selling_unit.lower() and (pack_uom in unit or (pack_uom == "litre" and "liter" in unit)):
                if quantity % pack_mult:
                    return self._log("change_cart_item", {"sku_id": sid}, {"ok": False, "error_code": "CLARIFY_SELLING_UNIT", "message": "Give the exact number of whole catalog packs."})
                quantity //= pack_mult
                unit_spoken = sku.selling_unit
        target = {"set": quantity, "increase": baseline+quantity, "decrease": baseline-quantity,
                  "remove": 0, "multiply": baseline*quantity}[operation]
        if target < 0:
            return self._log("change_cart_item", {"sku_id": sid, "operation": operation, "quantity": quantity},
                             {"ok": False, "error_code": "INVALID_QUANTITY", "message": "The resulting quantity cannot be negative."})
        if confirm_before_apply:
            available = self.store.get_stock(self.session.distributor_id, sid)
            if target > available:
                return self._log("change_cart_item", {"sku_id": sid}, {"ok": False, "error_code": "INSUFFICIENT_STOCK", "available_stock_units": available, "requested_units": target})
            return self._log("change_cart_item", {"sku_id": sid, "operation": operation}, self._propose_quantity_change(sid, baseline, target))
        return self.upsert_cart_item(sid, target, sku.selling_unit if sku and operation == "remove" else unit_spoken)

    def get_optional_offer(self) -> dict[str, Any]:
        """Return one stock-checked add-on and remember which offer awaits a reply."""
        if self.session.state in ("ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"):
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "CALL_CLOSED"})
        if self.session.state == "READBACK_PENDING":
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "READBACK_IN_PROGRESS"})
        if not self.session.identity_verified or not self.session.cart:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "CART_REQUIRED"})
        if self.session.quantity_clarifications:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "UNRESOLVED_QUANTITY"})
        if self.session.pending_requests or self.session.unresolved_requests:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "UNRESOLVED_PRODUCT"})
        if self.session.optional_offer_suppressed:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "OFFER_SUPPRESSED",
                "message": "Respect the retailer preference or constraint. Do not offer another product; finish their requested draft or handle the follow-up."})
        if self.session.cross_sell_offered:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "OFFER_ALREADY_MADE"})
        if self.session.pending_clarification:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "PENDING_REQUEST",
                "message": "Resolve the current pack, unit, stock or item question before suggesting an add-on."})
        last_user = next((t["text"] for t in reversed(self.session.transcript) if t["role"] == "user"), "")
        if FINISH_INTENT.search(last_user.lower()):
            # "Haan, confirm kar dijiye" is not the moment to sell: a "yes" would then be ambiguous.
            return self._log("get_optional_offer", {}, {
                "ok": False, "error_code": "RETAILER_ASKED_TO_FINISH",
                "message": "The retailer asked to confirm or finish. Skip the offer and call get_cart_readback.",
            })
        complained_skus: set[str] = set()
        for rec in self.session.generated_records:
            if rec.get("record_type") != "CRM_ESCALATION_TICKET":
                continue
            rel_id = rec.get("related_sku_id")
            if rel_id in self.store.products:
                complained_skus.add(rel_id)
                continue
            r_sum = str(rec.get("summary") or "").casefold()
            if r_sum:
                matched_c = [p.sku_id for p in self.store.products.values() if p.product_name.casefold() in r_sum]
                if len(matched_c) == 1:
                    complained_skus.add(matched_c[0])
        offer = self.recommender._pick_cross_sell(
            self.session.retailer_id,
            exclude_sku_ids=set(self.session.cart) | complained_skus | set(self.session.declined_skus),
            cart_sku_ids=self.session.cart,
        )
        if not offer or offer["sku_id"] in self.session.cart or self.store.get_stock(
            self.session.distributor_id, offer["sku_id"]
        ) <= 0:
            return self._log("get_optional_offer", {}, {"ok": False, "error_code": "NO_STOCKED_OFFER"})
        self.session.cross_sell_offered = True
        self.session.optional_offer = offer
        self.session.offer_status = "prepared"
        self.session.pending_clarification = {"type": "cross_sell_offer", "sku_id": offer["sku_id"]}
        return self._log("get_optional_offer", {}, {"ok": True, "offer": offer,
            "instruction": "Offer only this item once. Use one fact from retailer_context or pack_value_comparison to explain relevance, then one optional question. Do not list the entire sales rationale or claim demand. If declined, read back the existing draft. Never add recommended_qty automatically."})

    # 4. get_cart_readback
    def get_cart_readback(self) -> dict[str, Any]:
        """Freeze current cart version for mandatory full read-back before confirm_order (CS01, CS17)."""
        if self.session.state == "ORDER_CONFIRMED":
            return self._log("get_cart_readback", {}, {"ok": False, "error_code": "ORDER_ALREADY_CONFIRMED"})
        if self.session.state in {"CLOSED_NO_ORDER", "CALLBACK_SCHEDULED"}:
            return self._log("get_cart_readback", {}, {"ok": False, "error_code": "CALL_CLOSED"})
        if self.session.quantity_clarifications:
            return self._log("get_cart_readback", {}, {"ok": False, "error_code": "PENDING_QUANTITY_CLARIFICATION",
                             "message": "Clarify each pending count, or explicitly remove the declined request with quantity 0, before readback. Do not drop an unresolved requested item."})
        if (self.session.pending_clarification or {}).get("type") == "cart_item_choice":
            return self._log("get_cart_readback", {}, {"ok": False, "error_code": "PENDING_CART_CHANGE",
                             "message": "Ask which cart item the retailer wants to change before reading back or placing the order."})
        if not self.session.cart:
            return self._log(
                "get_cart_readback",
                {},
                {"ok": False, "error_code": "EMPTY_CART", "message": "Cart is currently empty."},
            )

        if (self.session.pending_clarification or {}).get("type") == "cross_sell_offer":
            self.session.pending_clarification = None
        if self.session.pending_requests:
            return self._log("get_cart_readback", {}, {"ok": False, "error_code": "UNRESOLVED_REQUESTS",
                "pending_requests": self.session.pending_requests, "message": "Resolve or explicitly decline each requested change before readback."})
        same_summary = (self.session.last_readback_version == self.session.cart_version
                        and (self.session.readback_language or self.session.active_language) == self.session.active_language
                        and self.session.readback_id and readback_complete(self.session.readback_text, self.session.cart_summary()))
        if not same_summary:
            self.session.readback_id = uuid.uuid4().hex
            self.session.readback_text = ""
            self.session.readback_delivered = not self.session.audio_delivery_required
        self.session.readback_language = self.session.active_language
        self.session.confirmation_decision = None
        self.session.last_readback_version = self.session.cart_version
        self.session.readback_transcript_index = len(self.session.transcript)
        self.session.state = "READBACK_PENDING"
        self.session.last_question = {"kind": "confirmation", "cart_version": self.session.cart_version}
        summary = self.session.cart_summary()
        return self._log(
            "get_cart_readback",
            {},
            {
                "ok": True,
                "readback_version": self.session.last_readback_version,
                "summary": summary,
                "unresolved_requests": list(self.session.unresolved_requests),
                "instruction": (
                    "Mention any unresolved product was NOT added, then read back every SKU, pack size, quantity, and total distributor billing value in INR, "
                    "then ask the retailer for explicit confirmation before calling confirm_order."
                ),
            },
        )

    # 5. confirm_order
    def confirm_order(self, retailer_confirmation_quote: str) -> dict[str, Any]:
        """Confirm order ONLY after explicit readback on the latest cart version."""
        quote = (retailer_confirmation_quote or "").strip()
        args = {"retailer_confirmation_quote": quote}

        if self.session.state == "ORDER_CONFIRMED":
            order = next(
                (record for record in self.session.generated_records if record.get("record_type") == "OMS_SALES_ORDER"),
                None,
            )
            return self._log("confirm_order", args, {"ok": True, "oms_order": order, "already_confirmed": True})

        if self.session.state in {"CLOSED_NO_ORDER", "CALLBACK_SCHEDULED"}:
            return self._log("confirm_order", args, {"ok": False, "error_code": "CALL_CLOSED"})

        if self.session.pending_requests:
            return self._log("confirm_order", args, {"ok": False, "error_code": "UNRESOLVED_REQUESTS"})
        if self.session.quantity_clarifications:
            return self._log("confirm_order", args, {"ok": False, "error_code": "PENDING_QUANTITY_CLARIFICATION"})

        if not self.session.cart:
            return self._log(
                "confirm_order",
                args,
                {"ok": False, "error_code": "EMPTY_CART", "message": "Cannot confirm an empty cart."},
            )

        if self.session.last_readback_version != self.session.cart_version:
            return self._log(
                "confirm_order",
                args,
                {
                    "ok": False,
                    "error_code": "READBACK_REQUIRED_FIRST",
                    "message": "Cart was modified or not yet read back. Call get_cart_readback() and confirm with the retailer first.",
                },
            )

        readback_index = self.session.readback_transcript_index
        turns = self.session.transcript
        decision = self.session.confirmation_decision
        current_consent = bool(decision and decision.get("context_checked") is True and decision.get("intent") == "confirm"
            and decision.get("turn_index") == len(turns)-1
            and decision.get("cart_version") == self.session.cart_version
            and decision.get("readback_id") == self.session.readback_id)
        readback_was_spoken = (
            readback_index >= 0
            and len(turns) >= readback_index + 2
            and (len(turns) == readback_index + 2 or current_consent)
            and turns[readback_index]["role"] == "assistant"
            and turns[-1]["role"] == "user"
        )
        if not readback_was_spoken:
            return self._log("confirm_order", args, {
                "ok": False, "error_code": "READBACK_RESPONSE_REQUIRED",
                "message": "Read back the complete current order and wait for a new retailer response.",
            })
        if not readback_complete(turns[readback_index]["text"], self.session.cart_summary()):
            return self._log("confirm_order", args, {"ok": False, "error_code": "COMPLETE_READBACK_REQUIRED"})
        if self.session.audio_delivery_required and not self.session.readback_delivered:
            return self._log("confirm_order", args, {"ok": False, "error_code": "READBACK_NOT_DELIVERED",
                             "message": "The complete readback has not finished. Repeat it and wait for a fresh response."})
        # Consent is judged on what the retailer actually said (server transcript), never on the
        # model's paraphrase of it: an LLM cannot fabricate or reword its way to a confirmed order.
        quote = turns[-1]["text"].strip()
        decision = self.session.confirmation_decision
        agreed = is_affirmative_confirmation(quote) if decision is None else (
            decision.get("intent") == "confirm"
            and decision.get("turn_index") == len(turns)-1
            and decision.get("cart_version") == self.session.cart_version
            and decision.get("readback_id") == self.session.readback_id
        )
        if not agreed:
            return self._log("confirm_order", args, {
                "ok": False, "error_code": "EXPLICIT_CONFIRMATION_REQUIRED",
                "message": "The retailer has not explicitly agreed to place this order.",
            })

        # Re-verify stock at commit time
        for sid, item in self.session.cart.items():
            avail = self.store.get_stock(self.session.distributor_id, sid)
            if item.quantity > avail:
                return self._log(
                    "confirm_order",
                    args,
                    {
                        "ok": False,
                        "error_code": "STOCK_CHANGED",
                        "sku_id": sid,
                        "available_stock_units": avail,
                        "message": f"Stock for {item.product_name} {item.pack_size} dropped to {avail}. Update cart and re-readback.",
                    },
                )

        if self.sink is None:
            for sid, item in self.session.cart.items():
                self.store.deduct_stock(self.session.distributor_id, sid, item.quantity)

        summary = self.session.cart_summary()
        order_id = f"ORD-{utc_now_iso()[:10].replace('-', '')}-{uuid.uuid4().hex[:6].upper()}"
        oms_order = {
            "record_type": "OMS_SALES_ORDER",
            "order_id": order_id,
            "timestamp": utc_now_iso(),
            "session_id": self.session.session_id,
            "retailer_id": self.session.retailer_id,
            "retailer_name": self.session.retailer_name,
            "distributor_id": self.session.distributor_id,
            "language_used": self.session.active_language,
            "line_items": summary["items"],
            "total_units": summary["total_units"],
            "total_order_value_inr": summary["total_order_value_inr"],
            "pricing_basis": "Distributor_Billing_Price_INR",
            "confirmation_status": "CONFIRMED",
            "retailer_confirmation_quote": quote,
        }
        previous_state = self.session.state
        self.session.state = "ORDER_CONFIRMED"
        try:
            self._record_output(oms_order)
        except StockConflict as exc:
            self.session.state = previous_state
            return self._log("confirm_order", args, {"ok": False, "error_code": "STOCK_CHANGED",
                             "sku_id": exc.sku_id, "available_stock_units": exc.available})

        return self._log("confirm_order", args, {"ok": True, "oms_order": oms_order})

    # 6. schedule_callback
    def schedule_callback(
        self,
        preferred_time: str,
        reason: str = "Retailer requested callback",
        day_offset: int | None = None,
        target_weekday: str | None = None,
        target_hour_24: int | None = None,
        target_minute: int | None = None,
        relative_delay_minutes: int | None = None,
    ) -> dict[str, Any]:
        """Record a callback task when retailer is busy or declines now but agrees to callback (CS02)."""
        if preferred_time is not None and not isinstance(preferred_time, str):
            return self._log('schedule_callback', {}, {'ok': False, 'error_code': 'INVALID_CALLBACK_TIME'})
        preferred_time = (preferred_time or '').strip()
        args = {"preferred_time": preferred_time, "reason": reason}
        if self.session.state == "CALLBACK_SCHEDULED":
            existing = next((r for r in self.session.generated_records if r.get("record_type") == "CALLBACK_TASK"), None)
            return self._log("schedule_callback", args, {"ok": True, "callback_task": existing, "already_scheduled": True})
        if not preferred_time or len(preferred_time) > 300:
            self.session.pending_clarification = {"type": "callback_time"}
            return self._log("schedule_callback", args, {"ok": False, "error_code": "CALLBACK_TIME_REQUIRED",
                             "message": "Ask for a convenient callback time before creating a task."})
        if self.session.state in {"ORDER_CONFIRMED", "CLOSED_NO_ORDER"}:
            return self._log("schedule_callback", args, {"ok": False, "error_code": "CALL_CLOSED"})
        from app.config import runtime_config as _rt_cfg
        from app.recommendation_engine import RecommendationEngine

        pref = self.store.preferences.get(self.session.retailer_id)
        window_str = pref.preferred_calling_window if pref else "10:00-19:00"
        prior_attempts = 0
        if self.sink is not None:
            from datetime import datetime, timezone
            now_dt = datetime.now(timezone.utc)
            scoped_recs = self.sink.records_for_dataset(getattr(self.store, "dataset_key", None))
            for r in scoped_recs:
                if r.get("record_type") != "CALLBACK_TASK" or r.get("retailer_id") != self.session.retailer_id:
                    continue
                ts = r.get("timestamp")
                try:
                    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    from app.call_lifecycle import BUSINESS_TIMEZONE
                    if dt <= now_dt and dt.astimezone(BUSINESS_TIMEZONE).date() == now_dt.astimezone(BUSINESS_TIMEZONE).date():
                        prior_attempts += 1
                except Exception:
                    prior_attempts += 1
        call_hour = self.session.simulated_hour if self.session.simulated_hour is not None else _rt_cfg.simulated_hour
        schedule = RecommendationEngine.compute_callback_schedule(
            preferred_time_text=preferred_time,
            calling_window=window_str,
            simulated_hour=call_hour,
            prior_attempts=prior_attempts,
            day_offset=day_offset,
            target_weekday=target_weekday,
            target_hour_24=target_hour_24,
            target_minute=target_minute,
            relative_delay_minutes=relative_delay_minutes,
        )
        from app.call_lifecycle import CALLBACK_GRACE_MS, align_callback_clock
        now_ms = int(time.time() * 1000)
        schedule = align_callback_clock(schedule, now_ms, self.session.simulated_hour if self.session.simulated_hour is not None else _rt_cfg.simulated_hour)
        task = {
            "created_at_epoch_ms": now_ms,
            "expires_at_epoch_ms": schedule["next_call_at_epoch_ms"] + CALLBACK_GRACE_MS,
            "record_type": "CALLBACK_TASK",
            "callback_id": f"CB-{uuid.uuid4().hex[:6].upper()}",
            "timestamp": utc_now_iso(),
            "session_id": self.session.session_id,
            "retailer_id": self.session.retailer_id,
            "retailer_name": self.session.retailer_name,
            "distributor_id": self.session.distributor_id,
            "preferred_callback_time": preferred_time,
            "reason": reason,
            "status": "MAX_ATTEMPTS_ESCALATE_TSM" if schedule["max_attempts_reached"] else "SCHEDULED",
            **schedule,
        }
        if self.session.state != "ORDER_CONFIRMED":
            self.session.state = "CALLBACK_SCHEDULED"
        self._record_output(task)
        return self._log("schedule_callback", args, {"ok": True, "callback_task": task})

    # 7. log_complaint_or_escalation
    def log_complaint_or_escalation(
        self, category: str, summary: str, related_sku_id: str = ""
    ) -> dict[str, Any]:
        """Log complaint about previous order (CS06) or human sales rep escalation (CS10)."""
        current_words = next((t["text"] for t in reversed(self.session.transcript) if t["role"] == "user"), "")
        explicit = [p.sku_id for p in self.store.products.values()
                    if f"{p.product_name} {p.pack_size}".casefold() in current_words.casefold()]
        if len(explicit) == 1:
            related_sku_id = explicit[0]
        if not related_sku_id and summary:
            sum_low = summary.casefold()
            matched_skus = [
                p.sku_id for p in self.store.products.values()
                if p.product_name.casefold() in sum_low
            ]
            if len(matched_skus) == 1:
                related_sku_id = matched_skus[0]
        args = {"category": category, "summary": summary, "related_sku_id": related_sku_id}
        cat_low = (category or "").strip().lower()
        keep_open = any(
            k in cat_low
            for k in (
                "complaint", "previous", "wrong", "damaged", "missing", "delivery",
                "discount", "scheme", "stock", "shortage", "remaining", "partial",
            )
        )
        # If this session already has an open complaint ticket of the same kind, enrich it with
        # follow-up details (product / billing / shortage) instead of duplicating CRM tickets.
        existing = next(
            (
                r for r in reversed(self.session.generated_records)
                if r.get("record_type") == "CRM_ESCALATION_TICKET"
                and (r.get("category") or "").strip().lower() == cat_low
            ),
            None,
        )
        if existing is not None and keep_open:
            prev_sum = str(existing.get("summary") or "").strip()
            if summary and summary not in prev_sum:
                existing["summary"] = f"{prev_sum} | Follow-up: {summary}" if prev_sum else summary
            if related_sku_id and not existing.get("related_sku_id"):
                existing["related_sku_id"] = related_sku_id
            existing["timestamp"] = utc_now_iso()
            if self.session.state == "CALL_INITIATED":
                self.session.identity_verified = True
                self.session.state = "IDENTITY_VERIFIED"
            return self._log("log_complaint_or_escalation", args, {"ok": True, "escalation_ticket": existing, "updated_existing": True})

        ticket = {
            "record_type": "CRM_ESCALATION_TICKET",
            "ticket_id": f"ESC-{uuid.uuid4().hex[:6].upper()}",
            "timestamp": utc_now_iso(),
            "session_id": self.session.session_id,
            "retailer_id": self.session.retailer_id,
            "retailer_name": self.session.retailer_name,
            "distributor_id": self.session.distributor_id,
            "category": category,
            "summary": summary,
            "related_sku_id": related_sku_id or None,
            "status": "OPEN_HUMAN_FOLLOWUP",
        }
        if keep_open:
            if self.session.state == "CALL_INITIATED":
                self.session.identity_verified = True
                self.session.state = "IDENTITY_VERIFIED"
        elif cat_low in {"human_request", "human_requested", "human_rep_requested", "sales_rep_request", "human_handoff", "order_clarification"} and self.session.state != "ORDER_CONFIRMED":
            self.session.state = "ESCALATED"
        elif self.session.state not in ("ORDER_CONFIRMED", "ORDER_BUILDING", "READBACK_PENDING"):
            self.session.state = "ESCALATED"
        self._record_output(ticket)
        return self._log("log_complaint_or_escalation", args, {"ok": True, "escalation_ticket": ticket})

    # 8. record_preference_or_insight
    def record_preference_or_insight(
        self,
        do_not_call: bool = False,
        market_insight: str = "",
        close_without_order: bool = False,
    ) -> dict[str, Any]:
        """Record DNC opt-out (CS16), competitor/demand signal (CS19), or polite no-order close (CS09)."""
        args = {
            "do_not_call": do_not_call,
            "market_insight": market_insight,
            "close_without_order": close_without_order,
        }
        if market_insight is not None and not isinstance(market_insight, str):
            return self._log('record_preference_or_insight', args,
                             {'ok': False, 'error_code': 'INVALID_INSIGHT_TEXT'})
        market_insight = (market_insight or '').strip()
        created: list[dict[str, Any]] = []

        if do_not_call:
            if self.sink is None:
                self.store.set_dnc_flag(self.session.retailer_id, True)
            dnc_rec = {
                "record_type": "DNC_PREFERENCE_UPDATE",
                "timestamp": utc_now_iso(),
                "session_id": self.session.session_id,
                "retailer_id": self.session.retailer_id,
                "retailer_name": self.session.retailer_name,
                "do_not_call_flag": "Yes",
            }
            if self.session.state != "ORDER_CONFIRMED":
                if self.session.cart:
                    self.session.cart.clear()
                    self.session.cart_version += 1
                self.session.pending_requests.clear()
                self.session.quantity_clarifications.clear()
                self._invalidate_readback()
            self.session.state = "CLOSED_NO_ORDER"
            self._record_output(dnc_rec)
            created.append(dnc_rec)

        if market_insight.strip():
            ins_rec = {
                "record_type": "MARKET_DEMAND_INSIGHT",
                "insight_id": f"INS-{uuid.uuid4().hex[:6].upper()}",
                "timestamp": utc_now_iso(),
                "session_id": self.session.session_id,
                "retailer_id": self.session.retailer_id,
                "retailer_name": self.session.retailer_name,
                "distributor_id": self.session.distributor_id,
                "insight_summary": market_insight.strip(),
            }
            self._record_output(ins_rec)
            created.append(ins_rec)

        if close_without_order and self.session.state != "ORDER_CONFIRMED":
            if self.session.cart:
                self.session.cart.clear()
                self.session.cart_version += 1
            self.session.pending_requests.clear()
            self.session.quantity_clarifications.clear()
            self._invalidate_readback()
            if self.session.state != "CALLBACK_SCHEDULED":
                self.session.state = "CLOSED_NO_ORDER"

        return self._log(
            "record_preference_or_insight",
            args,
            {"ok": True, "records_created": created, "state": self.session.state},
        )
