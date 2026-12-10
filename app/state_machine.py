"""Stateful call session, versioned cart, and verification gating."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from typing import Any, Literal
import re
from app.speech_style import natural_line_bindings
import copy

CallState = Literal[
    "CALL_INITIATED",
    "IDENTITY_VERIFIED",
    "ORDER_BUILDING",
    "READBACK_PENDING",
    "CALL_DROPPED",
    "ORDER_CONFIRMED",
    "CALLBACK_SCHEDULED",
    "ESCALATED",
    "CLOSED_NO_ORDER",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class CartItem:
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    selling_unit: str
    quantity: int
    unit_billing_price_inr: float
    unit_mrp_inr: float

    @property
    def line_total_inr(self) -> float:
        return round(self.quantity * self.unit_billing_price_inr, 2)

    @property
    def line_mrp_inr(self) -> float:
        return round(self.quantity * self.unit_mrp_inr, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku_id": self.sku_id,
            "brand": self.brand,
            "product_name": self.product_name,
            "pack_size": self.pack_size,
            "selling_unit": self.selling_unit,
            "quantity_units": self.quantity,
            "unit_billing_price_inr": self.unit_billing_price_inr,
            "unit_mrp_inr": self.unit_mrp_inr,
            "line_value_inr": self.line_total_inr,
        }


@dataclass
class CallSession:
    session_id: str
    retailer_id: str
    retailer_name: str
    distributor_id: str
    active_language: str
    state: CallState = "CALL_INITIATED"
    identity_verified: bool = False
    cart: dict[str, CartItem] = field(default_factory=dict)
    cart_version: int = 0
    last_readback_version: int = -1
    readback_transcript_index: int = -1
    readback_id: str | None = None
    readback_text: str = ""
    readback_language: str | None = None
    readback_delivered: bool = False
    audio_delivery_required: bool = False
    confirmation_decision: dict[str, Any] | None = None
    cross_sell_offered: bool = False
    declined_skus: list[str] = field(default_factory=list)
    objection_handled: dict[str, int] = field(default_factory=dict)
    optional_offer_suppressed: bool = False
    optional_offer_suppression_reason: str | None = None
    optional_offer: dict[str, Any] | None = None
    pending_clarification: dict[str, Any] | None = None
    quantity_clarifications: dict[str, dict[str, Any]] = field(default_factory=dict)
    unresolved_requests: list[str] = field(default_factory=list)
    pending_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_question: dict[str, Any] | None = None
    speaker_handoffs: list[dict[str, Any]] = field(default_factory=list)
    confusion_count: int = 0
    clarification_progress: dict[str, Any] = field(default_factory=dict)
    offer_status: str = "none"
    # History-based replenishment pitch: the exact SKUs/quantities spoken in the opening,
    # so a follow-up can offer the ones the retailer has not yet addressed (once per call).
    replenishment_pitch: dict[str, Any] | None = None
    replenishment_followup_done: bool = False
    transcript: list[dict[str, Any]] = field(default_factory=list)
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    generated_records: list[dict[str, Any]] = field(default_factory=list)
    usage_events: list[dict[str, Any]] = field(default_factory=list)
    dropped_at: str | None = None
    dropped_from_state: str | None = None
    resume_pending: bool = False
    resume_count: int = 0
    prior_call_decision: str | None = None
    order_context_start: int = 0
    simulated_hour: int | None = None
    unclear_audio_streak: int = 0
    waiting_for_retailer: bool = False
    tts_stream_tickets_issued: int = 0
    tts_stream_tickets_fetched: int = 0
    tts_stream_cache_hits: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    last_activity_at: str = field(default_factory=utc_now_iso)

    def to_storage(self):
        return asdict(self)

    @property
    def conversation_stage(self) -> str:
        if self.state in {"ORDER_CONFIRMED", "CALLBACK_SCHEDULED", "ESCALATED", "CLOSED_NO_ORDER", "CALL_DROPPED"}:
            return "CLOSING_OR_ESCALATION"
        if self.pending_requests or self.quantity_clarifications:
            return "ORDER_CAPTURE_AND_MODIFICATION"
        if self.state == "READBACK_PENDING":
            return "ORDER_SUMMARY_AND_CONFIRMATION"
        if not self.identity_verified:
            return "GREETING_AND_PERMISSION"
        if (self.pending_clarification or {}).get("type") == "cross_sell_offer":
            return "CROSS_SELL_SUGGESTION"
        if self.state == "IDENTITY_VERIFIED" and not self.cart and not self.pending_requests:
            return "HISTORY_RECAP_AND_REPLENISHMENT"
        return "ORDER_CAPTURE_AND_MODIFICATION"

    def note_declined_sku(self, sku_id: str | None) -> None:
        if sku_id and sku_id not in self.declined_skus:
            self.declined_skus.append(sku_id)

    def call_outcome_record(self) -> dict[str, Any] | None:
        outcomes = {"ORDER_CONFIRMED": "ORDER_CONFIRMED", "CALLBACK_SCHEDULED": "CALLBACK_SCHEDULED",
                    "ESCALATED": "ESCALATED", "CLOSED_NO_ORDER": "DECLINED"}
        if self.state not in outcomes:
            return None
        confirmed = next((r for r in reversed(self.generated_records) if r.get("record_type") == "OMS_SALES_ORDER"), None)
        callback = next((r for r in reversed(self.generated_records) if r.get("record_type") == "CALLBACK_TASK"), {})
        escalation = next((r for r in reversed(self.generated_records) if r.get("record_type") == "CRM_ESCALATION_TICKET"), {})
        lines = (confirmed or {}).get("line_items", []) if self.state == "ORDER_CONFIRMED" else []
        return {
            "session_id": self.session_id, "retailer_id": self.retailer_id, "distributor_id": self.distributor_id,
            "call_outcome": outcomes[self.state],
            "items": [{"sku": li["sku_id"], "qty": li["quantity_units"],
                       "unit_price": li["unit_billing_price_inr"], "line_total": li["line_value_inr"]} for li in lines],
            "total_order_value": (confirmed or {}).get("total_order_value_inr", 0) if self.state == "ORDER_CONFIRMED" else 0,
            "callback_time": callback.get("scheduled_for_iso") or callback.get("scheduled_at_display") or callback.get("preferred_callback_time"),
            "timestamp": self.last_activity_at,
            "escalation_reason": escalation.get("summary") or escalation.get("category"),
        }

    def order_conversation(self, limit: int = 5) -> list[dict[str, Any]]:
        return self.transcript[self.order_context_start:][-limit:]

    @classmethod
    def from_storage(cls, data):
        allowed = {f.name for f in fields(cls)}
        data = {k:v for k,v in data.items() if k in allowed}
        data["cart"] = {k:CartItem(**v) for k,v in data.get("cart", {}).items()}
        return cls(**data)

    def add_transcript(self, role: str, text: str, language: str | None = None) -> None:
        now = utc_now_iso()
        self.last_activity_at = now
        self.transcript.append(
            {
                "role": role,
                "text": text,
                "language": language or self.active_language,
                "timestamp": now,
            }
        )

    def add_usage_event(self, event: dict[str, Any]) -> None:
        self.usage_events.append(event)

    def add_tool_event(self, tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        self.tool_events.append(
            {
                "tool": tool_name,
                "args": args,
                "result": result,
                "timestamp": utc_now_iso(),
            }
        )

    def cart_summary(self) -> dict[str, Any]:
        items = [item.to_dict() for item in self.cart.values()]
        total_billing = round(sum(item.line_total_inr for item in self.cart.values()), 2)
        total_mrp = round(sum(item.line_mrp_inr for item in self.cart.values()), 2)
        total_units = sum(item.quantity for item in self.cart.values())
        return {
            "items": items,
            "total_units": total_units,
            "total_order_value_inr": total_billing,
            "total_mrp_value_inr": total_mrp,
            "estimated_retailer_margin_inr": round(total_mrp - total_billing, 2),
            "cart_version": self.cart_version,
            "unresolved_requests": list(self.unresolved_requests),
            "quantity_clarifications": copy.deepcopy(self.quantity_clarifications),
            "pending_requests": copy.deepcopy(self.pending_requests),
            "readback_verified": bool(self.cart and self.last_readback_version == self.cart_version),
        }

    def snapshot(self) -> dict[str, Any]:
        from app.cost_tracker import summarize_session_costs
        cart_sum = self.cart_summary()
        return {
            "session_id": self.session_id,
            "retailer_id": self.retailer_id,
            "retailer_name": self.retailer_name,
            "distributor_id": self.distributor_id,
            "active_language": self.active_language,
            "state": self.state,
            "conversation_stage": self.conversation_stage,
            "declined_skus": list(self.declined_skus),
            "objection_handled": dict(self.objection_handled),
            "identity_verified": self.identity_verified,
            "readback_id": self.readback_id,
            "readback_delivered": self.readback_delivered,
            "readback_language": self.readback_language,
            "last_question": self.last_question,
            "pending_requests": copy.deepcopy(self.pending_requests),
            "offer_status": self.offer_status,
            "audio_delivery_required": self.audio_delivery_required,
            "cross_sell_offered": self.cross_sell_offered,
            "optional_offer_suppressed": self.optional_offer_suppressed,
            "unresolved_requests": list(self.unresolved_requests),
            "quantity_clarifications": copy.deepcopy(self.quantity_clarifications),
            "dropped_at": self.dropped_at,
            "dropped_from_state": self.dropped_from_state,
            "resume_pending": self.resume_pending,
            "resume_count": self.resume_count,
            "prior_call_decision": self.prior_call_decision,
            "order_context_start": self.order_context_start,
            "simulated_hour": self.simulated_hour,
            "unclear_audio_streak": self.unclear_audio_streak,
            "waiting_for_retailer": self.waiting_for_retailer,
            "tts_telemetry": {
                "stream_tickets_issued": self.tts_stream_tickets_issued,
                "stream_tickets_fetched": self.tts_stream_tickets_fetched,
                "stream_cache_hits": self.tts_stream_cache_hits,
            },
            "created_at": self.created_at,
            "last_activity_at": self.last_activity_at,
            "cart": cart_sum,
            "cost_summary": summarize_session_costs(self.usage_events, order_value_inr=cart_sum.get("total_order_value_inr", 0.0)),
            "transcript": self.transcript,
            "tool_events": self.tool_events,
            "generated_records": self.generated_records,
        }


def readback_complete(text: str, summary: dict[str, Any]) -> bool:
    """Each catalog line must bind its own quantity; adjacent numbers cannot satisfy it."""
    spoken = re.sub(r"\s+", " ", text).casefold().replace(",", "")
    if not natural_line_bindings(text, summary["items"]):
        return False
    total = f"{summary['total_order_value_inr']:.2f}"
    amount = re.escape(total) if not total.endswith(".00") else re.escape(total[:-3]) + r"(?:\.00)?"
    return bool(re.search(r"(?<![\d.])" + amount + r"(?!\d|\.\d)", spoken))
