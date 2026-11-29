"""Turn a spoken or typed line into ledger saves.

Free cloud models (Pollinations, then OVHcloud AI Endpoints) read every sentence
with no key required. A local Ollama model is used only when that profile is
running and the model is already in memory.
"""

import copy
from datetime import datetime
import difflib
import json
import os
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.calc import customer_detail, money, supplier_detail
from app.ledger import (
    _guard_price_change,
    _prior_sale_for_return,
    average_cost,
    create_item,
    save_expense,
    save_purchase,
    save_return,
    save_sale,
    save_supplier_payment,
    save_udhaar_gave,
    save_udhaar_got,
    update_item,
)

TABS = {"bolo", "stock", "sales", "returns", "udhaar", "purchases", "expenses"}
INTENTS = {
    "SALE", "RETURN", "UDHAAR_GAVE", "UDHAAR_GOT", "PURCHASE",
    "SUPPLIER_PAYMENT", "EXPENSE", "STOCK_ADD", "PRICE_CHANGE", "CANCEL",
}
SAVE_INTENTS = INTENTS - {"CANCEL"}
LEDGER_TABLES = {
    "sales", "udhaar", "purchases", "supplier_payments", "expenses", "returns",
}
NUMBER_KEYS = ("qty", "stock_to", "price", "cp", "sp", "total", "paid_now", "low_alert", "amount")
TEXT_KEYS = ("item", "customer", "supplier", "paid", "mode", "category", "against_item")
NEEDS_ITEM = {"SALE", "RETURN", "UDHAAR_GAVE", "PURCHASE", "STOCK_ADD", "PRICE_CHANGE"}
NEEDS_QTY = {"SALE", "RETURN", "UDHAAR_GAVE", "PURCHASE", "STOCK_ADD"}

NOT_UNDERSTOOD = "Samajh nahi aaya. Form se entry kariye."
CANCELLED = "Theek hai, kuch nahi likha."
DOWNLOADING = (
    "AI model abhi download ho raha hai. Thodi der mein phir boliye, "
    "ya form se entry kariye."
)
LOADING = "AI model load ho raha hai, ek minute mein phir boliye."
NOT_RUNNING = "AI model nahi chal raha. Form se entry kariye."
BOTH_FAIL = "AI se jud nahi paya. Thodi der mein phir boliye, ya form se entry kariye."
_FREE_GAP = 45
_OVH_GAP = 60
_OVH_BURST = 2
_OVH_REFRESH = 30 * 60
_OVH_DEFAULT = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"
_OVH_SKIP = re.compile(
    r"embed|tts|whisper|diffusion|guard|translate|summaris|vl-|vision|image|bge-|stable-diffusion",
    re.IGNORECASE,
)
_free_gate = threading.Lock()
_free_next = 0.0
_free_forced = 0.0
_free_error = None
_ovh_gate = threading.Lock()
_ovh_models = []
_ovh_off = "starting"
_ovh_checked = 0.0
_ovh_calls = {}
_ovh_forced = {}
_PHONE = re.compile(r"(?:\+?\d[\d\s\-()]{8,}\d)")
YES_WORDS = {
    "haan", "han", "ha", "yes", "ok", "okay", "theek", "thik", "theek hai", "thik hai",
    "haan ji", "han ji", "हाँ", "हां", "हा", "हाँ जी", "हां जी", "ठीक", "ठीक है",
}
NO_WORDS = {
    "nahi", "nahin", "na", "no", "cancel", "nahi ji", "nahin ji",
    "नहीं", "नही", "ना", "नहीं जी", "नही जी",
}

SCHEMA = {
    "type": "object",
    "properties": {
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "intent": {"type": "string"},
                    "fields": {
                        "type": "object",
                        "properties": {
                            "item": {"type": "string"},
                            "qty": {"type": "number"},
                            "stock_to": {"type": "number"},
                            "price": {"type": "number"},
                            "cp": {"type": "number"},
                            "sp": {"type": "number"},
                            "total": {"type": "number"},
                            "customer": {"type": "string"},
                            "supplier": {"type": "string"},
                            "paid": {"type": "string"},
                            "paid_now": {"type": "number"},
                            "mode": {"type": "string"},
                            "category": {"type": "string"},
                            "low_alert": {"type": "number"},
                            "against_item": {"type": "string"},
                        },
                    },
                    "new_names": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "number"},
                },
                "required": ["intent", "fields"],
            },
        },
        "missing": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "question": {"type": "string"},
                },
                "required": ["field", "question"],
            },
        },
    },
    "required": ["entries", "missing"],
}

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def local_ai_status() -> tuple:
    """Return (ready|loading|downloading|off, model name). Never raises."""
    model = _local_model()
    tags = _get_json(_local_url() + "/api/tags")
    if tags is None:
        return "off", model
    if not _model_listed(tags, model):
        return "downloading", model
    if _model_in_memory(model):
        return "ready", model
    return "loading", model


def ovh_ai_status() -> str:
    """Return 'on (<n> models)' or 'off' for /api/health."""
    _ensure_ovh_models()
    with _ovh_gate:
        count = len(_ovh_models)
    if count <= 0:
        return "off"
    return f"on ({count} models)"


def understand(conn, body) -> dict:
    try:
        return _understand(conn, body if isinstance(body, dict) else {})
    except Exception as error:
        return {"status": "ai_not_ready", "reply": BOTH_FAIL, "ai_error": type(error).__name__}


def _understand(conn, body) -> dict:
    text = _digits(body.get("text") or "").strip()
    if not text:
        return {"status": "not_understood", "reply": NOT_UNDERSTOOD}
    context = body.get("context") if isinstance(body.get("context"), dict) else None
    entry_id = _entry_id(conn, body.get("entry_id"))
    answered = _take_answer(conn, text, context, entry_id)
    if answered is not None:
        return answered
    filled = _fill_pending(conn, text, context, entry_id)
    if filled is not None:
        return filled
    tab = body.get("tab") if body.get("tab") in TABS else "bolo"
    alternatives = _clean_alternatives(body.get("alternatives"))
    open_party = _open_party(body.get("open"))
    if open_party:
        context = dict(context or {})
        context["open_party"] = open_party
    parsed, engine = _cloud_parse(conn, text, tab, context, alternatives)
    if isinstance(parsed, dict) and parsed.get("_wait"):
        return _wait_result(parsed["_wait"])
    if parsed is not None:
        parsed = _with_open_party(parsed, open_party)
        parsed = _stock_not_purchase(parsed, tab, context, conn)
        _remember_words(parsed, text)
        return _decide(conn, _hold_disputed(parsed, alternatives), engine or "free", entry_id)
    if _model_in_memory():
        parsed = _local_parse(conn, text, tab, context, alternatives)
        if parsed is not None:
            parsed = _with_open_party(parsed, open_party)
            parsed = _stock_not_purchase(parsed, tab, context, conn)
            return _decide(conn, _hold_disputed(parsed, alternatives), "local", entry_id)
    return {"status": "ai_not_ready", "reply": BOTH_FAIL, "ai_error": _free_error or "unavailable"}


def _cloud_parse(conn, text, tab, context, alternatives):
    """Try Pollinations then OVH models. Return (parsed|_wait dict, engine) or (None, None)."""
    global _free_error
    _ensure_ovh_models()
    messages = _messages(conn, text, tab, context, alternatives)
    tried = False
    last_error = None
    for kind, model in _cloud_slots():
        engine = _slot_engine(kind, model)
        if _slot_seconds_left(kind, model) > 0:
            continue
        tried = True
        result = _post_slot(kind, model, messages)
        if result["code"] in (402, 429):
            default = _OVH_GAP if kind == "ovh" else _FREE_GAP
            retry = _retry_after(result, default)
            _mark_slot_busy(kind, model, retry)
            reason = result["label"] or str(result["code"])
            print(f"ai error engine={engine} {reason} {(result.get('text') or '')[:200]} ms={result['ms']}", flush=True)
            continue
        _record_slot_call(kind, model)
        parsed, reason, body = _read_free(result)
        if parsed is not None:
            _free_error = None
            print(f"ai ok engine={engine} ms={result['ms']}", flush=True)
            try:
                print(f"ai json engine={engine} text={text!r} {json.dumps(parsed, ensure_ascii=False)[:1500]}", flush=True)
            except Exception:
                pass
            return parsed, engine
        last_error = reason or "error"
        _free_error = last_error
        print(f"ai error engine={engine} {last_error} {(body or '')[:200]} ms={result['ms']}", flush=True)
    soonest = _soonest_busy()
    if soonest is not None and (not tried or last_error is None):
        return {"_wait": soonest}, None
    return None, None


def _soonest_busy():
    """Smallest seconds until a cloud slot is free, or None if any slot is free now."""
    soonest = None
    for kind, model in _cloud_slots():
        left = _slot_seconds_left(kind, model)
        if left <= 0:
            return None
        if soonest is None or left < soonest:
            soonest = left
    return soonest


def _cloud_slots():
    slots = [("free", None)]
    with _ovh_gate:
        models = list(_ovh_models)
    for name in models:
        slots.append(("ovh", name))
    return slots


def _slot_engine(kind, model) -> str:
    if kind == "ovh":
        return f"ovh:{model}"
    return "free"


def _slot_seconds_left(kind, model) -> int:
    if kind == "free":
        return _free_seconds_left()
    return _ovh_seconds_left(model)


def _mark_slot_busy(kind, model, seconds) -> None:
    if kind == "free":
        _set_free_next(seconds, forced=True)
        return
    when = time.monotonic() + max(1, int(seconds))
    with _ovh_gate:
        _ovh_forced[model] = when


def _record_slot_call(kind, model) -> None:
    if kind == "free":
        if not _pollinations_key():
            _set_free_next(_FREE_GAP)
        return
    now = time.monotonic()
    with _ovh_gate:
        stamps = [t for t in _ovh_calls.get(model, []) if now - t < _OVH_GAP]
        stamps.append(now)
        _ovh_calls[model] = stamps[-_OVH_BURST:]


def _ovh_seconds_left(model) -> int:
    now = time.monotonic()
    with _ovh_gate:
        forced = _ovh_forced.get(model, 0.0) - now
        stamps = [t for t in _ovh_calls.get(model, []) if now - t < _OVH_GAP]
        _ovh_calls[model] = stamps
        if len(stamps) < _OVH_BURST:
            gap = 0.0
        else:
            gap = _OVH_GAP - (now - min(stamps))
    left = forced if forced > gap else gap
    if left <= 0:
        return 0
    return int(left + 0.999)


def _post_slot(kind, model, messages):
    if kind == "free":
        payload = {
            "model": _free_model(),
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        return _post_chat(_free_url(), payload, 45, auth=_pollinations_key())
    payload = {
        "model": model,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    return _post_chat(_ovh_url().rstrip("/") + "/chat/completions", payload, 30, auth="")


def _ensure_ovh_models() -> None:
    now = time.monotonic()
    with _ovh_gate:
        due = (now - _ovh_checked) >= _OVH_REFRESH or _ovh_checked <= 0
    if due:
        _refresh_ovh_models()


def _refresh_ovh_models() -> None:
    global _ovh_models, _ovh_off, _ovh_checked
    url = _ovh_url().rstrip("/") + "/models"
    payload = _get_json(url, timeout=15)
    with _ovh_gate:
        _ovh_checked = time.monotonic()
        if not isinstance(payload, dict):
            _ovh_models = []
            _ovh_off = "models fetch failed"
            print(f"ovh off: {_ovh_off}", flush=True)
            return
        rows = payload.get("data")
        if not isinstance(rows, list):
            _ovh_models = []
            _ovh_off = "bad models payload"
            print(f"ovh off: {_ovh_off}", flush=True)
            return
        names = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("id") or row.get("name") or "").strip()
            if name:
                names.append(name)
        picked = _pick_ovh_models(names)
        if not picked:
            _ovh_models = []
            _ovh_off = "no chat models"
            print(f"ovh off: {_ovh_off}", flush=True)
            return
        _ovh_models = picked
        _ovh_off = None


def _pick_ovh_models(names) -> list:
    chat = [name for name in names if name and not _OVH_SKIP.search(name)]
    families = {"llama": [], "mistral": [], "qwen": [], "other": []}
    for name in chat:
        low = name.lower()
        if "llama" in low:
            families["llama"].append(name)
        elif "mistral" in low:
            families["mistral"].append(name)
        elif "qwen" in low:
            families["qwen"].append(name)
        else:
            families["other"].append(name)

    def rank(name):
        low = name.lower()
        return (0 if "instruct" in low else 1, len(name), low)

    picked = []
    for key in ("llama", "mistral", "qwen"):
        group = sorted(families[key], key=rank)
        if group:
            picked.append(group[0])
    if len(picked) < 3:
        rest = []
        for key in ("llama", "mistral", "qwen", "other"):
            for name in sorted(families[key], key=rank):
                if name not in picked:
                    rest.append(name)
        for name in rest:
            if len(picked) >= 3:
                break
            picked.append(name)
    return picked[:3]


def _read_free(result):
    """Use choices[0].message.content only. Ignore reasoning."""
    if result["raw"] is None:
        return None, result["label"] or "error", result["text"]
    try:
        content = result["raw"]["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None, "empty content", result["text"]
    if isinstance(content, dict):
        loaded = _load_model(content)
        dumped = json.dumps(content, ensure_ascii=False)
        if loaded is None:
            return None, "invalid", dumped
        return loaded, None, dumped
    if not isinstance(content, str) or not content.strip():
        return None, "empty content", result["text"]
    try:
        parsed = json.loads(_json_object(content))
    except (ValueError, json.JSONDecodeError) as error:
        return None, type(error).__name__, content
    loaded = _load_model(parsed)
    if loaded is None:
        return None, "invalid", content
    return loaded, None, content


def _json_object(text: str) -> str:
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no json object")
    return cleaned[start:end + 1]


def _wait_free_slot() -> None:
    """Unused. The free-call gap is returned to the client instead of slept."""
    return None


def _free_seconds_left() -> int:
    now = time.monotonic()
    with _free_gate:
        gap = 0 if _pollinations_key() else _free_next - now
        forced = _free_forced - now
    left = gap if gap > forced else forced
    if left <= 0:
        return 0
    return int(left + 0.999)


def _set_free_next(seconds, forced=False) -> None:
    global _free_next, _free_forced
    when = time.monotonic() + max(1, int(seconds))
    with _free_gate:
        if forced:
            _free_forced = when
        else:
            _free_next = when


def _wait_result(seconds) -> dict:
    left = max(1, int(seconds))
    return {"status": "wait", "seconds": left, "reply": f"{left} second mein samjhega…"}


def _pollinations_key() -> str:
    return os.environ.get("POLLINATIONS_API_KEY", "").strip()


def _retry_after(result, default=None) -> int:
    raw = str(result.get("retry_after") or "").strip()
    if raw.isdigit():
        return max(1, int(raw))
    text = result.get("text") or ""
    match = re.search(r"retry[-_ ]?after\D{0,16}(\d+)", text, flags=re.IGNORECASE)
    if match:
        return max(1, int(match.group(1)))
    return max(1, int(default or _FREE_GAP))


def _post_chat(url, payload, timeout, auth=""):
    started = time.monotonic()
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + auth
    request = Request(url, data=data, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "replace")
            status = getattr(response, "status", 200)
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return {"raw": None, "code": status, "text": text, "label": "JSONDecodeError", "ms": _ms(started), "retry_after": ""}
        return {"raw": raw, "code": status, "text": text, "label": None, "ms": _ms(started), "retry_after": ""}
    except HTTPError as error:
        text = _error_body(error)
        code = error.code
        retry = ""
        try:
            retry = error.headers.get("Retry-After") or ""
        except Exception:
            retry = ""
        try:
            error.close()
        except Exception:
            pass
        return {"raw": None, "code": code, "text": text, "label": str(code), "ms": _ms(started), "retry_after": retry}
    except (URLError, TimeoutError, OSError, ValueError) as error:
        return {"raw": None, "code": None, "text": "", "label": type(error).__name__, "ms": _ms(started), "retry_after": ""}


def _post_free(payload):
    """Backward-compatible Pollinations POST used by older tests."""
    return _post_chat(_free_url(), payload, 45, auth=_pollinations_key())


def _ms(started) -> int:
    return int((time.monotonic() - started) * 1000)


def _error_body(error) -> str:
    try:
        return error.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _local_parse(conn, text, tab, context, alternatives):
    if not _model_in_memory():
        return None
    payload = {
        "model": _local_model(),
        "stream": False,
        "think": False,
        "keep_alive": -1,
        "options": {"temperature": 0},
        "format": SCHEMA,
        "messages": _messages(conn, text, tab, context, alternatives),
    }
    raw = _post_json(
        _local_url() + "/api/chat",
        payload,
        {"Content-Type": "application/json"},
        40,
    )
    if not isinstance(raw, dict):
        return None
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    return _load_model(message.get("content"))


def _post_json(url, payload, headers, timeout):
    data = json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return None


def _messages(conn, text, tab, context, alternatives) -> list:
    return [
        {"role": "system", "content": _instructions()},
        {"role": "user", "content": _user_prompt(conn, text, tab, context, alternatives)},
    ]


def _instructions() -> str:
    return (
        "You turn one shopkeeper utterance into JSON for a kirana cash book. "
        "Reply with JSON only.\n"
        "The transcript comes from speech recognition in Hindi or Hinglish. "
        "It may contain mishearings and English sound-alike words. "
        'Example: "poor dude" means "four doodh", and "bacha" may mean "becha". '
        "Recover the intended meaning using the lists in the user message.\n"
        "SUPPLIER_PAYMENT = money given to a supplier for goods bought earlier (paying dues), "
        "with no goods coming in now. PURCHASE = goods coming in (an item and a quantity). "
        "EXPENSE = money spent on running the shop (rent, bijli, salary, chai). "
        "UDHAAR_GOT = money a customer pays back. If money was given and it is unclear which of these it is, "
        "ask: 'Ye 100 rupaye kiske liye: supplier ka baaki chukaya, naya maal aaya, ya dukaan ka kharcha?'\n"
        "PURCHASE means buying stock FROM A SUPPLIER: use it only when a supplier is named "
        "(e.g. Lala company se liya) or the current tab is purchases. "
        "Adding goods to stock without a supplier (naya saaman, stock aaya, 10 aur aaye, stock mein daalo) is STOCK_ADD. "
        "Words like kharid 50 / kharid daam 50 / 50 ka aaya mean the cost price cp, not a purchase.\n"
        "Otherwise the current tab is a hint only. Do not trust it over the words.\n"
        "If a pending question is set, the user is answering it. "
        "Keep the known entries, fill in the answer, and return the full entries list.\n"
        "Allowed intents: SALE, RETURN, UDHAAR_GAVE, UDHAAR_GOT, PURCHASE, "
        "SUPPLIER_PAYMENT, EXPENSE, STOCK_ADD, PRICE_CHANGE, CANCEL.\n"
        "Use the EXACT item, customer and supplier names from the lists when the user "
        "means an existing one. Put any name that is not in the lists into new_names. "
        "Never use helper words, verbs or payment words as names "
        "(ko, se, pe, becha, liya, diye, rupaye, cash, upi, udhaar, wapas, haan, nahi).\n"
        "If something required is missing, do not guess. Put it in missing with a short "
        "Hinglish question.\n"
        "Numbers must be greater than 0.\n"
        "Stock fields: qty = how many items came in (or were sold, given, returned). "
        "stock_to = the TOTAL stock the shopkeeper wants an item to have after this, "
        "when they state the final count instead of how many came in. "
        "Use STOCK_ADD with stock_to for a stock count or correction; "
        "it can go together with cp / sp / low_alert in the same entry. "
        "When the user says 'A se B kar do' (change from A to B) without naming the field, "
        "look at the Items list: A is the item's CURRENT value of some field (qty, cp or sp). "
        "Put B in that field (qty -> stock_to, cp -> cp, sp -> sp). "
        "low_alert = the stock level at which to warn (stock alert).\n"
        "Money fields: qty = how many items. total = money for ALL the items together. "
        "cp = cost price of ONE item (what the shop paid the supplier for one). "
        "sp = selling price of ONE item (what the shop sells one for). "
        "price = selling price of ONE item on a SALE or UDHAAR_GAVE, and cost of ONE item on a PURCHASE.\n"
        "If the money is said per piece (ek ka, ek ke, har ek, per piece, ek ka daam, एक का, प्रति), "
        "it is a per-item value (cp, sp or price), NOT total, and 'ek ka' is never the quantity. "
        "If the money is said for the whole lot (100 ke, 100 mein, 100 ka maal, 100 diye, kul 100), it is total. "
        "On a PURCHASE, the cost goes in cp (per item) or total (whole lot); "
        "if they also say what they will sell it for (bechenge, bechne ka, selling), put that in sp. "
        "Never put the same amount in two fields.\n"
        "If the user says a price on a SALE, UDHAAR_GAVE or RETURN, use it for that entry even when it "
        "differs from the list price in Items (a one-time price). Do not ask about it.\n"
        "On a RETURN, if they say which customer brought it back (e.g. Ramesh ne wapas kiya), "
        "put that name in customer. "
        "On a RETURN, if they say a refund amount in rupees, put that TOTAL refund "
        'in amount (not price, not per-item). '
        "On a purchase, paid_now is the amount handed over now, and paid is "
        '"paid" or "baaki". mode is "cash" or "upi". '
        "confidence is from 0 to 1. Use a low confidence when the intent or the name is unclear.\n"
        "CANCEL means they do not want anything written.\n"
        "Output shape: "
        '{"entries":[{"intent":"SALE","fields":{"item":"","qty":0,"price":0,"cp":0,"sp":0,'
        '"total":0,"customer":"","supplier":"","paid":"","paid_now":0,"mode":"",'
        '"category":"","low_alert":0,"against_item":""},"new_names":[],"confidence":0}],'
        '"missing":[{"field":"","question":""}]}\n'
        "Examples:\n"
        '1. "4 doodh aur 2 biscuit beche" -> {"entries":['
        '{"intent":"SALE","fields":{"item":"Doodh (Amul 500ml)","qty":4,"mode":"cash"},"new_names":[],"confidence":0.95},'
        '{"intent":"SALE","fields":{"item":"Biscuit (Parle-G)","qty":2,"mode":"cash"},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        '2. "Gupta ji ko 2 atta udhaar" -> {"entries":['
        '{"intent":"UDHAAR_GAVE","fields":{"customer":"Gupta ji","item":"Atta 5kg","qty":2},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        '3. "Parle se 100 biscuit liye 800 rupaye 400 diye" -> {"entries":['
        '{"intent":"PURCHASE","fields":{"supplier":"Parle","item":"Biscuit (Parle-G)","qty":100,"total":800,"paid_now":400,"paid":"baaki"},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        '4. "2 doodh wapas aaya 50 rupaye" -> {"entries":['
        '{"intent":"RETURN","fields":{"item":"Doodh (Amul 500ml)","qty":2,"amount":50},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        '5. Pending question "Kitne doodh?", known fields a SALE of Doodh (Amul 500ml), user says "4" -> {"entries":['
        '{"intent":"SALE","fields":{"item":"Doodh (Amul 500ml)","qty":4,"mode":"cash"},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        '6. "Lala company se 20 doodh liye 25 rupaye ek ka, bechenge 30 mein" -> {"entries":['
        '{"intent":"PURCHASE","fields":{"supplier":"Lala company","item":"Doodh (Amul 500ml)","qty":20,"cp":25,"sp":30},"new_names":[],"confidence":0.95}'
        '],"missing":[]}\n'
        "In real output, copy names from the lists in the user message. "
        "The names in the examples are only a pattern."
    )


def _user_prompt(conn, text, tab, context, alternatives) -> str:
    items, customers, suppliers = _catalog(conn, _focus_text(text, context, alternatives))
    pending = "none"
    known = "none"
    if context:
        pending = str(context.get("question") or context.get("reply") or "none")
        known_entries = context.get("entries")
        if known_entries:
            known = json.dumps(_without_phones(known_entries), ensure_ascii=False)
        elif context.get("fields"):
            known = json.dumps(_without_phones(context.get("fields")), ensure_ascii=False)
    return (
        f"Transcript: {text}\n"
        f"{_guess_block(alternatives)}"
        f"Current tab (hint only): {tab}\n"
        f"{_open_line(context)}"
        f"Pending question: {pending}\n"
        f"Known fields: {known}\n"
        f"Items (name, qty, cp, sp, supplier):\n{items}\n"
        f"Customers (name, balance, pending udhaar items):\n{customers}\n"
        f"Suppliers (name, dues, items):\n{suppliers}\n"
    )


def _open_line(context) -> str:
    party = (context or {}).get("open_party") if isinstance(context, dict) else None
    if not party:
        return ""
    return (
        f"Open page: {party['kind']} {party['name']}. If no {party['kind']} is named, "
        f"the user means {party['name']}.\n"
    )


_GUESS_NOTE = (
    "These are speech-recognition guesses of the same sentence, possibly mixing Hindi and English "
    "(e.g. 'ten' = 10, 'das' = 10, 'दोएस' may be 'das' or 'ten'). "
    "Choose the meaning that best fits the shop data. "
    "If the guesses disagree on a NUMBER or an ITEM and you cannot be sure, do not guess: "
    "put it in missing with a question offering the options, e.g. 'Kitne Maggi? 2 ya 10?'."
)


def _guess_block(alternatives) -> str:
    if not alternatives:
        return ""
    lines = [_GUESS_NOTE, "Speech guesses (best first):"]
    for index, alt in enumerate(alternatives, start=1):
        confidence = alt.get("confidence")
        score = f"{confidence:.2f}" if isinstance(confidence, (int, float)) else "-"
        lines.append(f"{index}. ({score}) {alt['text']}")
    return "\n".join(lines) + "\n"


def _catalog(conn, focus: str) -> tuple:
    item_rows = [
        row for row in conn.execute(
            """
            SELECT i.name, i.qty, i.cp, i.sp, s.name AS supplier
            FROM items i
            LEFT JOIN suppliers s ON s.id = i.supplier_id
            ORDER BY i.id
            """
        ).fetchall()
        if not _has_phone(row["name"]) and not _has_phone(row["supplier"])
    ]
    picked_items = _closest([row["name"] for row in item_rows], focus, 10)
    item_by_name = {row["name"]: row for row in item_rows}
    item_lines = []
    for name in picked_items:
        row = item_by_name[name]
        item_lines.append(
            f"{row['name']} | qty {_say(row['qty'])} | cp {_say(row['cp']) if row['cp'] is not None else '-'} "
            f"| sp {_say(row['sp']) if row['sp'] is not None else '-'} | supplier {row['supplier'] or '-'}"
        )
    customer_rows = [
        row for row in conn.execute("SELECT id, name FROM customers ORDER BY id")
        if not _has_phone(row["name"])
    ]
    picked_customers = _closest([row["name"] for row in customer_rows], focus, 5)
    customer_by_name = {row["name"]: row for row in customer_rows}
    customer_lines = []
    for name in picked_customers:
        row = customer_by_name[name]
        detail = customer_detail(conn, row["id"])
        balance = detail["balance"] if detail else 0
        pending = []
        for item in (detail or {}).get("rows") or []:
            if float(item.get("baaki") or 0) > 0 and item.get("item_name") and not _has_phone(item.get("item_name")):
                if item["item_name"] not in pending:
                    pending.append(item["item_name"])
        customer_lines.append(
            f"{row['name']} | balance {_say(balance)} | pending {', '.join(pending) if pending else '-'}"
        )
    supplier_rows = [
        row for row in conn.execute("SELECT id, name FROM suppliers ORDER BY id")
        if not _has_phone(row["name"])
    ]
    picked_suppliers = _closest([row["name"] for row in supplier_rows], focus, 5)
    supplier_by_name = {row["name"]: row for row in supplier_rows}
    supplier_lines = []
    for name in picked_suppliers:
        row = supplier_by_name[name]
        detail = supplier_detail(conn, row["id"])
        dues = detail["dues"] if detail else 0
        names = [item for item in _supplier_item_names(conn, row["id"]) if not _has_phone(item)]
        supplier_lines.append(
            f"{row['name']} | dues {_say(dues)} | items {', '.join(names) if names else '-'}"
        )
    return (
        "\n".join(item_lines) or "(none)",
        "\n".join(customer_lines) or "(none)",
        "\n".join(supplier_lines) or "(none)",
    )


def _supplier_item_names(conn, supplier_id) -> list:
    rows = conn.execute(
        """
        SELECT name FROM (
          SELECT i.name AS name FROM items i WHERE i.supplier_id = ?
          UNION
          SELECT i.name AS name FROM purchases p
          JOIN items i ON i.id = p.item_id
          WHERE p.supplier_id = ?
        )
        ORDER BY name
        """,
        (supplier_id, supplier_id),
    ).fetchall()
    return [row["name"] for row in rows]


def _load_model(content):
    if isinstance(content, dict):
        parsed = content
    elif isinstance(content, str):
        try:
            parsed = _parse_json(content)
        except (ValueError, json.JSONDecodeError):
            return None
    else:
        return None
    if not isinstance(parsed, dict):
        return None
    raw_entries = parsed.get("entries")
    raw_missing = parsed.get("missing") or []
    if not isinstance(raw_entries, list) or not isinstance(raw_missing, list):
        return None
    entries = []
    for raw in raw_entries:
        entry = _clean_entry(raw)
        if entry is None:
            return None
        entries.append(entry)
    missing = []
    for raw in raw_missing:
        if not isinstance(raw, dict):
            continue
        field = str(raw.get("field") or "").strip()
        question = str(raw.get("question") or "").strip()
        if field and question:
            missing.append({"field": field, "question": question})
    if not entries and not missing:
        return None
    return {"entries": entries, "missing": missing}


def _clean_entry(raw):
    if not isinstance(raw, dict):
        return None
    intent = str(raw.get("intent") or "").strip().upper().replace(" ", "_").replace("-", "_")
    if intent not in INTENTS:
        return None
    fields_in = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
    fields = {}
    for key in TEXT_KEYS:
        if key not in fields_in or fields_in.get(key) is None:
            continue
        text = _digits(fields_in.get(key)).strip()
        if not text:
            continue
        if key == "mode":
            text = text.lower()
            if text not in ("cash", "upi"):
                continue
        if key == "paid":
            text = text.lower()
            if text not in ("paid", "baaki"):
                continue
        fields[key] = text
    for key in NUMBER_KEYS:
        if key not in fields_in or fields_in.get(key) in (None, ""):
            continue
        number = _number(fields_in.get(key))
        if number is None or number <= 0:
            continue
        fields[key] = number
    new_names = []
    for name in raw.get("new_names") or []:
        text = str(name).strip()
        if text and text not in new_names:
            new_names.append(text)
    return {
        "intent": intent,
        "fields": fields,
        "new_names": new_names,
        "confidence": _confidence(raw.get("confidence")),
    }


def _decide(conn, parsed, engine, entry_id) -> dict:
    entries = [entry for entry in parsed["entries"] if entry["intent"] != "CANCEL"]
    if parsed["entries"] and not entries:
        return {"status": "cancelled", "reply": CANCELLED, "engine": engine}
    if not entries and not parsed["missing"]:
        return {"status": "not_understood", "reply": NOT_UNDERSTOOD, "engine": engine}
    gap = _first_gap(parsed["missing"], entries)
    if gap is not None:
        return _ask_result(entries, gap["field"], gap["question"], engine)
    items = _names(conn, "items")
    customers = _names(conn, "customers")
    suppliers = _names(conn, "suppliers")
    for entry in entries:
        _canon(entry, items, customers, suppliers)
    if any(_needs_confirm(entry, items, customers, suppliers) for entry in entries):
        reply = " aur ".join(_sentence(entry) for entry in entries).rstrip(".") + ". Sahi hai?"
        return {
            "status": "confirm",
            "reply": reply,
            "context": _pending("confirm", entries, None, reply, engine),
            "engine": engine,
        }
    return _save_all(conn, entries, entry_id, engine)


def _first_gap(missing, entries):
    if missing:
        return missing[0]
    for entry in entries:
        for field in _required(entry):
            return {"field": field, "question": _fallback_question(field, entry)}
    return None


def _required(entry) -> list:
    intent = entry["intent"]
    fields = entry["fields"]
    missing = []
    if intent in NEEDS_ITEM and not fields.get("item"):
        missing.append("item")
    if intent in NEEDS_QTY and fields.get("qty") is None and not (
        intent in ("STOCK_ADD", "PRICE_CHANGE") and fields.get("stock_to") is not None
    ):
        missing.append("qty")
    if intent in ("UDHAAR_GAVE", "UDHAAR_GOT") and not fields.get("customer"):
        missing.append("customer")
    if intent in ("PURCHASE", "SUPPLIER_PAYMENT") and not fields.get("supplier"):
        missing.append("supplier")
    # Money received / paid with no amount means "all of it": handled later with a confirm.
    if intent == "EXPENSE" and _amount(fields) is None:
        missing.append("total")
    if intent == "EXPENSE" and not fields.get("category"):
        missing.append("category")
    if intent == "PRICE_CHANGE" and all(
        fields.get(key) is None for key in ("price", "sp", "cp", "stock_to", "low_alert")
    ):
        missing.append("price")
    return missing


def _needs_confirm(entry, items, customers, suppliers) -> bool:
    if entry["confidence"] < 0.7:
        return True
    fields = entry["fields"]
    if (
        fields.get("item") and _exact(fields.get("item"), items) is None
        and entry.get("intent") not in ("SALE", "UDHAAR_GAVE", "RETURN")
    ):
        # (Selling / giving / returning an item not in stock is refused with a clear
        # message later, so there is nothing to confirm.)
        return True
    if fields.get("against_item") and _exact(fields.get("against_item"), items) is None:
        return True
    if fields.get("customer") and _exact(fields.get("customer"), customers) is None:
        return True
    if fields.get("supplier") and _exact(fields.get("supplier"), suppliers) is None:
        return True
    return False


def _canon(entry, items, customers, suppliers) -> None:
    fields = entry["fields"]
    for key, names in (
        ("item", items),
        ("against_item", items),
        ("customer", customers),
        ("supplier", suppliers),
    ):
        found = _exact(fields.get(key), names)
        if found:
            fields[key] = found


def _ask_result(entries, field, question, engine) -> dict:
    return {
        "status": "ask",
        "reply": question,
        "context": _pending("ask", entries, field, question, engine),
        "engine": engine,
    }


def _pending(phase, entries, field, question, engine) -> dict:
    stored = copy.deepcopy(entries)
    fields = stored[0]["fields"] if stored else {}
    if field:
        fields = dict(fields)
    context = {
        "phase": phase,
        "engine": engine,
        "entries": stored,
        "field": field,
        "question": question,
        "fields": fields,
    }
    return context


def _to_stock_add(entry) -> None:
    """A purchase with no supplier is just goods added to stock."""
    entry["intent"] = "STOCK_ADD"
    fields = entry.setdefault("fields", {})
    qty = fields.get("qty")
    if fields.get("cp") is None and fields.get("price") is not None:
        fields["cp"] = fields.get("price")
    if fields.get("cp") is None and fields.get("total") is not None and qty:
        try:
            fields["cp"] = round(float(fields["total"]) / float(qty), 2)
        except (TypeError, ValueError, ZeroDivisionError):
            pass
    for key in ("supplier", "paid", "paid_now", "total", "price"):
        fields.pop(key, None)


def _money_only_payment(entry) -> None:
    """A "purchase" with only money (no item, no quantity) is paying a supplier, not goods coming in."""
    if entry.get("intent") != "PURCHASE":
        return
    fields = entry.get("fields") or {}
    if fields.get("item") or fields.get("qty") is not None:
        return
    money_said = None
    for key in ("total", "paid_now", "price", "cp"):
        if fields.get(key) is not None:
            money_said = fields[key]
            break
    if money_said is None:
        return
    entry["intent"] = "SUPPLIER_PAYMENT"
    for key in ("paid_now", "price", "cp", "sp", "paid", "stock_to"):
        fields.pop(key, None)
    fields["total"] = money_said


def _new_item_price(entry, tab, known_items) -> None:
    """Prices for an item that is NOT in the list yet: it is a new item coming in,
    not a price change (a price change needs an existing item). It then asks "Kitne?"."""
    if known_items is None or entry.get("intent") != "PRICE_CHANGE":
        return
    fields = entry.get("fields") or {}
    if not fields.get("item") or _exact(fields["item"], known_items):
        return
    if fields.get("cp") is None and fields.get("price") is not None and tab == "purchases":
        fields["cp"] = fields.pop("price")
    elif fields.get("sp") is None and fields.get("price") is not None:
        fields["sp"] = fields.pop("price")
    entry["intent"] = "PURCHASE" if tab == "purchases" else "STOCK_ADD"


def _price_not_stock(entry, known_items=None) -> None:
    """Only a price / alert was said, no quantity and no supplier
    (e.g. "biscuit kharidne ka daam 5 rupaye"): that is a price change, not goods coming in."""
    if entry.get("intent") not in ("PURCHASE", "STOCK_ADD"):
        return
    fields = entry.get("fields") or {}
    if fields.get("supplier") or fields.get("qty") is not None or fields.get("stock_to") is not None:
        return
    if not fields.get("item"):
        return
    if known_items is not None and not _exact(fields["item"], known_items):
        return  # a new item needs a quantity, so it stays stock / kharid (asks "Kitne?")
    if entry.get("intent") == "PURCHASE":
        if fields.get("cp") is None and fields.get("price") is not None:
            fields["cp"] = fields.pop("price")
        for key in ("total", "paid", "paid_now"):
            fields.pop(key, None)
    if all(fields.get(key) is None for key in ("cp", "sp", "price", "low_alert")):
        return
    entry["intent"] = "PRICE_CHANGE"


def _remember_words(parsed, text) -> None:
    """Keep the spoken sentence with a payment, so "chini 60 wale ke 500 diye" can pick the
    cheeni-60 row by itself when there are several rows."""
    for entry in (parsed or {}).get("entries") or []:
        if isinstance(entry, dict) and entry.get("intent") in ("SUPPLIER_PAYMENT", "UDHAAR_GOT"):
            entry.setdefault("fields", {})["_said"] = text


def _open_party(raw):
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    name = " ".join(str(raw.get("name") or "").split())
    if kind not in ("supplier", "customer") or not name:
        return None
    return {"kind": kind, "name": name}


_PARTY_INTENTS = {
    "supplier": ("PURCHASE", "SUPPLIER_PAYMENT"),
    "customer": ("UDHAAR_GAVE", "UDHAAR_GOT"),
}


def _with_open_party(parsed, open_party):
    """On a supplier's / customer's own page, an entry that names nobody means that person."""
    if not open_party or not isinstance(parsed, dict):
        return parsed
    key = open_party["kind"]
    for entry in parsed.get("entries") or []:
        if not isinstance(entry, dict) or entry.get("intent") not in _PARTY_INTENTS[key]:
            continue
        fields = entry.setdefault("fields", {})
        if not fields.get(key):
            fields[key] = open_party["name"]
    parsed["missing"] = [
        m for m in parsed.get("missing") or []
        if not (isinstance(m, dict) and m.get("field") == key)
    ]
    return parsed


def _trust_spoken_price(parsed) -> None:
    """A price the user said on a sale / udhaar / return is used as said (for that entry only).
    Drop any AI question that doubts it because it differs from the list price."""
    entries = [e for e in parsed.get("entries") or [] if isinstance(e, dict)]
    said_price = any(
        e.get("intent") in ("SALE", "UDHAAR_GAVE", "RETURN")
        and any((e.get("fields") or {}).get(k) is not None for k in ("price", "total", "amount"))
        for e in entries
    )
    if not said_price:
        return
    parsed["missing"] = [
        m for m in parsed.get("missing") or []
        if not (isinstance(m, dict) and m.get("field") in ("price", "sp", "total", "amount"))
    ]


def _payment_questions_by_code(parsed) -> None:
    """For money paid / received, the app itself asks which row and how much (with buttons).
    Drop the AI's own questions about that; keep only a missing name question."""
    entries = [e for e in parsed.get("entries") or [] if isinstance(e, dict)]
    if not entries or not all(e.get("intent") in ("SUPPLIER_PAYMENT", "UDHAAR_GOT") for e in entries):
        return
    keep = []
    for item in parsed.get("missing") or []:
        field = item.get("field") if isinstance(item, dict) else None
        if field in ("supplier", "customer") and not any(
            (e.get("fields") or {}).get(field) for e in entries
        ):
            keep.append(item)
    parsed["missing"] = keep


def _stock_not_purchase(parsed, tab, context, conn=None):
    """Purchase only when a supplier is named, or on the Kharid tab.
    Anything else that adds goods is a plain stock entry (no supplier question)."""
    if not isinstance(parsed, dict):
        return parsed
    asked_supplier = isinstance(context, dict) and context.get("field") == "supplier"
    known_items = _names(conn, "items") if conn is not None else None
    for entry in parsed.get("entries") or []:
        if isinstance(entry, dict):
            _money_only_payment(entry)
            _new_item_price(entry, tab, known_items)
            _price_not_stock(entry, known_items)
        if not isinstance(entry, dict) or entry.get("intent") != "PURCHASE":
            continue
        fields = entry.get("fields") or {}
        if fields.get("supplier"):
            continue
        if tab == "purchases" and not asked_supplier:
            continue
        _to_stock_add(entry)
    _payment_questions_by_code(parsed)
    _trust_spoken_price(parsed)
    if isinstance(parsed.get("missing"), list):
        parsed["missing"] = [m for m in parsed["missing"] if m != "supplier"] if not any(
            isinstance(e, dict) and e.get("intent") == "PURCHASE" for e in parsed.get("entries") or []
        ) else parsed["missing"]
    return parsed


def _take_answer(conn, text, context, entry_id):
    if not context:
        return None
    word = _yes_no(text)
    if word is None:
        return None
    engine = _known_engine(context)
    if word == "no" and context.get("field") == "supplier":
        entries = copy.deepcopy(context.get("entries") or [])
        if entries and all(entry.get("intent") == "PURCHASE" for entry in entries):
            for entry in entries:
                _to_stock_add(entry)
            return _save_all(conn, entries, entry_id, engine)
    if word == "no" and context.get("field") == "total":
        entries = copy.deepcopy(context.get("entries") or [])
        if entries and all(e.get("intent") in ("UDHAAR_GOT", "SUPPLIER_PAYMENT") for e in entries):
            # "Poora mil gaya / de diya?" -> nahi: ask how much instead of cancelling.
            for entry in entries:
                entry.setdefault("fields", {}).pop("total", None)
            asked = _pending("ask", entries, "total", "Kitne rupaye?", engine)
            asked["index"] = context.get("index", 0)
            return {"status": "ask", "reply": "Kitne rupaye?", "context": asked, "engine": engine, "field": "total"}
    if word == "no":
        return {"status": "cancelled", "reply": CANCELLED, "engine": engine}
    phase = context.get("phase")
    if phase not in ("confirm", "not_enough_stock", "too_many_returns", "check_price") and context.get("field") != "confirm":
        return None
    entries = copy.deepcopy(context.get("entries") or [])
    if not entries or any(entry.get("intent") not in SAVE_INTENTS for entry in entries):
        return None
    if phase == "not_enough_stock":
        blocked = _apply_cap(entries, "available")
        if blocked:
            return _hold(context, engine)
    elif phase == "too_many_returns":
        blocked = _apply_cap(entries, "allowed")
        if blocked:
            return _hold(context, engine)
    elif phase == "check_price":
        for entry in entries:
            entry.setdefault("fields", {})["price_ok"] = True
    elif context.get("field") == "confirm":
        for entry in entries:
            if entry.get("intent") == "STOCK_ADD":
                entry["intent"] = "PURCHASE"
                entry["fields"].setdefault("paid", "baaki")
    return _save_all(conn, entries, entry_id, engine)


_NUMBER_FIELDS = {"qty", "stock_to", "amount", "price", "total", "paid_now", "cp", "sp"}


def _fill_pending(conn, text, context, entry_id):
    """Answer a pending question from the words alone. None means the AI is needed."""
    if not isinstance(context, dict):
        return None
    phase = context.get("phase") or ""
    field = str(context.get("field") or "")
    if phase in ("confirm", "not_enough_stock", "too_many_returns", "check_price") or field == "confirm":
        if field not in _NUMBER_FIELDS or _only_number(text) is None:
            return None
    entries = copy.deepcopy(context.get("entries") or [])
    if not entries:
        return None
    if field in _NUMBER_FIELDS:
        number = _only_number(text)
        if number is None:
            return None
        _write_pending_field(entries, context, field, number)
    elif field in ("customer", "supplier", "item", "against_item"):
        found = _close_name(text, _pending_names(conn, context, field))
        if not found:
            return None
        _write_pending_field(entries, context, field, found)
    elif field == "price_choice":
        price = _price_choice(text, context.get("choices") or [])
        if price is None:
            return _ask_choice_again(text, context)
        _set_chosen_price(entries, context, price)
    elif field == "against_id":
        chosen = _match_choice(text, context.get("choices") or [])
        if chosen is None:
            # The AI cannot pick a row (it does not know them): ask again, never guess.
            return _ask_choice_again(text, context)
        _write_pending_field(entries, context, field, chosen)
    else:
        return None
    if phase == "check_price":
        for entry in entries:
            (entry.get("fields") or {}).pop("price_ok", None)
            if field == "price":
                (entry.get("fields") or {}).pop("sp", None)
    return _decide(conn, {"entries": entries, "missing": []}, _known_engine(context), entry_id)


def _price_choice(text, choices):
    """Returns a price per item (sale / udhaar) or a total (return), as the choice holds it."""
    """Answer to "list price X hai, is baar Y mein?": a button, haan (= the said price),
    or any one number (a different price)."""
    said = " ".join(_digits(text).casefold().split())
    for choice in choices:
        if " ".join(str(choice.get("label") or "").casefold().split()) == said:
            return choice.get("price", choice.get("total"))
    if _yes_no(text) == "yes":
        for choice in choices:
            if choice.get("id") == "said":
                return choice.get("price", choice.get("total"))
    number = _only_number(text)
    if number is not None and float(number) > 0:
        return float(number)
    return None


def _set_chosen_price(entries, context, price) -> None:
    index = context.get("index")
    target = entries[index] if isinstance(index, int) and 0 <= index < len(entries) else entries[0]
    fields = target.setdefault("fields", {})
    if target.get("intent") == "RETURN":
        # For a return the chosen number is the total refund.
        fields.pop("price", None)
        fields.pop("amount", None)
        fields["total"] = price
    else:
        fields["price"] = price
        fields.pop("total", None)
        fields.pop("sp", None)
    fields["price_said_ok"] = True


def _ask_choice_again(text, context) -> dict:
    """Answer did not pick one row. If it named an item that several rows share,
    keep only those rows; then ask again with a hint."""
    choices = list(context.get("choices") or [])
    items = sorted({str(c.get("item") or "") for c in choices if c.get("item")})
    best, best_score = None, 0.0
    for name in items:
        score = _name_score(text, name)
        if score > best_score:
            best, best_score = name, score
    narrowed = [c for c in choices if best and best_score >= 0.6 and c.get("item") == best]
    if len(narrowed) > 1:
        choices = narrowed
        question = (
            f"{len(choices)} hisaab {_short(best)} ke hain. Kaunsa? "
            "Button dabaiye, ya date ya baaki rakam boliye."
        )
    else:
        question = "Kaunsa hisaab? Button dabaiye, ya saaman, date ya baaki rakam boliye."
    asked = copy.deepcopy(context)
    asked["choices"] = choices
    asked["question"] = question
    asked["phase"] = "ask"
    if context.get("field") == "price_choice":
        question = "Kis daam mein? Button dabaiye ya daam boliye."
        asked["question"] = question
        asked["choices"] = list(context.get("choices") or [])
    return {
        "status": "ask",
        "reply": question,
        "context": asked,
        "engine": _known_engine(context),
        "field": asked.get("field") or "against_id",
    }


def _match_choice(text, choices):
    """Which listed entry the answer means: the button label itself, or one number
    that matches exactly one entry's baaki amount or date."""
    said = " ".join(_digits(text).casefold().split())
    for choice in choices:
        if " ".join(str(choice.get("label") or "").casefold().split()) == said:
            return choice.get("id")
    items = sorted({str(c.get("item") or "") for c in choices if c.get("item")})
    named = _close_name(text, items) if items else None
    if not named and items:
        scored = sorted(((_name_score(text, n), n) for n in items), reverse=True)
        if scored[0][0] >= 0.6 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.15):
            named = scored[0][1]
    if named:
        hits = [c for c in choices if c.get("item") == named]
        if len(hits) == 1:
            return hits[0].get("id")
    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", said)]
    for number in numbers:
        hits = []
        for c in choices:
            same_amount = abs(float(c.get("baaki") or 0) - number) < 1e-6
            same_day = float(number).is_integer() and re.search(
                rf"(?:^|· ){int(number)} [A-Za-z]{{3}}\b", str(c.get("label") or "")
            )
            same_qty = c.get("qty") is not None and abs(float(c.get("qty") or 0) - number) < 1e-6
            if same_amount or same_day or same_qty:
                hits.append(c)
        if len(hits) == 1:
            return hits[0].get("id")
    return None


def _write_pending_field(entries, context, field, value) -> None:
    index = context.get("index")
    target = None
    if isinstance(index, int) and 0 <= index < len(entries):
        target = entries[index]
    else:
        for entry in entries:
            current = (entry.get("fields") or {}).get(field)
            if current in (None, ""):
                target = entry
                break
        if target is None:
            target = entries[0]
    fields = target.setdefault("fields", {})
    fields[field] = value
    if field == "amount":
        fields["total"] = value


def _only_number(text):
    """The answer's number, but only when the answer holds exactly one number.
    A sentence with several numbers (a correction) goes to the AI instead."""
    found = re.findall(r"\d+(?:\.\d+)?", _digits(text))
    if len(found) != 1:
        return None
    return _first_digits(text)


def _first_digits(text):
    match = re.search(r"\d+(?:\.\d+)?", _digits(text))
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    if number <= 0:
        return None
    return number


def _pending_names(conn, context, field) -> list:
    table = "items" if field in ("item", "against_item") else ("customers" if field == "customer" else "suppliers")
    names = _names(conn, table)
    question = str(context.get("question") or "").casefold()
    mentioned = []
    for name in names:
        short = str(name).split("(")[0].strip().casefold()
        if short and short in question:
            mentioned.append(name)
    return mentioned or names


def _close_name(text, names):
    raw = " ".join(str(text or "").strip().split())
    if len(raw) < 2 or not re.search(r"[^\W\d_]", raw, flags=re.UNICODE):
        return None
    exact = _exact(raw, names)
    if exact:
        return exact
    best_name = None
    best = 0.0
    second = 0.0
    for name in names:
        score = _name_score(raw, name)
        if score > best:
            second = best
            best = score
            best_name = name
        elif score > second:
            second = score
    if best_name and (best >= 0.99 or (best >= 0.8 and best - second >= 0.08)):
        return best_name
    return None


def _name_score(text, name) -> float:
    left = " ".join(str(text).casefold().split())
    right = " ".join(str(name).casefold().split())
    short = right.split("(")[0].strip()
    if not left:
        return 0.0
    if left == right or left == short:
        return 1.0
    ratio = max(
        difflib.SequenceMatcher(None, left, right).ratio(),
        difflib.SequenceMatcher(None, left, short).ratio(),
    )
    if short and (left in short or short in left):
        ratio = max(ratio, 0.86)
    return ratio


def _apply_cap(entries, key) -> bool:
    """Copy a ledger cap into qty. Return True when the cap cannot be sold."""
    blocked = False
    seen = False
    for entry in entries:
        if key not in entry.get("fields", {}):
            continue
        seen = True
        amount = entry["fields"].get(key)
        if not _can_accept(amount):
            blocked = True
            continue
        entry["fields"]["qty"] = float(amount)
        entry["fields"].pop(key, None)
    return blocked or not seen


def _hold(context, engine) -> dict:
    status = context.get("phase") or "ask"
    return {
        "status": status,
        "reply": context.get("question") or NOT_UNDERSTOOD,
        "context": context,
        "engine": engine,
    }


def _save_all(conn, entries, entry_id, engine) -> dict:
    stored = copy.deepcopy(entries)
    rows = []
    replies = []
    for index, entry in enumerate(stored):
        outcome = _save_one(conn, entry, entry_id)
        if outcome.get("status") != "saved":
            return _interrupted(outcome, stored, index, engine)
        rows.extend(outcome.get("rows") or [])
        if outcome.get("reply"):
            replies.append(outcome["reply"])
    return {
        "status": "saved",
        "entries": rows,
        "reply": " ".join(replies),
        "engine": engine,
    }


def _interrupted(outcome, entries, index, engine) -> dict:
    stored = copy.deepcopy(entries)
    fields = outcome.get("fields")
    if isinstance(fields, dict):
        stored[index]["fields"] = fields
    status = outcome.get("status") or "ask"
    phase = status if status in ("ask", "not_enough_stock", "too_many_returns", "confirm", "check_price") else "ask"
    field = None
    previous = outcome.get("context") if isinstance(outcome.get("context"), dict) else {}
    field = previous.get("field")
    question = outcome.get("reply") or ""
    context = _pending(phase, stored, field, question, engine)
    context["fields"] = dict(stored[index]["fields"])
    context["index"] = index
    if outcome.get("choices"):
        context["choices"] = outcome["choices"]
    if status == "check_price":
        for key in ("old", "new", "item", "field"):
            if outcome.get(key) is not None:
                context["fields"][key if key != "field" else "check_field"] = outcome.get(key)
                if key != "field":
                    context[key] = outcome.get(key)
        if outcome.get("field"):
            context["field"] = "cp" if outcome.get("field") == "cp" else "price"
            context["fields"]["check_field"] = outcome.get("field")
    return {
        "status": status,
        "reply": question,
        "context": context,
        "engine": engine,
        "field": context.get("field"),
        "old": outcome.get("old"),
        "new": outcome.get("new"),
        "item": outcome.get("item"),
        "message": outcome.get("message") or question,
    }


def _save_one(conn, entry, entry_id) -> dict:
    intent = entry.get("intent")
    fields = dict(entry.get("fields") or {})
    if intent == "SALE":
        return _run_move(conn, intent, fields, entry_id, save_sale, _sale_body)
    if intent == "RETURN":
        return _run_move(conn, intent, fields, entry_id, save_return, _return_body)
    if intent == "UDHAAR_GAVE":
        return _run_gave(conn, fields, entry_id)
    if intent == "UDHAAR_GOT":
        return _run_got(conn, fields, entry_id)
    if intent == "PURCHASE":
        return _run_purchase(conn, fields, entry_id)
    if intent == "SUPPLIER_PAYMENT":
        return _run_payment(conn, fields, entry_id)
    if intent == "EXPENSE":
        return _run_expense(conn, fields, entry_id)
    if intent == "STOCK_ADD":
        return _run_stock(conn, fields, entry_id)
    if intent == "PRICE_CHANGE":
        return _run_price(conn, fields, entry_id)
    return {"status": "not_understood", "reply": NOT_UNDERSTOOD}


def _run_move(conn, intent, fields, entry_id, save, body_for) -> dict:
    if not fields.get("item"):
        return _plain_ask(intent, fields, "item", "Kaunsa saaman?")
    if fields.get("qty") is None:
        return _plain_ask(intent, fields, "qty", f"Kitne {_short(fields['item'])}?")
    if intent == "SALE":
        asked = _ask_if_off_list(conn, intent, fields)
        if asked is not None:
            return asked
    if intent == "RETURN":
        asked = _ask_if_off_refund(conn, fields)
        if asked is not None:
            return asked
    return _from_ledger(conn, intent, fields, entry_id, save(conn, body_for(fields)))


def _ask_if_off_refund(conn, fields):
    """A refund amount said for a return that differs from what the item last sold for
    (or its list price): ask once before using it."""
    if fields.get("price_said_ok"):
        return None
    qty = float(fields.get("qty") or 0)
    said_total = _amount(fields)
    if said_total is None and fields.get("price") is not None and qty:
        said_total = float(fields["price"]) * qty
    if said_total is None or qty <= 0:
        return None
    row = conn.execute(
        "SELECT id, sp FROM items WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))", (fields["item"],),
    ).fetchone()
    if row is None:
        return None
    prior = _prior_sale_for_return(conn, row["id"])
    if prior is not None:
        unit, where = prior["unit_price"], "pichhli baar"
    elif row["sp"] is not None and float(row["sp"]) > 0:
        unit, where = float(row["sp"]), "list mein"
    else:
        return None
    usual = float(money(unit * qty))
    said_total = float(money(float(said_total)))
    if abs(usual - said_total) < 0.005:
        return None
    question = (
        f"{_short(fields['item'])} {where} ₹{_say(unit)} ek ka tha "
        f"({_say(qty)} ka ₹{_say(usual)}). Is baar ₹{_say(said_total)} wapas dena hai? "
        "(Koi aur rakam ho to boliye.)"
    )
    asked = _plain_ask("RETURN", fields, "price_choice", question)
    asked["choices"] = [
        {"id": "said", "label": f"Haan, ₹{_say(said_total)}", "total": said_total},
        {"id": "list", "label": f"₹{_say(usual)} wapas", "total": usual},
    ]
    return asked


def _spoken_unit(fields):
    """The per-item price the user said (price, or total / qty), if any."""
    if fields.get("price") is not None:
        return float(fields["price"])
    if fields.get("total") is not None and fields.get("qty"):
        return float(money(float(fields["total"]) / float(fields["qty"])))
    return None


def _ask_if_off_list(conn, intent, fields):
    """A price said while selling / giving udhaar that differs from the list price:
    ask once before using it (Chrome can mishear numbers). The list price never changes."""
    if fields.get("price_said_ok"):
        return None
    said = _spoken_unit(fields)
    if said is None:
        return None
    row = conn.execute(
        "SELECT sp FROM items WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))", (fields["item"],),
    ).fetchone()
    if row is None or row["sp"] is None or float(row["sp"]) <= 0:
        return None
    listed = float(row["sp"])
    if abs(said - listed) < 0.005:
        return None
    verb = "dena" if intent == "UDHAAR_GAVE" else "bechna"
    question = (
        f"{_short(fields['item'])} ki list price ₹{_say(listed)} hai. "
        f"Is baar ₹{_say(said)} mein {verb} hai? (Koi aur daam ho to boliye.)"
    )
    asked = _plain_ask(intent, fields, "price_choice", question)
    asked["choices"] = [
        {"id": "said", "label": f"Haan, ₹{_say(said)}", "price": said},
        {"id": "list", "label": f"List wala ₹{_say(listed)}", "price": listed},
    ]
    return asked


def _sale_body(fields) -> dict:
    body = {"item": fields["item"], "qty": fields["qty"]}
    if fields.get("mode") in ("cash", "upi"):
        body["mode"] = fields["mode"]
    _put_price(body, fields)
    _put_price_ok(body, fields)
    return body


def _return_body(fields) -> dict:
    body = {"item": fields["item"], "qty": fields["qty"]}
    if fields.get("customer"):
        body["customer"] = fields["customer"]
    amount = _amount(fields)
    if amount is not None:
        body["amount"] = amount
    return body


def _put_price(body, fields) -> None:
    if fields.get("cp") is not None:
        body["cp"] = fields["cp"]
    price = fields.get("price")
    if price is None and fields.get("sp") is not None:
        price = fields["sp"]
    if price is None and fields.get("total") is not None and fields.get("qty"):
        price = money(float(fields["total"]) / float(fields["qty"]))
    if price is not None:
        body["price"] = price


def _put_price_ok(body, fields) -> None:
    if fields.get("price_ok"):
        body["price_ok"] = True


def _run_gave(conn, fields, entry_id) -> dict:
    if not fields.get("customer"):
        return _plain_ask("UDHAAR_GAVE", fields, "customer", "Kiska udhaar?")
    if not fields.get("item"):
        return _plain_ask("UDHAAR_GAVE", fields, "item", "Kaunsa saaman?")
    if fields.get("qty") is None:
        return _plain_ask("UDHAAR_GAVE", fields, "qty", f"Kitne {_short(fields['item'])}?")
    asked = _ask_if_off_list(conn, "UDHAAR_GAVE", fields)
    if asked is not None:
        return asked
    body = {"customer": fields["customer"], "item": fields["item"], "qty": fields["qty"]}
    _put_price(body, fields)
    _put_price_ok(body, fields)
    return _from_ledger(conn, "UDHAAR_GAVE", fields, entry_id, save_udhaar_gave(conn, body))


def _run_got(conn, fields, entry_id) -> dict:
    if not fields.get("customer"):
        return _plain_ask("UDHAAR_GOT", fields, "customer", "Kiska udhaar?")
    picked = _pick_entry(conn, "UDHAAR_GOT", fields, "customer")
    if picked is not None:
        return picked
    amount = _amount(fields)
    if amount is None:
        return _ask_full_amount(conn, "UDHAAR_GOT", fields, "customer")
    body = {"customer": fields["customer"], "amount": amount}
    if fields.get("against_id"):
        body["against_id"] = fields["against_id"]
    return _from_ledger(conn, "UDHAAR_GOT", fields, entry_id, save_udhaar_got(conn, body))


def _run_purchase(conn, fields, entry_id) -> dict:
    if not fields.get("supplier"):
        return _plain_ask("PURCHASE", fields, "supplier", "Kis supplier se?")
    if not fields.get("item"):
        return _plain_ask("PURCHASE", fields, "item", "Kaunsa saaman?")
    if fields.get("qty") is None:
        return _plain_ask("PURCHASE", fields, "qty", f"Kitne {_short(fields['item'])}?")
    paid_now = fields.get("paid_now")
    bill = _bill(conn, fields, fields["item"])
    if paid_now is not None and bill is not None and float(paid_now) + 0.01 < float(bill):
        fields["paid"] = "baaki"
        fields["total"] = bill
        outcome = _save_purchase_row(conn, fields, entry_id)
        if outcome.get("status") != "saved":
            return outcome
        pay = save_supplier_payment(conn, {
            "supplier": fields["supplier"],
            "amount": paid_now,
            "against_id": outcome["rows"][0]["id"],
        })
        if pay.get("status") != "saved":
            return _from_ledger(conn, "SUPPLIER_PAYMENT", fields, entry_id, pay)
        _link_entry(conn, pay.get("table"), pay.get("id"), entry_id)
        rest = money(float(bill) - float(paid_now))
        reply = (
            f"{fields['supplier']} se {_say(fields['qty'])} {_short(fields['item'])}, "
            f"{_say(bill)} rupaye. {_say(paid_now)} diye, {_say(rest)} baaki."
        )
        outcome["rows"].append({
            "intent": "SUPPLIER_PAYMENT",
            "table": pay.get("table"),
            "id": pay.get("id"),
            "changes": pay.get("changes") or [],
        })
        outcome["reply"] = reply
        outcome["fields"] = fields
        return outcome
    if paid_now is not None and bill is not None and float(paid_now) > float(bill) + 0.01:
        asked = dict(fields)
        asked["paid_now"] = bill
        return _plain_ask(
            "PURCHASE", asked, "paid_now",
            f"Bill sirf ₹{_say(bill)} hai. ₹{_say(bill)} diye?",
            "confirm",
        )
    if paid_now is not None and bill is not None and float(paid_now) + 0.01 >= float(bill):
        fields["paid"] = "paid"
        fields["total"] = bill
    return _save_purchase_row(conn, fields, entry_id)


def _save_purchase_row(conn, fields, entry_id) -> dict:
    body = {
        "supplier": fields["supplier"],
        "item": fields["item"],
        "qty": fields["qty"],
    }
    if fields.get("paid") in ("paid", "baaki"):
        body["paid"] = fields["paid"]
    if fields.get("total") is not None:
        body["cost"] = fields["total"]
    elif fields.get("cp") is not None:
        body["cp"] = fields["cp"]
    elif fields.get("price") is not None:
        body["price"] = fields["price"]
    if fields.get("sp") is not None:
        body["sp"] = fields["sp"]
    _put_price_ok(body, fields)
    return _from_ledger(conn, "PURCHASE", fields, entry_id, save_purchase(conn, body))


def _run_payment(conn, fields, entry_id) -> dict:
    if not fields.get("supplier"):
        return _plain_ask("SUPPLIER_PAYMENT", fields, "supplier", "Kis supplier ko?")
    picked = _pick_entry(conn, "SUPPLIER_PAYMENT", fields, "supplier")
    if picked is not None:
        return picked
    amount = _amount(fields)
    if amount is None:
        return _ask_full_amount(conn, "SUPPLIER_PAYMENT", fields, "supplier")
    body = {"supplier": fields["supplier"], "amount": amount}
    against = fields.get("against_id")
    if against:
        body["against_id"] = against
    return _from_ledger(conn, "SUPPLIER_PAYMENT", fields, entry_id, save_supplier_payment(conn, body))


def _open_rows(conn, party_key, party_name, item_name=None) -> list:
    """Unpaid udhaar entries of a customer / unpaid purchases of a supplier, oldest first."""
    table = "customers" if party_key == "customer" else "suppliers"
    row = conn.execute(
        f"SELECT id FROM {table} WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))", (party_name,),
    ).fetchone()
    if row is None:
        return []
    if party_key == "customer":
        detail = customer_detail(conn, row["id"]) or {}
        rows = detail.get("rows") or []
    else:
        detail = supplier_detail(conn, row["id"]) or {}
        rows = detail.get("purchases") or []
    open_rows = [
        r for r in rows
        if float(r.get("baaki") or 0) > 0
        and (item_name is None or _exact(item_name, [r.get("item_name") or ""]))
    ]
    open_rows.sort(key=lambda r: (r.get("created_at") or "", r["id"]))
    return open_rows


def _row_label(row) -> str:
    when = ""
    created = str(row.get("created_at") or "")[:16]
    if created:
        try:
            stamp = datetime.strptime(created, "%Y-%m-%dT%H:%M")
            when = stamp.strftime("%d %b %I:%M %p").lstrip("0").replace(" 0", " ")
        except ValueError:
            when = created[:10]
    what = _short(row.get("item_name") or "")
    if row.get("qty"):
        what = f"{what} {_say(row.get('qty'))}".strip()
    parts = [p for p in (what, when, f"₹{_say(row.get('baaki'))} baaki") if p]
    return " · ".join(parts)

def _pick_entry(conn, intent, fields, party_key):
    """More than one unpaid row for this person (same or different items, same or different
    prices): ask which row the money is for, instead of picking one silently."""
    said = fields.pop("_said", None)
    if fields.get("against_id"):
        return None
    item = fields.get("against_item") or (fields.get("item") if party_key == "customer" else None)
    rows = _open_rows(conn, party_key, fields[party_key], item) if item else []
    if item and not rows:
        item = None  # named item has nothing pending: choose among all open rows
    if not item:
        rows = _open_rows(conn, party_key, fields[party_key])
    if not rows:
        return None
    if len(rows) == 1:
        fields["against_id"] = rows[0]["id"]
        return None
    choices = [
        {"id": r["id"], "label": _row_label(r), "baaki": r.get("baaki"),
         "item": r.get("item_name"), "qty": r.get("qty")}
        for r in rows
    ]
    if said:
        amount = _amount(fields)
        words = _digits(said)
        if amount is not None:
            words = re.sub(rf"(?<![\d.]){re.escape(_say(amount))}(?![\d.])", " ", words)
        found = _match_choice(words, choices)
        if found is not None:
            fields["against_id"] = found
            return None
    asked = _plain_ask(
        intent, fields, "against_id",
        f"{fields[party_key]} ke {len(rows)} hisaab baaki hain. Kaunsa?",
    )
    asked["choices"] = choices
    return asked


def _ask_full_amount(conn, intent, fields, party_key):
    """No amount said ("paise de diye"): offer the full amount still owed, and confirm."""
    name = fields[party_key]
    if fields.get("against_id"):
        rows = [r for r in _open_rows(conn, party_key, name) if r["id"] == fields["against_id"]]
        owed = money(sum(float(r.get("baaki") or 0) for r in rows))
        what = f"{name} ka {_short(rows[0].get('item_name') or '')} wala" if rows else name
    else:
        owed = money(sum(float(r.get("baaki") or 0) for r in _open_rows(conn, party_key, name)))
        what = f"{name} ka kul"
    if owed <= 0:
        return _plain_ask(intent, fields, "total", f"{name} ka koi baaki nahi hai.")
    asked = dict(fields)
    asked["total"] = owed
    return _plain_ask(
        intent, asked, "total",
        f"{what} ₹{_say(owed)} baaki hai. Poora {'mil gaya' if party_key == 'customer' else 'de diya'}?",
        "confirm",
    )


def _run_expense(conn, fields, entry_id) -> dict:
    amount = _amount(fields)
    if not fields.get("category"):
        return _plain_ask("EXPENSE", fields, "category", "Kis cheez ka kharcha?")
    if amount is None:
        return _plain_ask("EXPENSE", fields, "total", "Kitne rupaye?")
    category = _title(fields["category"])
    fields["category"] = category
    body = {"category": category, "amount": amount}
    return _from_ledger(conn, "EXPENSE", fields, entry_id, save_expense(conn, body))


def _run_stock(conn, fields, entry_id) -> dict:
    if not fields.get("item"):
        return _plain_ask("STOCK_ADD", fields, "item", "Kaunsa saaman?")
    existing = _exact(fields["item"], _names(conn, "items"))
    if existing:
        fields["item"] = existing
        return _add_to_existing(conn, fields, entry_id)
    if fields.get("qty") is None and fields.get("stock_to") is not None:
        fields["qty"] = fields["stock_to"]
    if fields.get("qty") is None:
        return _plain_ask("STOCK_ADD", fields, "qty", f"Kitna {_short(fields['item'])}?")
    body = {"name": fields["item"], "qty": fields["qty"]}
    if fields.get("cp") is not None:
        body["cp"] = fields["cp"]
    if fields.get("sp") is not None:
        body["sp"] = fields["sp"]
    if fields.get("low_alert") is not None:
        body["low_alert"] = fields["low_alert"]
    if fields.get("supplier"):
        body["supplier"] = fields["supplier"]
    _put_price_ok(body, fields)
    result = create_item(conn, body)
    if result.get("status") == "exists":
        fields["item"] = result.get("item") or fields["item"]
        return _add_to_existing(conn, fields, entry_id)
    if result.get("status") != "saved":
        return _from_ledger(conn, "STOCK_ADD", fields, entry_id, result)
    return {
        "status": "saved",
        "rows": [{
            "intent": "STOCK_ADD",
            "table": "items",
            "id": result["id"],
            "changes": [],
        }],
        "reply": _stock_reply(conn, result["id"], fields),
        "fields": fields,
    }


def _add_to_existing(conn, fields, entry_id) -> dict:
    """More of an item that is already in the list: raise its stock (no supplier needed)."""
    name = fields["item"]
    only_settings = fields.get("qty") is None and fields.get("stock_to") is None
    if only_settings and all(fields.get(key) is None for key in ("cp", "sp", "low_alert")):
        return _plain_ask("STOCK_ADD", fields, "qty", f"Kitna {_short(name)} aaya?")
    row = conn.execute(
        "SELECT id, qty, cp, sp FROM items WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))", (name,),
    ).fetchone()
    if row is None:
        return _plain_ask("STOCK_ADD", fields, "item", f"{name} list mein nahi hai.")
    before = float(row["qty"] or 0)
    if fields.get("stock_to") is not None:
        target = float(fields["stock_to"])
        lowered = _stock_going_down(fields, name, before, target)
        if lowered:
            return lowered
        body = {"qty": target}
    elif fields.get("qty") is not None:
        body = {"qty": before + float(fields["qty"])}
    else:
        body = {}
    if fields.get("cp") is not None:
        if fields.get("qty") is not None and fields.get("stock_to") is None:
            # More stock came in at this cost: average it with what is on the shelf.
            if not fields.get("price_ok"):
                problem = _guard_price_change(
                    name, row["cp"], row["sp"], new_cp=fields["cp"],
                    new_sp=fields.get("sp"), set_cp=True, set_sp=fields.get("sp") is not None,
                    incoming=True,
                )
                if problem:
                    return _from_ledger(conn, "STOCK_ADD", fields, entry_id, problem)
            body["cp"] = average_cost(before, row["cp"], fields["qty"], fields["cp"])
            body["price_ok"] = True
        else:
            body["cp"] = fields["cp"]
    if fields.get("sp") is not None:
        body["sp"] = fields["sp"]
    if fields.get("low_alert") is not None:
        body["low_alert"] = fields["low_alert"]
    _put_price_ok(body, fields)
    result = update_item(conn, row["id"], body)
    if result is None:
        return _plain_ask("STOCK_ADD", fields, "item", f"{name} list mein nahi hai.")
    if result.get("status") != "saved":
        return _from_ledger(conn, "STOCK_ADD", fields, entry_id, result)
    return {
        "status": "saved",
        "rows": [{
            "intent": "STOCK_ADD",
            "table": "items",
            "id": row["id"],
            "changes": result.get("changes") or [],
        }],
        "reply": _added_reply(name, before, body, result.get("changes") or []),
        "fields": fields,
    }


def _stock_going_down(fields, name, before, target):
    """Stock going DOWN by a correction is unusual: ask once before saving."""
    if target + 1e-9 >= before or fields.get("stock_ok"):
        return None
    asked = dict(fields)
    asked["stock_ok"] = True
    return _plain_ask(
        "STOCK_ADD", asked, "stock_to",
        f"{_short(name)} ka stock {_say(before)} se {_say(target)} karna hai?",
        "confirm",
    )


def _added_reply(name, before, body, changes) -> str:
    """Say everything that changed: stock, cost / selling price, stock alert."""
    parts = []
    if body.get("qty") is not None:
        parts.append(f"{_short(name)} stock {_say(before)} se {_say(body['qty'])} hua.")
    labels = {"cp": ("kharid daam", " rupaye"), "sp": ("bechne ka daam", " rupaye"), "low_alert": ("stock alert", "")}
    for change in changes:
        what = change.get("what")
        if what not in labels:
            continue
        label, unit = labels[what]
        if not parts:
            label = f"{_short(name)} ka {label}"
        else:
            label = label.capitalize()
        if change.get("from") in (None, "", "—"):
            parts.append(f"{label} {_say(change.get('to'))}{unit}.")
        else:
            parts.append(f"{label} {_say(change.get('from'))} se {_say(change.get('to'))}{unit}.")
    return " ".join(parts) or f"{_short(name)} mein kuch nahi badla."

def _run_price(conn, fields, entry_id) -> dict:
    if not fields.get("item"):
        return _plain_ask("PRICE_CHANGE", fields, "item", "Kaunsa saaman?")
    item_name = _exact(fields["item"], _names(conn, "items")) or fields["item"]
    fields["item"] = item_name
    if fields.get("stock_to") is not None or fields.get("low_alert") is not None:
        # Price with stock count / stock alert in one sentence: set them together.
        if fields.get("sp") is None and fields.get("price") is not None:
            fields["sp"] = fields.pop("price")
        return _add_to_existing(conn, fields, entry_id)
    cp = fields.get("cp")
    sp = fields.get("sp") if fields.get("sp") is not None else fields.get("price")
    if cp is None and sp is None:
        return _plain_ask("PRICE_CHANGE", fields, "price", f"{_short(item_name)} ka naya daam kitna?")
    row = conn.execute(
        "SELECT id FROM items WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
        (item_name,),
    ).fetchone()
    if row is None:
        return _plain_ask("PRICE_CHANGE", fields, "item", f"{item_name} list mein nahi hai.")
    body = {}
    if cp is not None:
        body["cp"] = cp
    if sp is not None:
        body["sp"] = sp
    if fields.get("low_alert") is not None:
        body["low_alert"] = fields["low_alert"]
    _put_price_ok(body, fields)
    result = update_item(conn, row["id"], body)
    if result is None:
        return _plain_ask("PRICE_CHANGE", fields, "item", f"{item_name} list mein nahi hai.")
    if result.get("status") != "saved":
        return _from_ledger(conn, "PRICE_CHANGE", fields, entry_id, result)
    if cp is not None and sp is None:
        reply = f"{_short(item_name)} ka naya kharid daam {_say(cp)} rupaye."
    elif sp is not None and cp is not None:
        reply = f"{_short(item_name)} ka naya daam {_say(sp)} rupaye, kharid {_say(cp)}."
    else:
        reply = f"{_short(item_name)} ka naya daam {_say(sp)} rupaye."
    return {
        "status": "saved",
        "rows": [{
            "intent": "PRICE_CHANGE",
            "table": "items",
            "id": row["id"],
            "changes": result.get("changes") or [],
        }],
        "reply": reply,
        "fields": fields,
    }


def _from_ledger(conn, intent, fields, entry_id, result) -> dict:
    status = result.get("status")
    if status == "saved":
        _link_entry(conn, result.get("table"), result.get("id"), entry_id)
        fields["item"] = fields.get("item") or result.get("item")
        return {
            "status": "saved",
            "rows": [{
                "intent": intent,
                "table": result.get("table"),
                "id": result.get("id"),
                "changes": result.get("changes") or [],
            }],
            "reply": _reply(conn, intent, fields, result),
            "fields": fields,
        }
    if status == "not_enough_stock":
        fields = dict(fields)
        fields["item"] = result.get("item") or fields.get("item")
        fields["available"] = result.get("available")
        return _plain_ask(intent, fields, "qty", result.get("question") or "Itna stock nahi hai.", status)
    if status == "too_many_returns":
        fields = dict(fields)
        fields["item"] = result.get("item") or fields.get("item")
        fields["allowed"] = result.get("allowed")
        return _plain_ask(intent, fields, "qty", result.get("question") or "Itna wapas nahi ho sakta.", status)
    if status == "check_price":
        fields = dict(fields)
        fields["item"] = result.get("item") or fields.get("item")
        fields["old"] = result.get("old")
        fields["new"] = result.get("new")
        fields["check_field"] = result.get("field")
        fields.pop("price_ok", None)
        ask_field = "cp" if result.get("field") == "cp" else "price"
        reply = result.get("message") or result.get("question") or "Sahi hai?"
        asked = _plain_ask(intent, fields, ask_field, reply, "check_price")
        asked["old"] = result.get("old")
        asked["new"] = result.get("new")
        asked["item"] = result.get("item")
        asked["field"] = result.get("field")
        asked["message"] = reply
        return asked
    if status == "exists":
        name = fields.get("item") or "Saaman"
        return _plain_ask("STOCK_ADD", fields, "confirm", f"{name} pehle se hai. Kharid mein jodna hai?")
    if status in ("ask", "unknown", "blocked"):
        field = result.get("field") or "item"
        if field in ("sp", "cp"):
            field = "price"
        reply = result.get("question") or "Dobara boliye?"
        fields = dict(fields)
        fields["prompt"] = reply
        return _plain_ask(intent, fields, field, reply)
    return {"status": "not_understood", "reply": NOT_UNDERSTOOD, "fields": fields}


def _plain_ask(intent, fields, field, reply, status="ask") -> dict:
    fields = dict(fields)
    return {
        "status": status,
        "reply": reply,
        "fields": fields,
        "context": {"field": field, "intent": intent},
    }


def _reply(conn, intent, fields, result) -> str:
    changes = result.get("changes") or []
    left = _stock_to(changes)
    if intent == "SALE":
        row = conn.execute("SELECT qty, amount, mode FROM sales WHERE id = ?", (result["id"],)).fetchone()
        return (
            f"{_say(row['qty'])} {_short(fields.get('item'))} becha, "
            f"{_say(row['amount'])} rupaye, {row['mode']}. "
            f"Stock mein {_say(left)} bache."
        )
    if intent == "UDHAAR_GAVE":
        row = conn.execute("SELECT qty, amount FROM udhaar WHERE id = ?", (result["id"],)).fetchone()
        balance = _customer_balance(conn, fields.get("customer"))
        return (
            f"{fields.get('customer')} ko {_say(row['qty'])} {_short(fields.get('item'))} udhaar, "
            f"{_say(row['amount'])} rupaye. Kul baaki {_say(balance)}."
        )
    if intent == "UDHAAR_GOT":
        row = conn.execute("SELECT amount FROM udhaar WHERE id = ?", (result["id"],)).fetchone()
        balance = _customer_balance(conn, fields.get("customer"))
        extra = _pura_line(changes)
        return f"{fields.get('customer')} se {_say(row['amount'])} mile. {extra}Baaki {_say(balance)}."
    if intent == "PURCHASE":
        row = conn.execute("SELECT qty, cost, paid FROM purchases WHERE id = ?", (result["id"],)).fetchone()
        dues = _supplier_dues(conn, fields.get("supplier"))
        name = fields.get("supplier")
        return (
            f"{name} se {_say(row['qty'])} {_short(fields.get('item'))}, "
            f"{_say(row['cost'])} rupaye, {row['paid']}. "
            f"{name} ko kul {_say(dues)} dena hai."
        )
    if intent == "SUPPLIER_PAYMENT":
        row = conn.execute(
            "SELECT amount FROM supplier_payments WHERE id = ?", (result["id"],),
        ).fetchone()
        dues = _supplier_dues(conn, fields.get("supplier"))
        return f"{fields.get('supplier')} ko {_say(row['amount'])} diye. Baaki {_say(dues)}."
    if intent == "RETURN":
        row = conn.execute("SELECT qty, amount FROM returns WHERE id = ?", (result["id"],)).fetchone()
        if fields.get("customer") and result.get("message"):
            return f"{result['message']} Stock {_say(left)} hua."
        return (
            f"{_say(row['qty'])} {_short(fields.get('item'))} wapas aaya, "
            f"₹{_say(row['amount'])} wapas diye. Stock {_say(left)} hua."
        )
    row = conn.execute(
        "SELECT category, amount FROM expenses WHERE id = ?", (result["id"],),
    ).fetchone()
    return f"{row['category']} ka {_say(row['amount'])} rupaye kharcha likh liya."


def _stock_reply(conn, item_id, fields) -> str:
    row = conn.execute(
        "SELECT name, qty, cp, sp, supplier_id FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()
    supplier = None
    if row["supplier_id"]:
        found = conn.execute(
            "SELECT name FROM suppliers WHERE id = ?", (row["supplier_id"],),
        ).fetchone()
        supplier = None if found is None else found["name"]
    bits = [f"{_short(row['name'])} stock mein jod diya: {_say(row['qty'])}"]
    if row["cp"] is not None:
        bits.append(f"kharid {_say(row['cp'])}")
    if row["sp"] is not None:
        bits.append(f"bechne ka {_say(row['sp'])}")
    if supplier:
        bits.append(f"supplier {supplier}")
    if len(bits) == 1:
        return bits[0] + "."
    return bits[0] + ", " + ", ".join(bits[1:]) + "."


def _sentence(entry) -> str:
    intent = entry["intent"]
    fields = entry["fields"]
    item = fields.get("item") or ""
    qty = _say(fields.get("qty")) if fields.get("qty") is not None else ""
    customer = fields.get("customer") or ""
    supplier = fields.get("supplier") or ""
    amount = _amount(fields)
    if intent == "SALE":
        return f"{qty} {item} bechna, {fields.get('mode') or 'cash'}".strip()
    if intent == "RETURN":
        return f"{qty} {item} wapas".strip()
    if intent == "UDHAAR_GAVE":
        return f"{customer} ko {qty} {item} udhaar".strip()
    if intent == "UDHAAR_GOT":
        return f"{customer} se {_say(amount)} rupaye mile".strip()
    if intent == "PURCHASE":
        text = f"{supplier} se {qty} {item} kharid".strip()
        if fields.get("paid_now") is not None:
            text += f", {_say(fields['paid_now'])} diye"
        elif fields.get("paid"):
            text += f", {fields['paid']}"
        return text
    if intent == "SUPPLIER_PAYMENT":
        return f"{supplier} ko {_say(amount)} rupaye".strip()
    if intent == "EXPENSE":
        return f"{fields.get('category') or 'kharcha'} {_say(amount)} rupaye".strip()
    if intent == "STOCK_ADD":
        said = f"{item} stock mein {qty}"
        if fields.get("cp") is not None:
            said += f", kharid daam {_say(fields['cp'])}"
        if fields.get("sp") is not None:
            said += f", bechne ka daam {_say(fields['sp'])}"
        return said.strip()
    if intent == "PRICE_CHANGE":
        price = fields.get("sp")
        if price is None:
            price = fields.get("price")
        if price is None:
            price = fields.get("cp")
        return f"{item} ka naya daam {_say(price)}".strip()
    return intent


def _fallback_question(field, entry) -> str:
    item = entry["fields"].get("item") or "saaman"
    if field == "qty":
        return f"Kitne {item}?"
    if field == "item":
        return "Kaunsa saaman?"
    if field == "customer":
        return "Kiska naam?"
    if field == "supplier":
        return "Kis supplier ko diye?" if entry.get("intent") == "SUPPLIER_PAYMENT" else "Kis supplier se?"
    if field in ("total", "amount", "paid_now"):
        return "Kitne rupaye?"
    if field == "paid":
        return "Paise de diye ya baaki?"
    if field == "price":
        return f"{item} ka daam kitna?"
    if field == "category":
        return "Kis cheez ka kharcha?"
    return "Dobara boliye?"


def _bill(conn, fields, item_name):
    if fields.get("total") is not None:
        return float(fields["total"])
    qty = fields.get("qty")
    unit = fields.get("cp") if fields.get("cp") is not None else fields.get("price")
    if unit is None and item_name:
        row = conn.execute(
            "SELECT cp FROM items WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
            (item_name,),
        ).fetchone()
        if row is not None and row["cp"] is not None and float(row["cp"]) > 0:
            unit = float(row["cp"])
    if qty is None or unit is None:
        return None
    return float(money(float(qty) * float(unit)))


def _pending_udhaar(conn, customer_name, item_name):
    if not customer_name or not item_name:
        return None
    row = conn.execute(
        "SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
        (customer_name,),
    ).fetchone()
    if row is None:
        return None
    detail = customer_detail(conn, row["id"])
    if not detail:
        return None
    pending = [
        item for item in detail["rows"]
        if item.get("item_name") == item_name and float(item.get("baaki") or 0) > 0
    ]
    if not pending:
        return None
    pending.sort(key=lambda item: (item.get("created_at") or "", item["id"]))
    return pending[0]["id"]


def _pending_purchase(conn, supplier_name, item_name):
    if not supplier_name or not item_name:
        return None
    row = conn.execute(
        "SELECT id FROM suppliers WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
        (supplier_name,),
    ).fetchone()
    if row is None:
        return None
    detail = supplier_detail(conn, row["id"])
    if not detail:
        return None
    pending = [
        item for item in detail["purchases"]
        if item.get("item_name") == item_name and float(item.get("baaki") or 0) > 0
    ]
    if not pending:
        return None
    pending.sort(key=lambda item: (item.get("created_at") or "", item["id"]))
    return pending[0]["id"]


def _customer_balance(conn, name) -> float:
    row = conn.execute(
        "SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
        (name or "",),
    ).fetchone()
    if row is None:
        return 0
    detail = customer_detail(conn, row["id"])
    balance = detail["balance"] if detail else 0
    return balance if balance and balance > 0 else 0


def _supplier_dues(conn, name) -> float:
    row = conn.execute(
        "SELECT id FROM suppliers WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
        (name or "",),
    ).fetchone()
    if row is None:
        return 0
    detail = supplier_detail(conn, row["id"])
    dues = detail["dues"] if detail else 0
    return dues if dues and dues > 0 else 0


def _pura_line(changes) -> str:
    parts = []
    for change in changes:
        if change.get("to") != "pura":
            continue
        label = str(change.get("name") or "Saaman").split("(")[0].strip()
        parts.append(f"{_short(label)} pura mila.")
    return (" ".join(parts) + " ") if parts else ""


def _stock_to(changes):
    for change in changes:
        if change.get("what") == "stock":
            return change.get("to")
    return 0


def _link_entry(conn, table, row_id, entry_id) -> None:
    if not entry_id or not row_id or table not in LEDGER_TABLES:
        return
    conn.execute(f"UPDATE {table} SET entry_id = ? WHERE id = ?", (entry_id, row_id))


def _amount(fields):
    for key in ("amount", "total", "paid_now"):
        if fields.get(key) is not None:
            return fields[key]
    return None


def _ai_not_ready(state: str) -> dict:
    if state == "downloading":
        return {"status": "ai_not_ready", "reply": DOWNLOADING}
    if state == "loading":
        return {"status": "ai_not_ready", "reply": LOADING}
    return {"status": "ai_not_ready", "reply": NOT_RUNNING}


def _get_json(url, timeout=3):
    try:
        request = Request(url, method="GET")
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def _model_in_memory(model=None) -> bool:
    payload = _get_json(_local_url() + "/api/ps")
    if not isinstance(payload, dict):
        return False
    return _model_listed(payload, model or _local_model())


def _yes_no(text: str):
    cleaned = _digits(text).strip().lower()
    cleaned = re.sub(r"[.!?।,]+", "", cleaned)
    words = cleaned.split()
    if len(words) > 1 and len(set(words)) == 1:
        words = words[:1]
    cleaned = " ".join(words)
    if cleaned in YES_WORDS:
        return "yes"
    if cleaned in NO_WORDS:
        return "no"
    return None


def _can_accept(value) -> bool:
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def _digits(text) -> str:
    return str(text or "").translate(_DIGITS)


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _digits(value).strip().replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _confidence(value) -> float:
    number = _number(value)
    if number is None or number < 0 or number > 1:
        return 0.0
    return number


def _exact(value, names):
    if value is None:
        return None
    wanted = " ".join(str(value).strip().casefold().split())
    if not wanted:
        return None
    for name in names:
        if " ".join(str(name).strip().casefold().split()) == wanted:
            return name
    return None


def _names(conn, table) -> list:
    if table not in {"items", "customers", "suppliers"}:
        return []
    return [row["name"] for row in conn.execute(f"SELECT name FROM {table} ORDER BY id")]


def _entry_id(conn, value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    row = conn.execute("SELECT id FROM entries WHERE id = ?", (number,)).fetchone()
    return None if row is None else number


def _known_engine(context) -> str:
    name = context.get("engine") if isinstance(context, dict) else None
    if name in ("free", "local"):
        return name
    if isinstance(name, str) and name.startswith("ovh:"):
        return name
    return "free"


def _parse_json(text: str):
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned[: cleaned.rfind("```")]
        cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            return json.loads(cleaned[start:end + 1])
        raise


def _model_listed(payload, model: str) -> bool:
    if not model or not isinstance(payload, dict):
        return False
    for row in payload.get("models") or []:
        if not isinstance(row, dict):
            continue
        for key in ("name", "model"):
            name = str(row.get(key) or "")
            if name == model or name.startswith(model + ":"):
                return True
    return False


def _short(name) -> str:
    if not name:
        return "Saaman"
    base = str(name).split("(")[0].strip() or str(name).strip()
    return base[:1].upper() + base[1:]


def _title(text) -> str:
    return " ".join(part[:1].upper() + part[1:] for part in str(text).split() if part)


def _say(value) -> str:
    if value is None:
        return "0"
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}"


def _free_url() -> str:
    return os.environ.get("FREE_AI_URL", "").strip() or "https://text.pollinations.ai/openai"


def _free_model() -> str:
    return os.environ.get("FREE_AI_MODEL", "").strip() or "openai"


def _ovh_url() -> str:
    return os.environ.get("OVH_AI_URL", "").strip().rstrip("/") or _OVH_DEFAULT


def _clean_alternatives(raw) -> list:
    found = []
    if not isinstance(raw, list):
        return found
    for item in raw:
        if isinstance(item, str):
            text = _digits(item).strip()
            confidence = None
        elif isinstance(item, dict):
            text = _digits(item.get("text") or "").strip()
            confidence = _number(item.get("confidence"))
        else:
            continue
        if not text or _has_phone(text):
            continue
        if confidence is None or confidence < 0 or confidence > 1:
            confidence = None
        found.append({"text": text, "confidence": confidence})
        if len(found) >= 5:
            break
    return found


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "panch": 5, "paanch": 5,
    "chhe": 6, "chhah": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "barah": 12, "bees": 20, "tees": 30, "chalis": 40, "pachas": 50,
    "sau": 100,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12,
    "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "सौ": 100,
}


def _guess_numbers(text) -> list:
    cleaned = _PHONE.sub(" ", _digits(text).casefold())
    tokens = re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+", cleaned, flags=re.UNICODE)
    numbers = []
    for token in tokens:
        if re.fullmatch(r"\d+(?:\.\d+)?", token):
            numbers.append(float(token))
        elif token in _NUMBER_WORDS:
            numbers.append(float(_NUMBER_WORDS[token]))
    return numbers


def _number_votes(alternatives) -> list:
    votes = []
    for alt in alternatives or []:
        numbers = _guess_numbers(alt.get("text") or "")
        if numbers:
            votes.append(numbers)
    return votes


def _dispute(alternatives):
    """Return (agreed counts, option values) when the guesses' numbers differ.
    Only a real digit conflict counts (same number of numbers, different values,
    e.g. "2 maggi" vs "10 maggi"). When the guesses hold a different count of numbers,
    one of them has the number as a word (or a word like "kar do" looks like a number);
    the AI reads that from the sentence, so there is nothing to ask."""
    votes = _number_votes(alternatives)
    if len(votes) < 2 or all(vote == votes[0] for vote in votes[1:]):
        return None
    if any(len(vote) != len(votes[0]) for vote in votes[1:]):
        return None
    same_values = all(sorted(vote) == sorted(votes[0]) for vote in votes[1:])
    counts = {}
    for number in {value for vote in votes for value in vote}:
        counts[number] = 0 if same_values else min(vote.count(number) for vote in votes)
    options = []
    seen = set()
    for vote in votes:
        tally = {}
        for number in vote:
            tally[number] = tally.get(number, 0) + 1
        for number, count in tally.items():
            if count > counts.get(number, 0) and number not in seen:
                seen.add(number)
                options.append(number)
    return counts, options


def _hold_disputed(parsed, alternatives):
    found = _dispute(alternatives)
    if not found:
        return parsed
    counts, options = found
    pool = dict(counts)
    missing = list(parsed.get("missing") or [])
    asked = False
    for entry in parsed.get("entries") or []:
        fields = entry.get("fields") or {}
        for key in NUMBER_KEYS:
            if fields.get(key) is None:
                continue
            value = _number(fields.get(key))
            if value is None:
                continue
            if _take_agreed(pool, value):
                continue
            if not any(abs(float(option) - value) < 1e-6 for option in options):
                # The AI did not pick one of the conflicting digits (e.g. it read a
                # number word like "das" in the main transcript): keep its value.
                continue
            fields.pop(key, None)
            if not asked:
                missing.insert(0, {
                    "field": key if key != "amount" else "total",
                    "question": _dispute_question(entry, key, options),
                })
                asked = True
    if asked:
        parsed["missing"] = missing
    return parsed


def _take_agreed(pool, value) -> bool:
    for key, count in pool.items():
        if count > 0 and abs(key - value) < 1e-6:
            pool[key] = count - 1
            return True
    return False


def _dispute_question(entry, key, options) -> str:
    fields = entry.get("fields") or {}
    item = fields.get("item") or fields.get("category") or ""
    name = _short(item) if item else ""
    choice = _option_text(options)
    if key == "qty":
        if name and choice:
            return f"Kitne {name}? {choice}?"
        if name:
            return f"Kitne {name}?"
        return f"Kitne? {choice}?" if choice else "Kitne?"
    if key == "stock_to":
        lead = f"{name} ka stock kitna karna hai?" if name else "Stock kitna karna hai?"
        return f"{lead} {choice}?" if choice else lead
    if key == "low_alert":
        lead = f"{name} ka stock alert kitna?" if name else "Stock alert kitna?"
        return f"{lead} {choice}?" if choice else lead
    if name and choice:
        return f"Kitne rupaye, {name}? {choice}?"
    if choice:
        return f"Kaunsa number? {choice}?"
    return "Kaunsa number?"


def _option_text(values) -> str:
    labels = []
    for value in values:
        number = float(value)
        labels.append(str(int(number)) if number.is_integer() else str(number))
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        return labels[0] + " ya " + labels[1]
    return ", ".join(labels[:-1]) + " ya " + labels[-1]


def _focus_text(text, context, alternatives=None) -> str:
    parts = [text or ""]
    for alt in alternatives or []:
        parts.append(str(alt.get("text") or ""))
    if isinstance(context, dict):
        parts.append(str(context.get("question") or ""))
        known = context.get("entries") or context.get("fields") or ""
        parts.append(json.dumps(known, ensure_ascii=False))
    return " ".join(parts)


def _closest(names, focus: str, limit: int) -> list:
    words = re.findall(r"[^\W\d_]{2,}", focus or "", flags=re.UNICODE)
    if not names:
        return []
    if not words:
        return list(names)[:limit]
    folded_words = [word.casefold() for word in words]
    scored = []
    for name in names:
        tokens = re.findall(r"[^\W\d_]{2,}", str(name), flags=re.UNICODE) or [str(name)]
        best = 0.0
        whole = str(name).casefold()
        for word in folded_words:
            if word in whole:
                best = 1.0
                break
            for token in tokens:
                best = max(best, difflib.SequenceMatcher(None, word, token.casefold()).ratio())
        scored.append((best, str(name)))
    scored.sort(key=lambda item: (-item[0], item[1].casefold()))
    return [name for _score, name in scored[:limit]]


def _has_phone(value) -> bool:
    return bool(_PHONE.search(str(value or "")))


def _without_phones(value):
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if "phone" in str(key).casefold():
                continue
            cleaned[key] = _without_phones(item)
        return cleaned
    if isinstance(value, list):
        return [_without_phones(item) for item in value]
    if isinstance(value, str) and _has_phone(value):
        return ""
    return value


def _local_model() -> str:
    return os.environ.get("LOCAL_MODEL", "").strip() or "qwen3:1.7b"


def _local_url() -> str:
    return os.environ.get("LOCAL_AI_URL", "").strip().rstrip("/") or "http://ollama:11434"


def _ovh_refresh_loop() -> None:
    global _ovh_models, _ovh_off, _ovh_checked
    while True:
        try:
            _refresh_ovh_models()
        except Exception as error:
            print(f"ovh off: {type(error).__name__}", flush=True)
            with _ovh_gate:
                _ovh_models = []
                _ovh_off = type(error).__name__
                _ovh_checked = time.monotonic()
        time.sleep(_OVH_REFRESH)


threading.Thread(target=_ovh_refresh_loop, name="ovh-models", daemon=True).start()
