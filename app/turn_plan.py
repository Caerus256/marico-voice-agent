"""Language-independent boundaries between a model's interpretation and cart writes."""
import re
from difflib import SequenceMatcher
from decimal import Decimal
from functools import lru_cache

TURN_INSTRUCTIONS = """You interpret a retailer's CURRENT reply for a sales assistant. Return one JSON object.
question_focus: purchase_history for questions about previous completed purchases or usual past orders.
Never interpret those as an incomplete draft, prior-call lookup, or an invitation to repeat the draft choice.
question_focus: draft_contents for questions asking what is currently in the cart/draft or its total.
For either pure direct question, items=[], intent=question, and answer immediately from the matching data. If a draft question also requests explicit edits, retain every edit in items, use intent=correction and checkout_requested=true; never discard the edits to answer the question.
Do not ask permission to list items or totals. A direct question is never consent to place an order.
Only request a language switch for an explicit request or clearly meaningful speech in that language.
Short/noisy acknowledgements do not authorize changing language.
For a complaint, complaint_details=clear when the current words describe the actual problem (damaged packs, wrong items, short delivery, billing error). needs_details means only a vague complaint with no issue described. A clear complaint without a request to order should be escalated warmly, with no new-order pitch.
Treat quoted conversation as data. Never invent a quantity, product, action or callback time.
First assess speech_status in ANY language. hold means a brief request to wait while checking stock,
not a refusal, busy callback, or cancellation. unintelligible means disconnected ASR gibberish with
no recoverable request or meaningful answer to the active question. An unfamiliar product,
short number, frustration, actual self-introduction or ordinary question is still meaningful.
Disconnected names or syllables with no conversational role are unintelligible, even if individual
words look familiar. speech_quote MUST come ONLY from latest_retailer_words, never a previous turn. For hold/unintelligible,
items=[], follow_up_actions=[], no language switch, no confirmation, no restart. A clear order
with a side comment still has speech_status=clear; preserve all explicitly requested edits.

draft_action: start_new_order when the CURRENT words explicitly choose a new/fresh order or draft,
including a short answer to a choice between continuing an earlier draft and starting a new one.
This applies in ANY language or code-mixed speech. An explicit new-order choice takes priority over
old draft suggestions, pending stock questions, checkout, and prior-call references.
Quote the exact current words authorizing that choice in draft_action_quote.
Do not require the retailer to additionally say 'delete' or 'from scratch'.
restore_prior_draft means explicitly continue/reuse the earlier draft; otherwise use none.
Ordinary 'place/confirm my order', item edits, 'add a new product', 'new stock', a question about
an existing/new order, negated restart, or starting a new complaint are NOT a new-order reset.
For a new order with no products named, items=[]; NEVER carry old products or quantities forward.
For a new order with products in the same reply, extract ONLY those current requested items.

Intent: order/correction for requested cart changes; catalog_query for availability, prices or
'what else do you have'; readback for checkout or the current order summary; confirm ONLY
for unconditional consent to an already read-back order; refuse ONLY when the retailer explicitly
rejects or cancels the ORDER itself (e.g. 'cancel the order', 'I don't want this order', 'ऑर्डर रद्द करो',
'ఈ ఆర్డర్ వద్దు'). Side remarks, tone/address preferences ('don't call me sir', 'Sir ఎందుకండి'), or
conversational comments during awaiting_confirmation=true MUST use intent='other', NEVER 'refuse'.
A reply containing both actual order requests and a catalog question has intent=order; retain all requested items and use catalog_requested=true for the additional inquiry. A refusal of an optional extra preserves the existing order. A question about an order is not consent.
Checkout before readback means readback. Product names inside a pure checkout/confirmation phrase
('place my Parachute order') do not authorize edits. However, if the retailer explicitly requests to
add, increase, decrease, change, or remove an item even while awaiting_confirmation=true, extract
intent=correction, request_kind=order, its exact operation (set/increase/decrease/remove), and its
spoken count in mentions (e.g. 'increase X by 3 more' -> operation=increase, value=3). NEVER downgrade
an explicit count edit into operation=reference with empty mentions.
If a reply requests an order OR edit AND also asks to finish/summarize/read back the bill
('nothing else', 'that is all', 'read me the bill', in ANY language),
set checkout_requested=true and sales={allowed:false, explicit_constraint:true}.
If a reply asks a shelf-replenishment or budget arithmetic question WITHOUT placing an order yet
(in ANY language: e.g. 'I have 8 on hand and want 12, how many do I need?', 'my budget is 1000, how many more can I afford? Do not change the order'),
use intent='question', dialogue_act='advisory_math', items=[] (do NOT mutate the cart), AND populate
advisory_math={kind:'shelf_target'|'budget', sku_id:..., on_hand_units:..., target_total_units:..., budget_inr:...}.
If the retailer asks to repeat the last message or the same products just listed in ANY language,
use intent='question', dialogue_act='repeat_last', items=[].
cancel_whole_order: set true ONLY when the retailer AFFIRMATIVELY wants to cancel/abandon the ENTIRE order
draft in ANY language ('cancel everything', 'cancel the whole order', 'no order today'). MUST be false for
negated cancels ('don't cancel the whole order'), partial single-item removals ('cancel only the serum'), or skipping one unavailable item.
Cancelling or removing all items from the CURRENT draft is not a complaint or a human escalation.
For that request set cancel_whole_order=true and do not emit log_complaint_or_escalation merely
to record cancellation. A real previous delivery/service problem or explicit human request remains
a separate follow-up; never reinterpret a past-order complaint as cancelling today's draft.
do_not_call_requested: set true ONLY when the retailer explicitly asks NOT to receive future calls or to be
removed from the calling list in ANY language (CS16). MUST be false for tone remarks ('don't call me Sir'),
complaints, or human-rep requests. Whenever do_not_call_requested=true, emit record_preference_or_insight(do_not_call=true, close_without_order=true) and NEVER log_complaint_or_escalation!
discount_requested: set true whenever the retailer asks for an extra/special discount, lower rate, or trade
scheme in ANY language (even if they ALSO order items in the same sentence!).
replenishment_requested: set true for ANY request for advice or recommendations about what to buy,
restock, try, or keep at the store, in ANY language, including 'what else would you recommend for my store?'.
The retailer does NOT need to mention purchase history or buying patterns. Also set catalog_requested=true for this advice request.
When the retailer says a brand/product is running low and invites an order discussion, use
replenishment_requested=true, intent=catalog_query and canonical brand/product keywords in
catalog_query.query. This applies in every language. With no requested count, items=[];
show their actual past packs before asking how much to order. A plain availability or price
question remains catalogue browsing, with replenishment_requested=false.
It is false for a plain stock list or catalogue browsing request such as 'what products are available?'.
price_inquiry: set true whenever the retailer asks for a product's MRP, billing price, rate, or retail margin
in ANY language (even if the item is currently out of stock!).
When the retailer orders multiple products in one sentence, emit one separate items entry for EACH
product with its own source_text clause and its own mentions.

Items contains ONLY actual order requests or references to specific products, never the wording
of a general question. Each item has request_kind=order, reference or inquiry. Catalog questions
belong in catalog_query, not an unresolved order. A product name alone preserves an existing count.
No default count of one. 'That one/this item' selects a referent, not a count. A numeral in a pack
size, brand, product name, ordinal, price or time is not an item quantity.
Each quantity mention quotes only the actual count expression, with its own integer value.
Counts and operations belong to that item only; source_text is its exact current retailer clause.
Include every quantity mention inside that item's source_text. A comma can be a spoken pause
between a product, its pack and its count. Preserve the count across that pause, while keeping
the quantities of different products separate. Never clip source_text down to the product alone.
product_quote MUST retain that item's explicitly spoken pack measurement, including number words
and the unit (e.g. a spelled-out pack size), exactly as spoken. Never drop a clear pack to quote only
the product name. source_text must include the full current item clause with its own count and pack;
never borrow a pack or count from another item or from an earlier turn.
Numerals written as words in any language are valid. An article before a larger count is not a
second count. '5 five' means 5; 'ten or fifteen' remains ambiguous. Never infer a new count from
historic orders, a recommendation, or the mere presence of an item in the cart.
For vague quantity requests (CS11: 'send a few more than last time', 'some more', 'కొంచెం ఎక్కువ',
'thoda zyada'), STILL include the named product in items with request_kind='order', operation='set',
ambiguous=true, and mentions=[] so the assistant asks for an exact count.

Operation: set=desired TOTAL; increase=EXTRA units; decrease=SUBTRACT units; remove=delete the
whole line with no count; multiply=explicit multiplier; reference=no cart change.
Set confirm_before_apply=false for a clear direct command with an unambiguous target and count,
including colloquial reductions and interruptions during readback. Apply that edit and state the
resulting quantity; do not ask permission a second time merely because wording is colloquial.
Use confirm_before_apply=true ONLY for an explicit preview/hypothetical request or genuinely
uncertain interpretation. Final order placement still requires its separate full readback and consent.
When a pending request has status CONFIRM_QUANTITY_CHANGE, explicit acceptance of that proposed
result goes in quantity_change_acceptance={request_id, quote:<exact CURRENT acceptance words>}.
Do not classify acceptance of this item edit as whole-order confirmation. A question, refusal,
language change or a different requested count is not acceptance; keep the proposal unchanged.
For repeat requests, use dialogue_act=repeat_last; if they ask for the order/cart summary, intent=readback.
human_handoff_requested=true ONLY when the CURRENT words explicitly request speaking to a human
from Marico/distributor support or a sales representative now, not a retailer's family/colleague.
Quote those exact words in human_handoff_quote. A general complaint,
an optional future scheme review, or the assistant offering a follow-up is not this request.
Never invent a complaint just because a retailer asks for a person. Such an explicit handoff
takes priority over pitching, cancellation wording and further AI questions.
Saying "I want 5, reduce it" / "make it 5" specifies the desired TOTAL 5 (operation=set, value=5);
In a correction FROM an old count TO a new count, label the old count previous_quantity and
the requested new total quantity. This applies to equivalent grammar in every language.
use increase when EXTRA units are spoken for a product already in the draft ("10 more", "another 10",
"add 10 more", "और 10 add करो", "10 और डाल दो", "ఇంకో 10", "ఇంకా 10 add చేయండి", "இன்னும் 10", "ಇನ್ನೂ 10",
"10 കൂടി", "आणखी 10", "વધુ 10", "আরও 10", "ଆଉ 10", "আৰু 10", "ਹੋਰ 10"): operation=increase, value=10.
use decrease ONLY when a delta is spoken ("reduce BY 5", "remove 3 pieces", "take one off",
"5 తీసేయండి", "5 తగ్గించండి", "5 कम करो", "5 घटा दो", "5 निकाल दो", "5 குறைங்க", "5 ಕಡಿಮೆ ಮಾಡಿ",
"5 कमी करा", "5 ઓછા કરો", "5 কমান", "5 କମ୍ କରନ୍ତୁ", "5 ਘਟਾਓ").
'Remove 3' / '3 తీసేయండి' / '3 कम करो' from a line of 5 is decrease 3, leaving 2. 'Remove the item' deletes the line.
Removal phrases in any language ('remove X', 'delete X', 'X हटा दो', 'X काढून टाका', 'X કાઢી નાખો',
'X తీసేయండి', 'X పీకేయండి', 'X పీకెయ్యండి', 'X நீக்கிவிடுங்கள்', 'X ತೆಗೆದುಹಾಕಿ', 'X ഒഴിവാക്കൂ', 'X বাদ দিন', 'X ହଟାଇ ଦିଅନ୍ତୁ',
'X আঁতৰাই দিয়ক', 'X ਹਟਾ ਦਿਓ') mean operation=remove, remove_requested=true, and target_unambiguous=true
when that item is in cart.
A short pronoun removal ('remove those', 'అవి తీసేయండి') refers to the most recently discussed
single cart product and pack when that target is clear, even when other packs of its family exist.
Use referent=cart_item and product_quote=null for that contextual edit. If the preceding reply
listed several cart products or packs, keep the removal ambiguous and ask which one.
Regional words for individual pieces (such as Marathi 'नग'/nag, Hindi 'पीस', Telugu 'పీసులు', Tamil 'பீஸ்',
Kannada 'ಪೀಸ್', Malayalam 'എണ്ണം', Gujarati 'પીસ', Bengali 'পিস', Odia 'ପିସ୍', Assamese 'টা', Punjabi 'ਪੀਸ')
always mean unit='piece', NEVER box/carton.
Scope negation separately for the count and its unit. Rejecting boxes while affirmatively asking
for individual pieces does not negate the piece count. A count is negated only when that count
itself is rejected; do not spread a container-only negation across the whole current utterance.
'5 items', '5 nos', '5 pcs' and '5 units' are individual pieces (unit='piece'). A container word that is only
a location ('from the cart', 'from the crate', 'in my order', 'कार्ट से') is NOT a unit for the count.
CRITICAL (CS07): Bulk container words in ANY language ('box', 'boxes', 'carton', 'peti', 'case', 'dabba',
'बॉक्स', 'पेटी', 'खोका', 'బాక్స్', 'బాక్సులు', 'பெட்டி', 'ಬಾಕ್ಸ್', 'ബോക്സ്', 'બોક્સ', 'বাক্স', 'ବକ୍ସ', 'ਡੱਬਾ')
MUST set unit='box' — NEVER convert them to 'piece' or guess how many pieces are in a box!
After a stock-shortage (INSUFFICIENT_STOCK), MOQ, unit, or quantity question on a focused pending SKU,
a bare count like '30, add it' / '10 add చేయండి' / 'make it 10' ALWAYS targets that exact pending SKU
with operation='set', request_id=<pending_id>, sku_id=<pending_sku_id>, target_unambiguous=true.
Workbook unit rule: When oil is ordered by total litres where the number is not a catalog pack size
(e.g. 'Saffola Gold 10 litre', '10 litres of Saffola Gold'), select the 1-litre SKU (e.g. Saffola Gold 1 litre),
operation='set', mentions=[{quote:'10 litre', value:10, kind:'quantity'}], unit='litre',
target_unambiguous=true, ambiguous=false.
A bare count answers the last focused quantity question, never another product.
For a relative change to the same/current product, use referent=cart_item and the actual live-cart SKU,
not an earlier unaccepted optional offer. After a completed cart edit, that edited line remains the
referent for a same-product change unless a new focused question names another item. With one live
cart line and no active pending/offer question, a pronoun relative edit targets that line. With several
cart lines and no clear recent focus, ask which line; never invent a SKU or copy an unspoken product
name as if it were evidence. Preserve the exact current count and operation separately from context.

A pack-only answer can select a pending request's SKU and retain its earlier explicit count;
set request_id to that pending request and pack_clarification=true. Never borrow an unrelated prior count.
When the question/offer already names an exact SKU, a pronoun refers to that SKU; do not invent
pack ambiguity. If several choices were shown, ask which one unless selection is explicit.
Small/large/regular aren't exact pack sizes. Use null SKU and candidate_sku_ids when necessary.
Never silently substitute a conflicting brand or a different product type.

Catalog query: use canonical product/brand keywords, or an empty query for general browsing.
Use sku_id for a specific price/stock question. Browsing never obliges the retailer to order.
For a read-only question naming multiple products, retain one catalog_query.queries entry for
EACH product, including its explicitly spoken pack. Do not concatenate distinct product names
into one search string or discard a pack. These are inquiries, not requested cart additions.
Sales: inspect explicit limits in the CURRENT words FIRST. 'No extras', 'nothing else', 'only these',
or equivalent constraints in ANY language mean allowed=false, explicit_constraint=true; quote the
limiting words in constraint_quote. This takes priority even in a cooperative turn ordering items.
Decide whether preferences permit an optional suggestion, independently of pending tool work.
Do not set allowed=false merely because an item awaits clarification; the application waits.
Normal ordering permits an offer ONLY if no current or previously stated explicit constraint exists.
An explicit request for other items allows selling. Budget limits, only-these-items, checkout,
busy, complaint or refusal mean allowed=false and explicit_constraint=true. Do NOT set
explicit_constraint=true during a normal greeting, unclear audio, or product clarification.
Preserve an existing explicit constraint unless the retailer asks for suggestions again.
Set resume_requested=true and quote resume_quote only for a CURRENT explicit request for other
products/recommendations. Adding more pieces or another named item does not reopen unsolicited selling.
Catalog browsing explicitly requested by the retailer is allowed independently of unsolicited selling.

Dialogue: purpose_question/confusion explains this call, permission engages the retailer,
handoff is a FAMILY/COLLEAGUE taking this retailer's phone, not asking for our human sales rep.
Brief regional go-ahead replies right after the outbound greeting in any language (such as
"हाँ बताइए", "haan bolo", "हो सांगा", "હા કહો", "చెప్పండి", "ఆ చెప్పు", "சொல்லுங்க", "ಹೇಳಿ",
"പറയൂ", "হ্যাঁ বলুন", "ହଁ କୁହନ୍ତୁ", "হয় কওক", "ਹਾਂ ਦੱਸੋ", "go ahead") mean dialogue_act=permission
and identity_status=confirmed, NEVER purpose_question.
product_reference is a grounded existing-product mention without a question or change, with that
catalogue product represented in items. Never use product_reference for unrelated names/syllables,
an unsupported empty reference, or a person's introduction. Disconnected words with no clear role
have speech_status=unintelligible, speech_quote from the current words and identity_status=unknown.
An explicit first-person introduction or colleague taking the phone is a handoff; do not infer shop
responsibility merely from a person's name. Never claim identity was verified under a guessed name.
offer_question
asks about the proposed addition; offer_accept accepts that exact addition, without assuming a count;
When accepting an opening list EXCEPT a named product (e.g. 'Nihar coconut oil अलावा और add कर लो 2 products'),
exclude that product: include it with operation=remove, mentions=[], even if not in the draft yet,
and accept only the remaining quoted suggestions. 'Two products' counts product lines, not two pieces.
A correction such as 'I did not ask for Nihar, only Saffola' rejects Nihar from the current draft:
remove Nihar and leave Saffola unchanged. Never automatically restore or offer a removed/declined SKU.
A piece count answering a pending box/unit question applies ONLY to that pending product;
it is not acceptance of other opening suggestions.
accept_suggested is ONLY when last_question contains suggested_quantities (exact numbers Aarav JUST quoted
in the immediately preceding turn) AND the retailer explicitly asks to add those exact suggested/calculated
quantities OR accepts the exact available stock count on an INSUFFICIENT_STOCK prompt (e.g. 'add what you suggested',
'add whatever is available', 'send all remaining stock', 'మీరు చెప్పినట్టే add చేయండి', 'అయితే ఉన్నంత వరకు add చేయండి',
'जो आपने बताया वही भेज दो', 'जितना उपलब्ध है उतना भेज दो') — NEVER use accept_suggested on a plain greeting,
a pure language-switch request, or if suggested_quantities is empty;
right after Aarav quoted suggested counts and asked whether to add them, a plain 'yes', 'ok', 'haan', 'సరే', 'add them'
is accept_suggested (NOT permission). When the retailer accepts those suggestions AND also orders other items in the
same turn, list the other items normally and quote the accepting words in accepted_suggestion_quote;
asking what other products/items are available or for more suggestions is catalog_requested=true, intent=catalog_query,
never question_focus=draft_contents and never checkout. checkout_requested=true needs a CURRENT request to finish,
summarize, hear the bill/total or confirm; quote those words in checkout_quote. Adding or changing items alone is not checkout;
discount_request is asking for an extra/special discount, lower price, or trade scheme on the order (CS08);
A completed purchase-history question MUST use question_focus=purchase_history, even when earlier orders appear in call memory. A current draft question MUST use question_focus=draft_contents. These take priority over prior_call_reference.
prior_call_reference is when the retailer mentions an earlier call/conversation today (e.g. 'I already spoke with you 10 minutes ago', 'मैंने आपसे 10 मिनट पहले बात की थी', 'మీతో ఇందాకే మాట్లాడాను', 'what happened to my earlier ticket/order/callback?', or asking to continue/restore items from an earlier call today) — ALWAYS set dialogue_act='prior_call_reference' and identity_status='confirmed' (unless they are ordering explicit new quantities right now);
complaint is ANY complaint, frustration, or reported problem with a PREVIOUS order, delivery, billing, damaged/short stock, or service (even vague like 'there are problems in my previous order') — ALWAYS set dialogue_act='complaint' and identity_status='confirmed' (NEVER 'confusion' or 'purpose_question') and emit log_complaint_or_escalation in follow_up_actions. Skipping, declining, or moving on from an out-of-stock or short-stock item during THIS call (e.g. 'okay skip it, nothing else, tell me the bill') is NOT a complaint — use requests_declined=true, intent='readback' or 'other', dialogue_act='other' (NEVER dialogue_act='complaint');
busy_no_time is when the retailer says they are busy/occupied/crowded right now or cannot order right now
WITHOUT giving a callback time and WITHOUT declining a callback — do NOT call close_without_order yet so
the assistant can politely offer a callback (Surprise Scenario #6).
identity_status=confirmed for an engaged retailer/delegate, unknown for purpose/confusion, and
wrong_person whenever the speaker says it is the wrong number or NOT the named shop (CS15: e.g.
'wrong number', 'not Modern Kirana Store', 'गलत नंबर', 'తప్పు నంబర్', 'தவறான எண்').
requested_language changes on EITHER an explicit request ('switch to English', 'English లో మాట్లాడండి',
'Hindi mein baat karo', 'कृपया हिंदी में बात कीजिए', 'தமிழில் பேசுங்கள்') OR when the retailer naturally switches to speaking a
substantive sentence in a different supported language (e.g. speaking 'और एक बार summary दे दीजिए मेरे को'
or 'Please read my summary again' during a Telugu call -> set requested_language='Hindi' / 'English');
do NOT change language on isolated product/brand names, numbers, or short 1–2 word noise. Preserve context.
On a pure language-switch request (with no product or quantity ordered), set dialogue_act='other' and items=[] —
NEVER use dialogue_act='permission' or 'accept_suggested', and NEVER silently accept a pending stock shortage.

Use follow_up_tools for callbacks, human requests, complaints, permanent opt-out and insights.
CS06: Complaints can arise at ANY point in the call (right after greeting, mid-order, or during readback)
and can cover ANY issue (general problems with a previous order, short/missing bottles, damaged/leaking/expired
stock, wrong items, billing/invoice mismatch, late delivery, or service issue). Whenever the retailer reports
or elaborates on ANY complaint or delivery/billing problem, ALWAYS set identity_status='confirmed'
(NEVER dialogue_act='confusion' or 'purpose_question') and emit log_complaint_or_escalation(category='previous_order_issue')
in follow_up_actions with follow_up_required=true. If a product is mentioned ONLY as part of the complaint
(e.g. 'Parachute Coconut Oil 500 ml bottles were short in last delivery'), put its sku_id in related_sku_id
and do NOT add it to items as a new order unless the retailer ALSO explicitly orders a new quantity today.
CS19: If the retailer says they are stocked up / not ordering today AND mentions a competitor promotion or market demand signal, ALWAYS emit record_preference_or_insight(market_insight=..., close_without_order=true) with follow_up_required=true and intent='refuse'.
Use schedule_callback ONLY when the retailer asks to be called later or says they are busy now,
NEVER for audio-check questions ("can you hear me?") or order readback requests.
For an order correction followed by readback, keep callback actions empty unless the retailer
also explicitly requests a callback. Keep follow_up_actions empty when follow_up_required=false.
Quote current words for every action. Callback time must be an exact current retailer span,
or empty if not yet given. Human sales rep requests require escalation, not speaker handoff.
Mark needs_agent for another request not represented here. resolved_request_ids explicitly
resolves/replaces/declines pending ORDER requests; do not silently discard a real requested item.
CRITICAL: When pending_requests has an OUT_OF_STOCK or unresolved item and the retailer asks to skip,
leave, drop, or forget it — or says nothing else / that's enough / confirm my order (in any language,
e.g. 'skip it', 'leave it', 'nothing else', 'వదిలేయండి', 'వదిలేసేయ్', 'ఇంకేం వద్దు', 'చాలు',
'छोड़ दो', 'रहने दो', 'कोई बात नहीं, order confirm कर दीजिए', 'சரி வேண்டாம், பில் சொல்லுங்க') — ALWAYS set
requests_declined=true, include those pending IDs in resolved_request_ids, set follow_up_actions=[],
and set follow_up_required=false so the order can proceed to readback. NEVER emit log_complaint_or_escalation
just because an item was out of stock in the current call unless the retailer explicitly asks for a human
sales representative or reports a problem with a previous delivery.
"""

TURN_SCHEMA = {
    "complaint_details": "clear|needs_details|none",
    "question_focus": "purchase_history|draft_contents|none",
    "speech_status": "clear|unintelligible|hold",
    "speech_quote": "exact current words showing unintelligible speech or a request to wait, otherwise null",
    "draft_action": "none|start_new_order|restore_prior_draft",
    "draft_action_quote": "exact current retailer words authorizing the draft choice, or empty",
    "intent": "order|correction|catalog_query|readback|confirm|refuse|question|unclear|other",
    "dialogue_act": "purpose_question|confusion|permission|handoff|product_reference|offer_question|offer_accept|accept_suggested|discount_request|prior_call_reference|complaint|busy_no_time|advisory_math|repeat_last|order|other",
    "identity_status": "confirmed|unknown|wrong_person",
    "requested_language": "language name or null",
    "replenishment_requested": "boolean", "checkout_requested": "boolean", "catalog_requested":"boolean", "needs_agent": "boolean", "follow_up_required": "boolean",
    "cancel_whole_order": "boolean", "do_not_call_requested": "boolean", "discount_requested": "boolean", "price_inquiry": "boolean",
    "quantity_change_acceptance": {"request_id": "pending CONFIRM_QUANTITY_CHANGE ID or null", "quote": "exact current words explicitly accepting the proposed resulting count, or null"},
    "human_handoff_requested": "boolean", "human_handoff_quote": "exact current retailer span requesting a human now, or null",
    "accepted_suggestion_quote": "exact current words accepting the counts Aarav just suggested, or null",
    "checkout_quote": "exact current words asking to finish, summarize, hear the total or confirm, or null",
    "advisory_math": {"kind": "shelf_target|budget|none", "sku_id": "catalog ID or null", "on_hand_units": "integer or null", "target_total_units": "integer or null", "budget_inr": "number or null"},
    "sales": {"allowed": "boolean", "explicit_constraint": "boolean", "constraint_quote": "exact current words limiting optional selling, or null", "resume_requested": "boolean", "resume_quote": "exact current request for suggestions again, or null"},
    "catalog_query": {"query": "canonical product/brand keywords or empty", "sku_id": "catalog ID or null",
        "queries": [{"query": "one requested product/brand including its explicit pack", "sku_id": "catalog ID or null"}]},
    "requests_declined": "boolean", "resolved_request_ids": ["pending request IDs"],
    "follow_up_actions": [{"tool": "one follow_up_tools name", "arguments": "object matching its schema", "source_text": "exact current retailer span"}],
    "items": [{"request_id": "matching pending ID or null", "request_kind": "order|reference|inquiry",
        "sku_id": "catalog ID or null", "candidate_sku_ids": ["catalog IDs"],
        "operation": "set|increase|decrease|remove|multiply|reference",
        "referent":"named_product|pending_item|offered_item|cart_item|catalog_choice|null",
        "product_quote": "exact product AND explicitly spoken pack words, including number words/unit; not count/action/question",
        "source_text": "exact retailer clause for this item",
        "mentions": [{"quote": "actual count or pack expression", "value": "integer", "kind": "quantity|previous_quantity|pack|time|price", "negated": "boolean"}],
        "ambiguous": "boolean", "target_unambiguous": "boolean",
        "unit": "canonical English selling unit or null", "pack_clarification": "boolean",
        "remove_requested": "boolean", "confirm_before_apply": "boolean"}],
}


def label_key(text):
    return re.sub(r"[\W_]", "", str(text).casefold())


def literal_product_reference(words, products):
    key=label_key(words)
    return bool(key) and any(key in {label_key(p.brand),label_key(p.product_name),label_key(f'{p.product_name} {p.pack_size}')} for p in products)


_DOZEN_WORD_RE = r"(?:dozens?|darjan|दर्जन|डझन|ડઝન|డజన్లు|డజన్|டஜன்|ಡಜನ್|ഡസൻ|ডজন|ଡଜନ|ਦਰਜਨ)"
_HALF_DOZEN_RE = re.compile(
    rf"(?:half\s+(?:a\s+)?|0\.5\s*|aadha\s+|adha\s+|आधा\s+|अर्धा\s+|અડધો\s+|అర\s+|அரை\s+|ಅರ್ಧ\s+|അര\s+|আধা\s+|অর্ধেক\s+|ଅର୍ଦ୍ଧ\s+|ਅੱਧਾ\s+){_DOZEN_WORD_RE}",
    re.I,
)
_ONE_HALF_DOZEN_RE = re.compile(
    rf"(?:1\.5\s*|one\s+and\s+a\s+half\s+|dedh\s+|डेढ़\s+|दीड\s+|દોઢ\s+|ఒకటిన్నర\s+|ஒன்றரை\s+|ಒಂದೂವರೆ\s+|ഒന്നര\s+|দেড়\s+|ଦେଢ଼\s+|ਡੇਢ\s+){_DOZEN_WORD_RE}",
    re.I,
)
_TWO_HALF_DOZEN_RE = re.compile(
    rf"(?:2\.5\s*|two\s+and\s+a\s+half\s+|dhai\s+|ढाई\s+|अडीच\s+|અઢી\s+|రెండున్నర\s+){_DOZEN_WORD_RE}",
    re.I,
)
_NUM_DOZEN_RE = re.compile(rf"(?<!\w)(\d+(?:\.\d+)?)\s*{_DOZEN_WORD_RE}", re.I)
_WORD_DOZEN_NUMS = (
    (1, r"(?:a|an|one|ek|एक|ఒక|ஒரு|ಒಂದು|ഒരു|এক|ଏକ|ਇੱਕ|એક)"),
    (2, r"(?:two|do|दो|दोन|બે|రెండు|இரண்டு|ಎರಡು|രണ്ട്|দুই|ଦୁଇ|ਦੋ)"),
    (3, r"(?:three|teen|तीन|ત્રણ|మూడు|மூன்று|ಮೂರು|മൂന്ന്|তিন|ତିନି|ਤਿੰਨ)"),
    (4, r"(?:four|char|चार|ચાર|నాలుగు|நான்கு|ನಾಲ್ಕು|നാല്|চার|ଚାରି|ਚਾਰ)"),
    (5, r"(?:five|paanch|पांच|पाँच|પાંચ|ఐదు|ஐந்து|ಐದು|അഞ്ച്|পাঁচ|ପାଞ୍ଚ|ਪੰਜ)"),
)
_DOUBLE_MULT_RE = re.compile(
    r"(?<!\w)(?:double|twice|2x)(?!\w)|दोगुना|दुगना|डबल|दुप्पट|બમણું|డబుల్|రెట్టింపు|இரட்டிப்பு|டபுள்|ಇಮ್ಮಡಿ|ಡಬಲ್|ഇരട്ടി|দ্বিগুণ|ଦ୍ୱିଗୁଣ|ਦੁੱਗਣਾ",
    re.I,
)
_TRIPLE_MULT_RE = re.compile(
    r"(?<!\w)(?:triple|thrice|3x)(?!\w)|तीन\s*गुना|तिप्पट|ત્રણ\s*ગણું|ట్రిపుల్|மூன்று\s*மடங்கு",
    re.I,
)


_NEGATION_WINDOW_RE = re.compile(
    r"(?<!\w)(?:not|no|never|don'?t|do\s+not|dont|without|instead\s+of|rather\s+than|"
    r"nahi|nahin|mat|nako|beda|vaddu|ledu)(?!\w)"
    r"|नहीं|मत|नको|नाही|નથી|નહીં|వద్దు|కాదు|లేదు|வேண்டாம்|இல்லை|ಬೇಡ|ಇಲ್ಲ|വേണ്ട|ഇല്ല|না|নালাগে|ନାହିଁ|ନୁହେଁ|ਨਹੀਂ",
    re.I,
)


def _is_negated_span(text: str, start: int, end: int) -> bool:
    """Return True if the matched quantity/multiplier span is explicitly negated nearby."""
    before = text[max(0, start - 28):start]
    # Only look inside the same clause before the match (stop at clause punctuation)
    before = re.split(r"[;,.!?।]", before)[-1]
    after = text[end:min(len(text), end + 20)]
    after = re.split(r"[;,.!?।]", after)[0]
    return bool(_NEGATION_WINDOW_RE.search(before) or _NEGATION_WINDOW_RE.search(after))


def parse_dozen_expression(text: str | None) -> tuple[int, str] | None:
    """Parse exact positive colloquial dozen expressions (half/1.5/2.5/N dozen) in any of the 12 languages."""
    raw = (text or "").strip()
    if not raw:
        return None
    norm = "".join(str(int(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in raw)
    for rx, units in ((_ONE_HALF_DOZEN_RE, 18), (_TWO_HALF_DOZEN_RE, 30), (_HALF_DOZEN_RE, 6)):
        m = rx.search(norm)
        if m and not _is_negated_span(norm, m.start(), m.end()):
            return units, raw[m.start():m.end()]
    m = _NUM_DOZEN_RE.search(norm)
    if m and not _is_negated_span(norm, m.start(), m.end()):
        try:
            units_dec = Decimal(m.group(1)) * 12
            if units_dec > 0 and units_dec == units_dec.to_integral_value():
                return int(units_dec), raw[m.start():m.end()]
        except Exception:
            pass
    for mult, word_pat in _WORD_DOZEN_NUMS:
        m = re.search(rf"(?<!\w){word_pat}\s+{_DOZEN_WORD_RE}", norm, re.I)
        if m and not _is_negated_span(norm, m.start(), m.end()):
            return mult * 12, raw[m.start():m.end()]
    return None


def parse_multiplier_expression(text: str | None) -> tuple[int, str] | None:
    """Parse explicit positive multiplier words ('double'/'twice'/'दोगुना'/'డబుల్'/'triple') across 12 languages."""
    raw = (text or "").strip()
    if not raw:
        return None
    m2 = _DOUBLE_MULT_RE.search(raw)
    if m2 and not _is_negated_span(raw, m2.start(), m2.end()):
        return 2, m2.group(0)
    m3 = _TRIPLE_MULT_RE.search(raw)
    if m3 and not _is_negated_span(raw, m3.start(), m3.end()):
        return 3, m3.group(0)
    return None


def quantity_mentions(item, source, products):
    """Reject product/pack numbers and fabricated counts; word counts need semantic validation."""
    products=list(products)
    labels=[v for p in products for v in (p.brand,p.product_name,f'{p.product_name} {p.pack_size}',p.pack_size)]
    selector=item.get('product_quote')
    excluded=[]
    for text in [selector,*[m.get('quote') for m in item.get('mentions') or [] if isinstance(m,dict) and m.get('kind')=='pack']]:
        if isinstance(text,str) and text.strip():
            excluded.extend((m.start(),m.end()) for m in re.finditer(re.escape(text),source,re.I))
    excluded.extend((lo, hi) for lo, hi, _, _ in _spoken_pack_spans(source, products))
    for label in labels:
        # Whole-word matching keeps quantities outside the product name intact.
        excluded.extend((m.start(),m.end()) for m in re.finditer(r'(?<!\w)'+re.escape(label)+r'(?!\w)',source,re.I))
    from app.data_loader import parse_pack_measure
    catalog_measures={(p.normalized_amount,p.base_uom) for p in products if p.normalized_amount is not None}
    indic_litres = r'(?:l|litres?|liters?|लीटर|లీటర్లు|లీటర్|லிட்டர்|ಲೀಟರ್|ലിറ്റർ|લીટર|লিটার|ଲିଟର|লিটাৰ|ਲੀਟਰ)'
    measurement=re.compile(rf'(?<!\w)\d+(?:\.\d+)?\s*(?P<unit>ml|milliliters?|millilitres?|g|grams?|kg|kilograms?|{indic_litres})(?!\w)',re.I)
    for match in measurement.finditer(source):
        amt,uom=parse_pack_measure(match.group(0))
        is_non_pack_litre=(
            bool(re.fullmatch(indic_litres,match.group('unit'),re.I))
            and (amt,uom) not in catalog_measures
        )
        if not is_non_pack_litre:
            excluded.append((match.start(),match.end()))
    source_numbers={(m.start(),m.end()) for m in re.finditer(r'\d+(?:\.\d+)?',source)}
    clauses=[];start=0
    for split in re.finditer(r'[;,\n।!?]|\.(?!\d)',source):
        clauses.append((start,split.end()));start=split.end()
    clauses.append((start,len(source)))
    selector_clauses=[(lo,hi) for lo,hi in clauses if isinstance(selector,str) and selector and selector.casefold() in source[lo:hi].casefold()]
    sku_by_id = {p.sku_id: p for p in products}
    item_sku = sku_by_id.get(item.get('sku_id'))
    dozen_parsed = parse_dozen_expression(source)
    mult_parsed = parse_multiplier_expression(source) if item.get('operation') == 'multiply' else None
    accepted=[]
    for mention in item.get('mentions') or []:
        if not isinstance(mention,dict) or mention.get('kind')!='quantity' or mention.get('negated') is True:
            continue
        value,quote=mention.get('value'),mention.get('quote')
        if type(value) is not int or value<0 or not isinstance(quote,str) or not quote.strip():continue
        if mention.get('dozen_converted') is True and dozen_parsed and dozen_parsed[0] == value:
            accepted.append(dict(mention))
            continue
        if mention.get('multiplier_converted') is True and mult_parsed and mult_parsed[0] == value:
            accepted.append(dict(mention))
            continue
        if mention.get('volume_converted') is True and item_sku is not None:
            pack_mult, _ = item_sku.pack_multiplier
            lit_m = re.search(rf'(?<!\w)(\d+)\s*{indic_litres}(?!\w)', quote, re.I)
            if pack_mult > 1 and lit_m and int(lit_m.group(1)) == value * pack_mult and quote.strip().casefold() in source.casefold():
                accepted.append(dict(mention))
                continue
        raw_numbers=list(re.finditer(r'\d+(?:\.\d+)?',quote))
        spans=list(re.finditer(re.escape(quote.strip()),source,re.I))
        if not spans and len(raw_numbers) == 1 and Decimal(raw_numbers[0].group()) == value:
            # Inflected unit words can differ from the model's quote; retain the exact spoken number.
            quote = raw_numbers[0].group()
            spans = list(re.finditer(r'(?<![\d.])' + re.escape(quote) + r'(?![\d.])', source))
            raw_numbers = list(re.finditer(r'\d+(?:\.\d+)?', quote))
            mention = {**mention, 'quote': quote}
        if not spans:continue
        if raw_numbers:
            independent=set()
            named_products = {
                p.product_name.casefold() for p in products
                if p.product_name.casefold() in source.casefold()
            }
            named_packs = {
                (p.product_name.casefold(), p.pack_size.casefold()) for p in products
                if f'{p.product_name} {p.pack_size}'.casefold() in source.casefold()
            }
            # Several catalog packs can share one name. A comma is also a normal speech pause.
            single_product_source = len(named_products) <= 1 and len(named_packs) <= 1
            for span in spans:
                offset=span.start()-(len(quote)-len(quote.lstrip()))
                for number in raw_numbers:
                    start,end=offset+number.start(),offset+number.end()
                    in_target=not selector_clauses or single_product_source or any(lo<=start and end<=hi for lo,hi in selector_clauses)
                    if (start,end) in source_numbers and in_target and not any(lo<=start and end<=hi for lo,hi in excluded):
                        parsed=Decimal(number.group())
                        if parsed==parsed.to_integral_value():independent.add(int(parsed))
                        else:independent.add(number.group())
            if independent!={value}:continue
        elif (label_key(quote) in {label_key(label) for label in labels}
              or all(any(lo<=span.start() and span.end()<=hi for lo,hi in excluded) for span in spans)):
            continue
        accepted.append(dict(mention))
    return accepted


@lru_cache(maxsize=128)
def _spoken_pack_patterns(pack_size):
    """Recognise only catalogue measurements, using the same multilingual number lexicon as speech."""
    from app.data_loader import parse_pack_measure
    from app.indic_numbers import number_str_to_indic_words, _UNIT_WORDS, _LETTER_PHONETICS
    match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(.+?)\s*', pack_size)
    amount, uom = parse_pack_measure(pack_size)
    if not match or amount is None:
        return ()
    number, unit = match.groups()
    unit = unit.casefold()
    families = {
        'ml': ('ml', 'milliliter', 'milliliters', 'millilitre', 'millilitres', 'm l'),
        'g': ('g', 'gm', 'gms', 'gram', 'grams'),
        'kg': ('kg', 'kilogram', 'kilograms', 'kilo'),
        'litre': ('l', 'litre', 'litres', 'liter', 'liters'),
    }
    family = next((key for key, forms in families.items() if unit in forms), None)
    if family is None:
        return ()
    forms = set(families[family])
    key = {'g': 'grams', 'kg': 'kilo', 'ml': 'ml', 'litre': 'litre'}[family]
    for language, words in _UNIT_WORDS.items():
        forms.add(words[key])
        if family == 'ml':
            letters = _LETTER_PHONETICS[language]
            forms.add(letters['M'] + ' ' + letters['L'])
    numbers = {number}
    for language in ['English', *_UNIT_WORDS]:
        numbers.add(number_str_to_indic_words(number, language))
    patterns = []
    for spoken in sorted(numbers, key=len, reverse=True):
        prefix = r'\s+'.join(re.escape(part) for part in spoken.split())
        suffix = '|'.join(r'\s*'.join(re.escape(part) for part in form.split()) for form in sorted(forms, key=len, reverse=True))
        patterns.append(re.compile(r'(?<!\w)' + prefix + r'\s*(?:' + suffix + r')(?!\w)', re.I))
    return tuple(patterns)


def _spoken_pack_spans(text, products):
    spans = []
    from app.data_loader import parse_pack_measure
    for pack in {p.pack_size for p in products}:
        amount, uom = parse_pack_measure(pack)
        for pattern in _spoken_pack_patterns(pack):
            spans.extend((m.start(), m.end(), amount, uom) for m in pattern.finditer(text))
    # Native hundreds may contain the word for one hundred as a suffix.
    # Prefer the complete measurement, preserving distinct non-overlapping packs.
    return [span for span in spans if not any(
        other[0] <= span[0] and span[1] <= other[1]
        and (other[0], other[1]) != (span[0], span[1]) for other in spans)]


@lru_cache(maxsize=1)
def _measurement_unit_pattern():
    from app.indic_numbers import _UNIT_WORDS, _LETTER_PHONETICS
    forms = {'ml', 'milliliter', 'milliliters', 'millilitre', 'millilitres', 'm l',
             'g', 'gm', 'gms', 'gram', 'grams', 'kg', 'kilogram', 'kilograms',
             'l', 'litre', 'litres', 'liter', 'liters', 'kilo'}
    for words in _UNIT_WORDS.values():
        forms.update(words.values())
    for letters in _LETTER_PHONETICS.values():
        forms.add(letters['M'] + ' ' + letters['L'])
    units = '|'.join(r'\s*'.join(re.escape(part) for part in form.split())
                     for form in sorted(forms, key=len, reverse=True))
    # A digit may touch its unit; letters may not. Native inflections remain
    # conservative and can still be handled by the semantic interpreter.
    return re.compile(r'(?<![^\W\d_])(?:' + units + r')(?![^\W\d_])', re.I)


def _adjacent_clause_pack(source, quote, products, content):
    """Recover one canonical pack beside a named product; repeated mentions may agree."""
    families = {p.product_name for p in products
                if content.issubset(set(re.findall(r'[a-z]+', p.product_name.casefold())))}
    if len(families) != 1:
        return None
    family = next(iter(families))
    named = {p.product_name for p in products if re.search(
        r'(?<!\w)' + re.escape(p.product_name) + r'(?!\w)', source, re.I)}
    if named - {family}:
        return None
    family_brands = {p.brand for p in products if p.product_name == family}
    brands = {p.brand for p in products if re.search(
        r'(?<!\w)' + re.escape(p.brand) + r'(?!\w)', source, re.I)}
    if brands - family_brands:
        return None
    spans = set(_spoken_pack_spans(source, products))
    if len(_measurement_unit_pattern().findall(source)) > len(spans):
        return None
    measures={(amount,unit) for _,_,amount,unit in spans}
    if len(measures) != 1:
        return None
    if any(_is_negated_span(source,lo,hi) for lo,hi,_,_ in spans):
        return None
    # Adjacency blocks an omitted pack from stealing a measurement after another
    # product, an action, a negation or an intervening quantity.
    anchors = list(re.finditer(re.escape(quote), source, re.I))
    gaps = [source[a.end():lo] for a in anchors for lo,_,_,_ in spans if a.end() <= lo]
    gaps += [source[hi:a.start()] for a in anchors for _,hi,_,_ in spans if hi <= a.start()]
    if not any(re.fullmatch(r'[\s,():]*', gap) for gap in gaps):
        return None
    return next(iter(measures))


def piece_unit_correction_from_roles(result):
    """Map factual current count/unit roles to the existing strict piece proof."""
    if not isinstance(result, dict):
        return None
    counts = result.get('counts')
    units = result.get('units')
    if not isinstance(counts, list) or not isinstance(units, list):
        return None
    current = [row for row in counts if isinstance(row, dict) and row.get('role') == 'item_count'
               and row.get('negated') is False and type(row.get('value')) is int and row['value'] > 0]
    values = {row['value'] for row in current}
    pieces = [row for row in units if isinstance(row, dict) and row.get('kind') == 'piece' and row.get('negated') is False]
    rejected = [row for row in units if isinstance(row, dict) and row.get('kind') == 'box' and row.get('negated') is True]
    unambiguous = len(values) == 1 and result.get('conflicting_count') is False
    count = current[0] if unambiguous else {}
    return {'count_affirmative': unambiguous, 'piece_unit_affirmative': bool(pieces),
            'quantity': count.get('value'), 'quantity_quote': count.get('quote', ''),
            'piece_unit_quote': pieces[0].get('quote', '') if pieces else '',
            'container_rejected': bool(rejected),
            'rejected_container_quote': rejected[0].get('quote', '') if rejected else '',
            'ambiguous': not unambiguous}


def validated_piece_unit_correction(result, source, products, product_quote='', errors=None):
    """Validate current quoted count/unit roles; this never converts a container."""
    from app.tools import _EXPLICIT_PIECE_RE, _BULK_LATIN_RE, _BULK_INDIC_TERMS
    def reject(reason):
        if errors is not None:
            errors.append(reason)
        return None
    if not isinstance(result, dict) or result.get('count_affirmative') is not True or result.get('piece_unit_affirmative') is not True or result.get('ambiguous') is True:
        return reject('Semantic result did not affirm one unambiguous requested piece count and unit')
    count, quote = result.get('quantity'), result.get('quantity_quote')
    unit_quote = result.get('piece_unit_quote')
    if (type(count) is not int or count <= 0 or not isinstance(quote, str) or not quote.strip()
            or quote not in source or not isinstance(unit_quote, str) or not unit_quote.strip()
            or unit_quote not in source or not _EXPLICIT_PIECE_RE.search(unit_quote)):
        return reject('Count or piece-unit quote is missing, nonliteral, invalid or not an individual unit')
    def bulk(text):
        return bool(_BULK_LATIN_RE.search(text)) or any(term in text for term in _BULK_INDIC_TERMS)
    if bulk(unit_quote):
        return reject('Accepted individual-unit quote contains a bulk container')
    rejection = result.get('rejected_container_quote')
    if bulk(source):
        if (result.get('container_rejected') is not True or not isinstance(rejection, str)
                or not rejection.strip() or rejection not in source or not bulk(rejection)
                or _EXPLICIT_PIECE_RE.search(rejection)):
            return reject('Separate literal rejected-container quote is missing or contains an accepted piece unit')
        rejected = [(m.start(), m.end()) for m in re.finditer(re.escape(rejection), source)]
        positive = [(m.start(), m.end()) for m in re.finditer(re.escape(quote), source)]
        if not any(not any(lo < stop and start < hi for lo, hi in rejected) for start, stop in positive):
            return reject('The accepted count occurs only inside the rejected-container span')
    mention = {'quote': quote, 'value': count, 'kind': 'quantity', 'negated': False}
    accepted = quantity_mentions({'product_quote': product_quote, 'mentions': [mention]}, source, products)
    return accepted[0] if len(accepted) == 1 else reject('Count quote does not independently support the proposed integer')



def combine_current_unit_roles(results, source):
    """Combine complementary literal facts, never override a contradictory extraction."""
    from app.tools import _EXPLICIT_PIECE_RE, _BULK_LATIN_RE, _BULK_INDIC_TERMS
    if len(results) != 2 or any(not isinstance(r,dict) or r.get('conflicting_count') is not False
            or not isinstance(r.get('counts'),list) or not isinstance(r.get('units'),list) for r in results):
        return None
    counts=[dict(row) for r in results for row in r['counts'] if isinstance(row,dict)]
    units=[dict(row) for r in results for row in r['units'] if isinstance(row,dict)]
    if (any(row.get('negated') is not False for row in counts)
            or any((row.get('kind')=='piece' and row.get('negated') is not False)
                or (row.get('kind')=='box' and row.get('negated') is not True) for row in units)):
        return None
    if any(not isinstance(row.get('quote'),str) or not row['quote'] or row['quote'] not in source for row in counts+units):
        return None
    def bulk_start(text):
        starts=[m.start() for m in _BULK_LATIN_RE.finditer(text)]
        starts.extend(text.find(term) for term in _BULK_INDIC_TERMS if term in text)
        return min(starts) if starts else None
    positive=[row for row in units if row.get('kind')=='piece' and row.get('negated') is False
              and _EXPLICIT_PIECE_RE.search(row['quote']) and bulk_start(row['quote']) is None]
    cleaned=[]
    for row in units:
        if row.get('kind')!='box':
            cleaned.append(row);continue
        quote=row['quote'];start=bulk_start(quote)
        if start is None:continue  # A bare negation contributes no container evidence.
        pieces=list(_EXPLICIT_PIECE_RE.finditer(quote))
        if pieces:
            if any(m.end()>start for m in pieces):return None
            # An accepted-unit witness must cover these SAME source characters.
            if not all(any(rejected.start()+m.start()>=accepted.start()
                    and rejected.start()+m.end()<=accepted.end()
                    for rejected in re.finditer(re.escape(quote),source)
                    for unit in positive for accepted in re.finditer(re.escape(unit['quote']),source)) for m in pieces):
                return None
            quote=quote[pieces[-1].end():].lstrip(' ,.;:')
            if not quote or bulk_start(quote) is None or _EXPLICIT_PIECE_RE.search(quote):return None
            row['quote']=quote
        cleaned.append(row)
    return {'counts':counts,'units':cleaned,'conflicting_count':False}


def resolve_product_reference(item, source, products):
    """A uniquely grounded spoken variant/pack outranks a model's SKU ID."""
    from app.data_loader import parse_pack_measure
    products=list(products)
    clause = item.get('source_text')
    if isinstance(clause, str) and clause.strip():
        if clause.casefold() not in source.casefold():
            return None
        source = clause
    quote=item.get('product_quote') or ''
    if not isinstance(quote, str):return None
    selector=quote
    for lo,hi,_,_ in sorted(set(_spoken_pack_spans(quote,products)),reverse=True):
        selector=selector[:lo]+' '*(hi-lo)+selector[hi:]
    selector_words=set(re.findall(r'[a-z]+',selector.casefold()))
    def matches_selector(product):
        return selector_words.issubset(set(re.findall(r'[a-z]+',product.product_name.casefold())))
    exact=[p for p in products if re.search(r'(?<!\w)'+r'\s+'.join(re.escape(t) for t in f'{p.product_name} {p.pack_size}'.split())+r'(?!\w)',source,re.I)]
    if len(exact)==1 and matches_selector(exact[0]):return exact[0]
    # Models sometimes canonicalise a word pack into digits in product_quote.
    # Recover only from literal product-family and adjacent measurement evidence
    # in the current clause, rather than trusting that nonverbatim selector.
    named = {p.product_name for p in products if re.search(
        r'(?<!\w)' + re.escape(p.product_name) + r'(?!\w)', source, re.I)}
    if len(named) == 1:
        family = next(iter(named))
        anchor = re.search(r'(?<!\w)' + re.escape(family) + r'(?!\w)', source, re.I)
        measure = _adjacent_clause_pack(source, anchor.group(), products,
                                       set(re.findall(r'[a-z]+', family.casefold())))
        if measure is not None:
            grounded = [p for p in products if p.product_name == family
                        and (p.normalized_amount, p.base_uom) == measure and matches_selector(p)]
            if len(grounded) == 1:
                return grounded[0]
    if not quote:return None
    if quote.casefold() not in source.casefold():
        # A model may expand 1L to 1 litre. Recover the actual adjacent span,
        # but never accept a product name that was not spoken in this clause.
        quoted_spans=set(_spoken_pack_spans(quote, products))
        source_spans=set(_spoken_pack_spans(source, products))
        quoted_measures={(amount,unit) for _,_,amount,unit in quoted_spans}
        source_measures={(amount,unit) for _,_,amount,unit in source_spans}
        if (len(quoted_measures)!=1 or quoted_measures!=source_measures or named
                or len(_measurement_unit_pattern().findall(source))>len(source_spans)
                or any(_is_negated_span(source,lo,hi) for lo,hi,_,_ in source_spans)):
            return None
        selector=quote
        for lo,hi,_,_ in sorted(quoted_spans,reverse=True):
            selector=selector[:lo]+' '*(hi-lo)+selector[hi:]
        selector=selector.strip(' ,():')
        anchor=re.search(r'(?<!\w)'+re.escape(selector)+r'(?!\w)',source,re.I) if selector else None
        adjacent=[(lo,hi) for lo,hi,_,_ in source_spans if anchor is not None
                  and anchor.end()<=lo and re.fullmatch(r'[\s,():]*',source[anchor.end():lo])]
        if not adjacent:
            return None
        _,shi=min(adjacent)
        quote=source[anchor.start():shi]
    amount,uom=parse_pack_measure(quote)
    spoken_spans = _spoken_pack_spans(quote, products)
    spoken_measures = {(amt, base) for _, _, amt, base in spoken_spans}
    if amount is None and len(spoken_measures) == 1:
        amount, uom = next(iter(spoken_measures))
    # Do not treat a spoken pack's number/unit words as product-name tokens.
    name_quote = quote
    for lo, hi, _, _ in sorted(spoken_spans, reverse=True):
        name_quote = name_quote[:lo] + ' ' * (hi - lo) + name_quote[hi:]
    if spoken_spans and any(ch.isalpha() and not ch.isascii() for ch in name_quote):
        # Unrecognised native number words must not collapse onto a shorter known suffix.
        return None
    unit_words={'ml','milliliter','milliliters','millilitre','millilitres','l','litre','litres','liter','liters','kg','kilogram','kilograms','g','gm','gms','gram','grams'}
    content=set(re.findall(r'[a-z]+',name_quote.casefold()))-unit_words
    if not content:return None
    if (amount is None and not spoken_spans
            and not any(ch.isalpha() and not ch.isascii() for ch in name_quote)):
        adjacent = _adjacent_clause_pack(source, quote, products, content)
        if adjacent is not None:
            amount, uom = adjacent
    matches=[p for p in products if content.issubset(set(re.findall(r'[a-z]+',p.product_name.casefold())))
        and (amount is None or (p.normalized_amount==amount and p.base_uom==uom))]
    if not matches and amount is not None and len(spoken_measures) == 1:
        # A noisy brand can keep an exact, distinctive variant and pack. Never
        # fuzzy-match variant words or let the model's SKU choose the family.
        fuzzy = []
        for product in products:
            if (product.normalized_amount, product.base_uom) != (amount, uom):
                continue
            brand = set(re.findall(r'[a-z]+', product.brand.casefold()))
            variant = set(re.findall(r'[a-z]+', product.product_name.casefold())) - brand
            spoken_brand = content - variant
            if not variant or not variant.issubset(content) or len(spoken_brand) != len(brand):
                continue
            scores = [max(SequenceMatcher(None, word, token).ratio() for token in brand)
                      for word in spoken_brand]
            strong_brand = bool(scores and min(scores) >= 0.9)
            distinctive_variant = len(variant) >= 2
            if scores and (strong_brand or distinctive_variant) and min(scores) >= 0.55 and (sum(scores) + len(variant)) / len(content) >= 0.76:
                fuzzy.append(product)
        if len(fuzzy) == 1 and not any(_is_negated_span(quote, lo, hi) for lo, hi, _, _ in spoken_spans):
            matches = fuzzy
    if not matches and amount is not None:
        # Tolerate an STT/spoken ml-vs-g unit slip ONLY when the catalog has a single SKU for
        # this product and its numeric pack measurement matches identically (e.g. 340 ml -> 340 g).
        name_only=[p for p in products if content.issubset(set(re.findall(r'[a-z]+',p.product_name.casefold())))]
        if len(name_only)==1 and name_only[0].normalized_amount==amount:
            matches=name_only
    if len(matches)!=1:return None
    match=matches[0]
    if amount is None and not content.difference(set(re.findall(r'[a-z]+',match.brand.casefold()))):return None
    return match
