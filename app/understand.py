"""Turn a spoken or typed line into ledger saves. Rules first, OpenAI if a key is set."""

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.calc import customer_detail, money, supplier_detail
from app.ledger import (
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
    "STOCK_ADD", "PRICE_CHANGE", "PURCHASE", "UDHAAR_GOT", "UDHAAR_GAVE",
    "SUPPLIER_PAYMENT", "RETURN", "EXPENSE", "SALE",
}
INTENT_ALIAS = {
    "UDHAAR GAVE": "UDHAAR_GAVE",
    "UDHAAR GOT": "UDHAAR_GOT",
    "SUPPLIER PAYMENT": "SUPPLIER_PAYMENT",
}
NOT_UNDERSTOOD = (
    "Samajh nahi aaya. Aise boliye: '4 Doodh beche' ya 'Gupta ji ko 2 Atta udhaar'"
)
CANCELLED = "Theek hai, kuch nahi likha."
QTY_INTENTS = {"SALE", "PURCHASE", "RETURN", "UDHAAR_GAVE", "STOCK_ADD"}
MONEY_INTENTS = {"UDHAAR_GOT", "SUPPLIER_PAYMENT", "EXPENSE"}
LEDGER_TABLES = {
    "sales", "udhaar", "purchases", "supplier_payments", "expenses", "returns",
}

DEV_WORDS = {
    "दूध": "doodh", "आटा": "aata", "चीनी": "cheeni", "बेचे": "beche", "बेचा": "becha",
    "बेची": "bechi", "बेच": "bech", "बिका": "bika", "बिकी": "biki", "उधार": "udhaar",
    "उधर": "udhar", "रुपये": "rupaye", "रुपए": "rupaye", "रुपया": "rupaya",
    "सप्लायर": "supplier", "स्टॉक": "stock", "जोड़ो": "jodo",
    "दाम": "daam", "कंपनी": "company", "कम्पनी": "company", "नया": "naya",
    "सामान": "saaman", "और": "aur", "फिर": "phir", "उसके": "uske",
    "एक": "ek", "दो": "do", "तीन": "teen", "चार": "char", "पाँच": "paanch",
    "पांच": "paanch", "छह": "chhe", "सात": "saat", "आठ": "aath", "नौ": "nau",
    "दस": "das", "बीस": "bees", "पच्चीस": "pachees", "तीस": "tees", "चालीस": "chalis",
    "पचास": "pachas", "साठ": "saath", "सत्तर": "sattar", "अस्सी": "assi", "नब्बे": "nabbe",
    "सौ": "sau", "हजार": "hazaar", "हज़ार": "hazaar", "डेढ़": "dedh", "ढाई": "dhai",
    "आधा": "aadha", "लिए": "liye", "लिया": "liya", "खरीदा": "kharida", "खरीदे": "kharide",
    "खरीदी": "kharidi", "मंगाए": "mangaye", "मंगवाए": "mangaye", "आए": "aaye",
    "आया": "aaya", "दिए": "diye", "दिया": "diya", "वापस": "wapas", "वापिस": "wapas",
    "जमा": "jama", "किए": "kiye", "किया": "kiya", "खर्च": "kharch", "खर्चा": "kharcha",
    "किराया": "kiraya", "भाड़ा": "bhada", "बिल": "bill", "नहीं": "nahi", "नही": "nahi",
    "हाँ": "haan", "हां": "haan", "से": "se", "को": "ko", "ने": "ne", "का": "ka",
    "की": "ki", "के": "ke", "पे": "pe", "में": "mein", "बाकी": "baaki", "बाद": "baad",
}
VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऋ": "ri", "ऑ": "o",
}
MATRA = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri",
}
CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "f", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ळ": "l", "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}
ONES = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4,
    "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "chhah": 6,
    "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "gyara": 11, "barah": 12, "bara": 12, "terah": 13,
    "chaudah": 14, "pandrah": 15, "pandra": 15, "solah": 16, "satrah": 17,
    "atharah": 18, "unnees": 19, "unnis": 19, "bees": 20, "pachees": 25,
    "pachchees": 25, "tees": 30, "chalis": 40, "pachas": 50, "pachaas": 50,
    "saath": 60, "sath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
FRAC = {"dedh": 1.5, "dhai": 2.5, "aadha": 0.5, "adha": 0.5, "half": 0.5}
SCALES = {"sau": 100, "hazaar": 1000, "hazar": 1000}
ALIASES = {
    "cheeni": "chini", "chini": "chini", "sugar": "chini",
    "aata": "atta", "aataa": "atta", "atta": "atta",
    "biskut": "biscuit", "biscuit": "biscuit",
}
PURCHASE_VERBS = {
    "liye", "liya", "kharide", "kharida", "kharidi", "kharid",
    "mangaye", "mangaya", "mangayi", "mangwaye", "mangwaya",
}
ARRIVED = {"aaye", "aaya", "aayi"}
SALE_VERBS = {"beche", "becha", "bechi", "bech", "bika", "biki", "sold"}
GOT_VERBS = {"diye", "diya", "jama"}
CP_WORDS = {"kharid", "kharida", "kharidi", "khareed", "cost", "cp", "lagat"}
SP_WORDS = {"bech", "bechne", "bechenge", "sp", "selling", "mrp", "rate", "daam"}
UNIT_WORDS = {"piece", "packet", "pkt", "kilo", "kg", "dabba", "bori", "darjan", "litre", "liter"}
MONEY_WORDS = {"rupaye", "rupaya", "rupee", "rupees", "rs", "kul", "total"}
EXPENSE_STRONG = {"kharcha", "kharch", "bhada", "kiraya", "bill"}
EXPENSE_WEAK = {"auto", "chai", "bijli"}
UPI_WORDS = {"upi", "online", "gpay", "phonepe", "paytm", "googlepay"}
CANCEL_WORDS = {"nahi", "nahin", "cancel"}
HAAN_WORDS = {"haan", "han", "ha", "yes", "haanji"}
MARKERS = {"se", "ko", "ne"}
SKIP = {
    "se", "ko", "ne", "ka", "ki", "ke", "mein", "me", "mai", "pe", "par", "per",
    "aur", "ya", "hai", "hain", "ho", "tha", "thi", "the", "gaya", "gaye", "gayi",
    "rupaye", "rupaya", "rupee", "rupees", "rs", "wala", "wale", "wali",
    "ji", "bhai", "bhaiya", "didi", "sahab", "sahib", "paise", "paisa",
    "baaki", "baqi", "paid", "cash", "udhaar", "udhar", "payment", "return",
    "wapas", "vapas", "online", "gpay", "phonepe", "paytm", "googlepay", "upi",
    "baad", "uske", "haan", "han", "nahi", "nahin", "cancel", "jama", "bill",
    "kharcha", "kharch", "bhada", "kiraya", "de", "kiye", "kiya", "kardo", "karo",
    "kar", "ab", "hisaab", "alert", "minimum", "kam", "hone", "lagat", "cost",
    "kul", "total", "supplier", "company", "stock", "naya", "saaman", "jodo",
    "jodiye", "add", "daalo", "daal", "bechne", "bechenge", "selling", "mrp",
    "rate", "daam", "khareed", "cp", "sp", "phir",
} | PURCHASE_VERBS | ARRIVED | SALE_VERBS | GOT_VERBS | UNIT_WORDS
FIELD_KEYS = (
    "item", "qty", "unit_price", "total", "amount", "customer", "supplier",
    "paid", "mode", "category", "against_id", "available", "allowed", "options", "prompt",
    "cp", "sp", "price_slot", "paid_now", "low_alert", "unit", "item_words",
)
SIZE_WORDS = {"kg", "g", "gm", "ml", "l", "ltr", "litre", "liter", "pack", "pkt"}


def _can_accept(value) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def understand(conn, body) -> dict:
    body = body if isinstance(body, dict) else {}
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        return _not_understood()
    entry_id = _entry_id(conn, body.get("entry_id"))
    context = body.get("context") if isinstance(body.get("context"), dict) else None
    if context and context.get("intent"):
        return _continue(conn, text, context, entry_id)
    tab = body.get("tab") if isinstance(body.get("tab"), str) else ""
    tab = tab.strip().lower()
    if tab not in TABS:
        tab = ""
    if os.environ.get("OPENAI_API_KEY", "").strip():
        clauses = _openai_clauses(conn, text, tab)
        if clauses:
            return _execute(conn, clauses, entry_id)
    return _execute(conn, _rules_clauses(conn, text, tab), entry_id)


def _continue(conn, text, context, entry_id) -> dict:
    tokens = _prepare(text)
    words = [token for token in tokens if isinstance(token, str)]
    if words and all(word in CANCEL_WORDS for word in words):
        return {"status": "cancelled", "reply": CANCELLED}
    clauses = _clauses_from(context)
    index = context.get("index") or 0
    if not isinstance(index, int) or index < 0 or index >= len(clauses):
        index = 0
    clause = clauses[index]
    fields = _clean_fields(context.get("fields")) or clause["fields"]
    field = context.get("field") or ""
    if words and any(word in HAAN_WORDS for word in words) and fields.get("available") is not None:
        fields["qty"] = fields["available"]
        fields.pop("available", None)
        fields.pop("options", None)
    elif words and any(word in HAAN_WORDS for word in words) and _can_accept(fields.get("allowed")):
        fields["qty"] = fields["allowed"]
        fields.pop("allowed", None)
        fields.pop("options", None)
    elif words and any(word in HAAN_WORDS for word in words) and field == "confirm":
        clause["intent"] = "PURCHASE"
    else:
        merged = _merge_answer(tokens, field, fields, conn)
        if merged is None:
            return _ask(
                clause["intent"], fields, field or "item",
                fields.get("prompt") or "Dobara boliye?", clauses, index,
            )
        fields = merged
    clause["fields"] = fields
    clause["intent"] = _intent_name(clause.get("intent"))
    return _execute(conn, clauses, entry_id)


def _execute(conn, clauses, entry_id) -> dict:
    saved = []
    replies = []
    for index, clause in enumerate(clauses):
        intent = _intent_name(clause.get("intent"))
        if intent not in INTENTS:
            return _not_understood()
        clause["intent"] = intent
        outcome = _run(conn, intent, clause.get("fields") or {}, entry_id)
        if outcome.get("status") != "saved":
            return _attach(outcome, clauses, index)
        saved.extend(outcome.get("rows") or [])
        if outcome.get("reply"):
            replies.append(outcome["reply"])
        clause["fields"] = outcome.get("fields") or clause.get("fields") or {}
    if not saved:
        return _not_understood()
    return {"status": "saved", "entries": saved, "reply": " ".join(replies)}


def _rules_clauses(conn, text, tab) -> list:
    cleaned = _normalise(text)
    parts = _split_parts(cleaned)
    items = _names(conn, "items")
    suppliers = _names(conn, "suppliers")
    if len(parts) > 1 and all(_qualifies(part, items, suppliers) for part in parts):
        own = [_keyword(_prepare(part), suppliers) for part in parts]
        shared = next((intent for intent in own if intent), None)
        clauses = []
        for part, intent in zip(parts, own):
            forced = intent or shared
            clauses.append(_parse(conn, part, forced, "" if forced else tab))
        _carry(clauses)
        return clauses
    return [_parse(conn, cleaned, None, tab)]


def _parse(conn, text, forced, tab) -> dict:
    tokens = _prepare(text) if isinstance(text, str) else text
    if isinstance(text, str):
        tokens = _prepare(text)
    customers = _names(conn, "customers")
    suppliers = _names(conn, "suppliers")
    items = _names(conn, "items")
    intent = forced or _keyword(tokens, suppliers)
    roles = _tag_numbers(tokens, intent, items)
    fields = _entities(tokens, intent, customers, suppliers, items, tab)
    _apply_roles(tokens, roles, fields)
    if intent is None:
        intent = _tab_intent(tab, fields, tokens, items)
        if intent == "PURCHASE":
            _retag_paid(tokens, roles, fields)
            _apply_roles(tokens, roles, fields)
        _apply_leftovers(tokens, roles, fields, intent)
    else:
        _apply_leftovers(tokens, roles, fields, intent)
    if intent == "PURCHASE":
        _retag_paid(tokens, roles, fields)
        paid = _detect_paid(tokens)
        if paid and "paid_now" not in fields:
            fields["paid"] = paid
    if intent == "SALE":
        fields["mode"] = _detect_mode(tokens)
    if intent == "EXPENSE" and "category" not in fields:
        category = _category(tokens)
        if category:
            fields["category"] = category
    if intent == "PRICE_CHANGE" and "sp" not in fields and "cp" not in fields:
        leftover = _leftover_numbers(tokens, roles)
        if leftover:
            if any(token in CP_WORDS for token in tokens if isinstance(token, str)):
                fields["cp"] = leftover[0]
            else:
                fields["sp"] = leftover[0]
    unit = next((token for token in tokens if token in UNIT_WORDS), None)
    if unit:
        fields["unit"] = unit
    return {"intent": intent, "fields": fields}


def _run(conn, intent, fields, entry_id) -> dict:
    if fields.get("ask_party") and fields.get("options"):
        return _ask(intent, fields, fields["ask_party"], _which(fields["options"]))
    fields = _clean_fields(fields)
    if intent == "SALE":
        return _run_move(conn, intent, fields, entry_id, save_sale, _sale_body, False)
    if intent == "RETURN":
        return _run_move(conn, intent, fields, entry_id, save_return, _return_body, False)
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
    return _not_understood()


def _run_move(conn, intent, fields, entry_id, save, body_for, allow_new) -> dict:
    items = _names(conn, "items")
    item, problem = _resolve_item(fields, items, allow_new, intent)
    if problem:
        return problem
    if fields.get("qty") is None:
        return _ask(intent, fields, "qty", f"Kitne {_short(item)}?")
    return _from_ledger(conn, intent, fields, entry_id, save(conn, body_for(fields, item)))


def _sale_body(fields, item) -> dict:
    body = {"item": item, "qty": fields["qty"], "mode": fields.get("mode") or "cash"}
    _put_price(body, fields)
    return body


def _return_body(fields, item) -> dict:
    body = {"item": item, "qty": fields["qty"]}
    _put_price(body, fields)
    return body


def _put_price(body, fields) -> None:
    if fields.get("cp"):
        body["cp"] = fields["cp"]
    price = fields.get("unit_price")
    if price is None and fields.get("sp"):
        price = fields["sp"]
    if price is None and fields.get("total") and fields.get("qty"):
        price = money(float(fields["total"]) / float(fields["qty"]))
    if price is not None:
        body["price"] = price


def _run_gave(conn, fields, entry_id) -> dict:
    if not fields.get("customer"):
        return _ask("UDHAAR_GAVE", fields, "customer", "Kiska udhaar?")
    items = _names(conn, "items")
    item, problem = _resolve_item(fields, items, False, "UDHAAR_GAVE")
    if problem:
        return problem
    if fields.get("qty") is None:
        return _ask("UDHAAR_GAVE", fields, "qty", f"Kitne {_short(item)}?")
    body = {"customer": fields["customer"], "item": item, "qty": fields["qty"]}
    _put_price(body, fields)
    return _from_ledger(conn, "UDHAAR_GAVE", fields, entry_id, save_udhaar_gave(conn, body))


def _run_got(conn, fields, entry_id) -> dict:
    if not fields.get("customer"):
        return _ask("UDHAAR_GOT", fields, "customer", "Kiska udhaar?")
    if fields.get("amount") is None:
        return _ask("UDHAAR_GOT", fields, "amount", "Kitne rupaye?")
    items = _names(conn, "items")
    if fields.get("item_words") and not fields.get("item"):
        item, problem = _resolve_item(fields, items, False, "UDHAAR_GOT")
        if problem:
            return problem
    body = {"customer": fields["customer"], "amount": fields["amount"]}
    against = fields.get("against_id")
    if not against and fields.get("item"):
        against = _pending_udhaar(conn, fields["customer"], fields["item"])
    if against:
        body["against_id"] = against
        fields["against_id"] = against
    return _from_ledger(conn, "UDHAAR_GOT", fields, entry_id, save_udhaar_got(conn, body))


def _run_purchase(conn, fields, entry_id) -> dict:
    if not fields.get("supplier"):
        return _ask("PURCHASE", fields, "supplier", "Kis supplier se?")
    items = _names(conn, "items")
    item, problem = _resolve_item(fields, items, True, "PURCHASE")
    if problem:
        return problem
    if fields.get("qty") is None:
        return _ask("PURCHASE", fields, "qty", f"Kitne {_short(item)}?")
    paid_now = fields.get("paid_now")
    estimated = _estimate_total(conn, fields, item)
    if paid_now is not None and estimated is not None and float(paid_now) + 0.01 < float(estimated):
        fields["paid"] = "baaki"
        fields["total"] = estimated
        outcome = _save_purchase_row(conn, fields, entry_id, item)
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
        cost = _purchase_cost(conn, outcome["rows"][0]["id"])
        rest = money(float(cost) - float(paid_now))
        reply = (
            f"{fields['supplier']} se {_say(fields['qty'])} {_short(item)}, "
            f"{_say(cost)} rupaye. {_say(paid_now)} diye, {_say(rest)} baaki."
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
    if not fields.get("paid"):
        if paid_now is not None and estimated is not None and float(paid_now) + 0.01 >= float(estimated):
            fields["paid"] = "paid"
        else:
            return _ask("PURCHASE", fields, "paid", "Paise de diye ya baaki?")
    return _save_purchase_row(conn, fields, entry_id, item)


def _save_purchase_row(conn, fields, entry_id, item) -> dict:
    body = {
        "supplier": fields["supplier"],
        "item": item,
        "qty": fields["qty"],
        "paid": fields["paid"],
    }
    if fields.get("cp"):
        body["price"] = fields["cp"]
    elif fields.get("unit_price"):
        body["price"] = fields["unit_price"]
    elif fields.get("total"):
        body["cost"] = fields["total"]
    return _from_ledger(conn, "PURCHASE", fields, entry_id, save_purchase(conn, body))


def _run_payment(conn, fields, entry_id) -> dict:
    if not fields.get("supplier"):
        return _ask("SUPPLIER_PAYMENT", fields, "supplier", "Kis supplier ko?")
    if fields.get("amount") is None:
        return _ask("SUPPLIER_PAYMENT", fields, "amount", "Kitne rupaye?")
    body = {"supplier": fields["supplier"], "amount": fields["amount"]}
    if fields.get("against_id"):
        body["against_id"] = fields["against_id"]
    return _from_ledger(conn, "SUPPLIER_PAYMENT", fields, entry_id, save_supplier_payment(conn, body))


def _run_expense(conn, fields, entry_id) -> dict:
    if not fields.get("category"):
        return _ask("EXPENSE", fields, "category", "Kis cheez ka kharcha?")
    if fields.get("amount") is None:
        return _ask("EXPENSE", fields, "amount", "Kitne rupaye?")
    body = {"category": _title(fields["category"]), "amount": fields["amount"]}
    fields["category"] = body["category"]
    return _from_ledger(conn, "EXPENSE", fields, entry_id, save_expense(conn, body))


def _run_stock(conn, fields, entry_id) -> dict:
    items = _names(conn, "items")
    item, problem = _resolve_item(fields, items, True, "STOCK_ADD")
    if problem:
        return problem
    if item in items:
        return _ask(
            "STOCK_ADD", fields, "confirm",
            f"{item} pehle se hai. Kharid mein jodna hai?",
        )
    if fields.get("qty") is None:
        return _ask("STOCK_ADD", fields, "qty", f"Kitna {_short(item)}?")
    body = {"name": item, "qty": fields["qty"]}
    if fields.get("cp") is not None:
        body["cp"] = fields["cp"]
    if fields.get("sp") is not None:
        body["sp"] = fields["sp"]
    if fields.get("low_alert") is not None:
        body["low_alert"] = fields["low_alert"]
    if fields.get("supplier"):
        body["supplier"] = fields["supplier"]
    result = create_item(conn, body)
    if result.get("status") == "exists":
        fields["item"] = item
        return _ask("STOCK_ADD", fields, "confirm", f"{item} pehle se hai. Kharid mein jodna hai?")
    if result.get("status") != "saved":
        return _from_ledger(conn, "STOCK_ADD", fields, entry_id, result)
    reply = _stock_reply(conn, result["id"], fields)
    return {
        "status": "saved",
        "rows": [{
            "intent": "STOCK_ADD",
            "table": "items",
            "id": result["id"],
            "changes": [],
        }],
        "reply": reply,
        "fields": fields,
    }


def _run_price(conn, fields, entry_id) -> dict:
    items = _names(conn, "items")
    item, problem = _resolve_item(fields, items, False, "PRICE_CHANGE")
    if problem:
        return problem
    cp = fields.get("cp")
    sp = fields.get("sp") or fields.get("unit_price")
    if cp is None and sp is None:
        return _ask("PRICE_CHANGE", fields, "price", f"{_short(item)} ka naya daam kitna?")
    row = conn.execute("SELECT id FROM items WHERE name = ?", (item,)).fetchone()
    if row is None:
        return _missing_item("PRICE_CHANGE", fields, item)
    body = {}
    if sp is not None and cp is None:
        body["sp"] = sp
    elif cp is not None and sp is None:
        body["cp"] = cp
    else:
        if cp is not None:
            body["cp"] = cp
        if sp is not None:
            body["sp"] = sp
    result = update_item(conn, row["id"], body)
    if result is None:
        return _missing_item("PRICE_CHANGE", fields, item)
    if result.get("status") != "saved":
        return _from_ledger(conn, "PRICE_CHANGE", fields, entry_id, result)
    if cp is not None and sp is None:
        reply = f"{_short(item)} ka naya kharid daam {_say(cp)} rupaye."
    elif sp is not None and cp is not None:
        reply = f"{_short(item)} ka naya daam {_say(sp)} rupaye, kharid {_say(cp)}."
    else:
        reply = f"{_short(item)} ka naya daam {_say(sp)} rupaye."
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
        fields.pop("item_words", None)
        return {
            "status": "not_enough_stock",
            "reply": result.get("question") or "Itna stock nahi hai.",
            "context": _context(intent, fields, "qty"),
            "fields": fields,
        }
    if status == "too_many_returns":
        fields = dict(fields)
        fields["item"] = result.get("item") or fields.get("item")
        fields["allowed"] = result.get("allowed")
        fields.pop("item_words", None)
        return {
            "status": "too_many_returns",
            "reply": result.get("question") or "Itna wapas nahi ho sakta.",
            "context": _context(intent, fields, "qty"),
            "fields": fields,
        }
    if status == "exists":
        name = fields.get("item") or "Saaman"
        return _ask("STOCK_ADD", fields, "confirm", f"{name} pehle se hai. Kharid mein jodna hai?")
    if status in ("ask", "unknown", "blocked"):
        field = result.get("field") or "item"
        if field in ("sp", "cp"):
            fields["price_slot"] = field
            field = "price"
        reply = result.get("question") or "Dobara boliye?"
        fields = dict(fields)
        fields["prompt"] = reply
        return _ask(intent, fields, field, reply)
    return _not_understood()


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
        row = conn.execute("SELECT qty FROM returns WHERE id = ?", (result["id"],)).fetchone()
        return f"{_say(row['qty'])} {_short(fields.get('item'))} wapas aaya. Stock {_say(left)} hua."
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
    qty = f"{_say(row['qty'])}" + (f" {fields.get('unit')}" if fields.get("unit") else "")
    bits = [f"{_short(row['name'])} stock mein jod diya: {qty}"]
    if row["cp"] is not None:
        bits.append(f"kharid {_say(row['cp'])}")
    if row["sp"] is not None:
        bits.append(f"bechne ka {_say(row['sp'])}")
    if supplier:
        bits.append(f"supplier {supplier}")
    if len(bits) == 1:
        return bits[0] + "."
    return bits[0] + ", " + ", ".join(bits[1:]) + "."


def _resolve_item(fields, items, allow_new, intent):
    if fields.get("options") and not fields.get("item"):
        return None, _ask(intent, fields, "item", fields.get("prompt") or _which(fields["options"]))
    if fields.get("item"):
        if fields["item"] in items:
            if intent == "STOCK_ADD":
                return None, _ask(
                    intent, fields, "confirm",
                    f"{fields['item']} pehle se hai. Kharid mein jodna hai?",
                )
            return fields["item"], None
        if allow_new:
            return fields["item"], None
        return None, _missing_item(intent, fields, fields["item"])
    words = [word for word in (fields.get("item_words") or []) if word not in SKIP]
    winners = _match_names(words, items)
    if len(winners) > 1:
        fields["options"] = winners
        return None, _ask(intent, fields, "item", _which(winners))
    if len(winners) == 1:
        fields["item"] = winners[0]
        if intent == "STOCK_ADD":
            return None, _ask(
                intent, fields, "confirm",
                f"{winners[0]} pehle se hai. Kharid mein jodna hai?",
            )
        return winners[0], None
    if words and allow_new:
        fields["item"] = _title(" ".join(words))
        return fields["item"], None
    if words:
        return None, _missing_item(intent, fields, _title(" ".join(words)))
    return None, _ask(intent, fields, "item", "Kaunsa saaman?")


def _missing_item(intent, fields, spoken):
    fields = dict(fields)
    fields["item_words"] = str(spoken).split()
    fields.pop("item", None)
    return _ask(
        intent, fields, "item",
        f"{spoken} stock mein nahi hai. Pehle Kharid ya Stock mein jodiye.",
    )


def _entities(tokens, intent, customers, suppliers, items, tab) -> dict:
    fields = {}
    party_at = []
    after = _words_after(tokens, "supplier") or _words_after(tokens, "company")
    if after:
        _set_named(fields, "supplier", after, suppliers, True)
        party_at = _indexes_after(tokens, "supplier" if "supplier" in tokens else "company", len(after))
    if "se" in tokens and "supplier" not in fields:
        words = _words_before(tokens, "se")
        _set_named(fields, "supplier", words, suppliers, True)
        party_at = _indexes_before(tokens, "se")
    elif "ne" in tokens and "customer" not in fields:
        words = _words_before(tokens, "ne")
        _set_named(fields, "customer", words, customers, True)
        party_at = _indexes_before(tokens, "ne")
    elif "ko" in tokens and "customer" not in fields and "supplier" not in fields:
        words = _words_before(tokens, "ko")
        sup = _match_names(words, suppliers)
        cust = _match_names(words, customers)
        if len(sup) == 1 and len(cust) == 0:
            fields["supplier"] = sup[0]
        elif len(cust) == 1 and not (intent == "SUPPLIER_PAYMENT" and len(sup) == 1):
            fields["customer"] = cust[0]
        elif len(sup) == 1 and (intent == "SUPPLIER_PAYMENT" or tab in {"purchases", "stock"}):
            fields["supplier"] = sup[0]
        elif len(cust) > 1:
            fields["options"] = cust
            fields["need"] = "customer"
        elif len(sup) > 1:
            fields["options"] = sup
            fields["need"] = "supplier"
        elif words:
            fields["customer"] = _title(" ".join(words))
        party_at = _indexes_before(tokens, "ko")
    if "supplier" not in fields and "customer" not in fields and not party_at:
        kind, name, indexes = _find_party(tokens, customers, suppliers, tab)
        if name:
            fields["customer" if kind == "customer" else "supplier"] = name
            party_at = indexes
    if fields.get("need") == "customer" and "customer" not in fields:
        fields["ask_party"] = "customer"
    elif fields.get("need") == "supplier" and "supplier" not in fields:
        fields["ask_party"] = "supplier"
    fields["item_words"] = _item_words(tokens, party_at)
    fields.pop("need", None)
    return fields


def _apply_roles(tokens, roles, fields) -> None:
    for index, role in roles.items():
        if role in {"skip", None} or role in fields:
            continue
        fields[role] = tokens[index][1]


def _apply_leftovers(tokens, roles, fields, intent) -> None:
    if intent is None:
        return
    leftover = _leftover_numbers(tokens, roles)
    if intent in MONEY_INTENTS and fields.get("amount") is None:
        if fields.get("total") is not None:
            fields["amount"] = fields["total"]
            return
        if leftover:
            fields["amount"] = leftover[0]
            return
    if intent in QTY_INTENTS and fields.get("qty") is None and leftover:
        fields["qty"] = leftover[0]
        if len(leftover) > 1 and fields.get("total") is None and fields.get("unit_price") is None:
            fields["total"] = leftover[1]


def _retag_paid(tokens, roles, fields) -> None:
    for index, token in enumerate(tokens):
        if not _is_num(token):
            continue
        window = _window(tokens, index)
        if any(word in {"diye", "diya"} for word in window):
            roles[index] = "paid_now"
            fields.pop("qty", None)
            fields.pop("total", None)
            fields.pop("amount", None)
    _apply_roles(tokens, roles, fields)


def _keyword(tokens, suppliers):
    words = [token for token in tokens if isinstance(token, str)]
    if (
        any(word in {"daam", "rate"} for word in words)
        and any(word in {"kardo", "karo"} for word in words)
        and not any(word in SALE_VERBS for word in words)
    ):
        return "PRICE_CHANGE"
    if (
        "ab" in words and "ka" in words
        and not any(word in SALE_VERBS or word in PURCHASE_VERBS or word in ARRIVED for word in words)
    ):
        return "PRICE_CHANGE"
    if "stock" in words and "mein" in words:
        return "STOCK_ADD"
    if "naya" in words and "saaman" in words:
        return "STOCK_ADD"
    if any(word in {"jodo", "jodiye", "add", "daalo"} for word in words) and not any(
        word in SALE_VERBS or word in PURCHASE_VERBS for word in words
    ):
        return "STOCK_ADD"
    if any(word in PURCHASE_VERBS for word in words) or (
        "se" in words and any(word in ARRIVED for word in words)
    ):
        return "PURCHASE"
    if "ne" in words and any(word in GOT_VERBS for word in words):
        return "UDHAAR_GOT"
    if "udhaar" in words or "udhar" in words:
        return "UDHAAR_GAVE"
    if "ko" in words and any(word in {"diye", "diya", "payment"} for word in words):
        if len(_match_names(_words_before(tokens, "ko"), suppliers)) == 1:
            return "SUPPLIER_PAYMENT"
    if any(word in {"wapas", "vapas", "return"} for word in words):
        return "RETURN"
    if any(word in EXPENSE_STRONG for word in words):
        return "EXPENSE"
    other = PURCHASE_VERBS | ARRIVED | SALE_VERBS | {"udhaar", "udhar", "wapas", "vapas", "return"}
    if any(word in EXPENSE_WEAK for word in words) and not any(word in other for word in words):
        return "EXPENSE"
    if any(word in SALE_VERBS for word in words):
        return "SALE"
    return None


def _tab_intent(tab, fields, tokens, items):
    words = fields.get("item_words") or []
    has_item = len(_match_names(words, items)) >= 1 or bool(words)
    has_amount = (
        fields.get("total") is not None
        or fields.get("amount") is not None
        or bool(_numbers(tokens))
    )
    if tab == "sales":
        return "SALE"
    if tab == "returns":
        return "RETURN"
    if tab == "expenses":
        return "EXPENSE"
    if tab == "stock":
        return "STOCK_ADD"
    if tab == "udhaar":
        if (fields.get("customer") or not has_item) and not has_item and has_amount:
            return "UDHAAR_GOT"
        return "UDHAAR_GAVE"
    if tab == "purchases":
        if fields.get("supplier") and not has_item and has_amount:
            return "SUPPLIER_PAYMENT"
        return "PURCHASE"
    return None


def _tag_numbers(tokens, intent, items) -> dict:
    roles = {}
    index = 0
    while index < len(tokens):
        window = tokens[index:index + 3]
        if (
            len(window) >= 3 and _is_num(window[0]) and window[1] == "ka"
            and (( _is_num(window[2]) and window[2][1] == 1) or window[2] == "ek")
        ):
            roles[index] = "unit_price"
            if _is_num(window[2]):
                roles[index + 2] = "skip"
            index += 3
            continue
        if (
            len(window) >= 3 and _is_num(window[0]) and window[0][1] == 1
            and window[1] == "ka" and _is_num(window[2])
        ):
            roles[index] = "skip"
            roles[index + 2] = "unit_price"
            index += 3
            continue
        if len(window) >= 2 and _is_num(window[0]) and window[1] in {"wala", "wale", "per"}:
            roles[index] = "unit_price"
            index += 2
            continue
        index += 1
    for index, token in enumerate(tokens):
        if not _is_num(token) or index in roles:
            continue
        near = _at_distance(tokens, index, 1)
        far = _at_distance(tokens, index, 2)
        both = near + far
        role = _role_for(near, intent, items)
        if role is None and "ab" in both and "ka" in both:
            role = "sp"
        elif role is None:
            role = _role_for(far, intent, items)
        if role is None and "hisaab" in both:
            role = "cp" if intent == "PURCHASE" else "unit_price"
        if role:
            roles[index] = role
    return roles


def _role_for(words, intent, items):
    if not words:
        return None
    if any(word in {"alert", "minimum"} for word in words) or (
        "kam" in words and ("hone" in words or "pe" in words)
    ):
        return "low_alert"
    if intent == "PURCHASE" and any(word in {"diye", "diya"} for word in words):
        return "paid_now"
    if any(word in CP_WORDS for word in words):
        return "cp"
    if any(word in SP_WORDS for word in words):
        return "sp"
    if any(word in MONEY_WORDS for word in words):
        return "total"
    if any(word in UNIT_WORDS for word in words):
        return "qty"
    if _match_names(words, items):
        return "qty"
    return None


def _carry(clauses) -> None:
    customer = supplier = paid = None
    for clause in clauses:
        fields = clause["fields"]
        intent = clause.get("intent")
        if fields.get("customer"):
            customer = fields["customer"]
        elif customer and intent in {"UDHAAR_GAVE", "UDHAAR_GOT"}:
            fields["customer"] = customer
        if fields.get("supplier"):
            supplier = fields["supplier"]
        elif supplier and intent in {"PURCHASE", "SUPPLIER_PAYMENT", "STOCK_ADD"}:
            fields["supplier"] = supplier
        if fields.get("paid"):
            paid = fields["paid"]
        elif paid and intent == "PURCHASE" and not fields.get("paid_now"):
            fields["paid"] = paid


def _qualifies(text, items, suppliers) -> bool:
    tokens = _prepare(text)
    if _keyword(tokens, suppliers):
        return True
    if not _numbers(tokens):
        return False
    words = [token for token in tokens if isinstance(token, str) and token not in SKIP]
    return bool(words)


def _split_parts(text) -> list:
    parts = [text]
    for sep in (" uske baad ", " phir ", " aur "):
        nxt = []
        for part in parts:
            nxt.extend(bit.strip() for bit in part.split(sep) if bit.strip())
        parts = nxt
    return parts


def _merge_answer(tokens, field, fields, conn):
    fields = dict(fields)
    numbers = _numbers(tokens)
    words = [token for token in tokens if isinstance(token, str)]
    field = "price" if field in {"sp", "cp"} else (field or "")
    if field in {"qty", "amount", "price", "low_alert", "paid_now"}:
        if not numbers:
            return None
        if field == "qty":
            fields["qty"] = numbers[0]
        elif field == "amount":
            fields["amount"] = numbers[0]
        elif field == "low_alert":
            fields["low_alert"] = numbers[0]
        elif field == "paid_now":
            fields["paid_now"] = numbers[0]
        elif fields.get("price_slot") == "cp":
            fields["cp"] = numbers[0]
        else:
            fields["unit_price"] = numbers[0]
            if fields.get("price_slot") == "sp":
                fields["sp"] = numbers[0]
        return fields
    if field == "paid":
        paid = _detect_paid(tokens)
        if paid is None and any(word in {"baaki", "baqi"} for word in words):
            paid = "baaki"
        if paid is None and any(word in {"paid", "cash", "de", "diye", "diya"} for word in words):
            paid = "baaki" if "baaki" in words or "baqi" in words else "paid"
        if paid is None:
            return None
        fields["paid"] = paid
        return fields
    if field == "mode":
        fields["mode"] = _detect_mode(tokens)
        return fields
    if field == "category":
        spoken = " ".join(word for word in words if word not in SKIP) or " ".join(words)
        if not spoken:
            return None
        fields["category"] = spoken
        return fields
    if field == "confirm":
        return None
    if field in {"item", "customer", "supplier"}:
        options = fields.get("options") or []
        pool = options
        if not pool:
            table = {"item": "items", "customer": "customers", "supplier": "suppliers"}[field]
            pool = _names(conn, table)
        content = [word for word in words if word not in SKIP and word not in MARKERS]
        phrase = " ".join(content or words).lower()
        if options and phrase:
            exact = []
            for name in options:
                base = name.lower().split("(")[0].strip()
                first = name.lower().split()[0]
                if phrase in {name.lower(), base, first}:
                    exact.append(name)
            if len(exact) == 1:
                fields[field] = exact[0]
                fields.pop("options", None)
                if field == "item":
                    fields["item_words"] = []
                return fields
        winners = _match_names(content or words, pool)
        if len(winners) == 1:
            fields[field] = winners[0]
            fields.pop("options", None)
            if field == "item":
                fields["item_words"] = []
            return fields
        if len(winners) > 1:
            fields["options"] = winners
            return None
        spoken = " ".join(content or words).strip()
        if not spoken:
            return None
        if field == "item":
            fields.pop("item", None)
            fields["item_words"] = spoken.split()
            fields.pop("options", None)
            return fields
        fields[field] = _title(spoken)
        fields.pop("options", None)
        return fields
    if numbers:
        fields["qty"] = numbers[0]
        return fields
    return None


def _openai_clauses(conn, text, tab):
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        return None
    model = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-5.4-mini"
    payload = json.dumps({
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _openai_instructions()},
            {"role": "user", "content": _openai_user(conn, text, tab)},
        ],
    }).encode("utf-8")
    request = Request(
        "https://api.openai.com/v1/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            raw = json.loads(response.read().decode("utf-8"))
        part = raw["choices"][0]["message"]["content"]
        parsed = json.loads(_strip_fence(part))
    except (HTTPError, URLError, TimeoutError, OSError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        return None
    return _validate_openai(conn, parsed)


def _strip_fence(text) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned[: cleaned.rfind("```")]
    return cleaned.strip()


def _openai_instructions() -> str:
    return (
        "Turn this kirana sentence into bookkeeping JSON. "
        "Return {\"entries\":[{\"intent\":\"STOCK_ADD|PRICE_CHANGE|PURCHASE|UDHAAR_GOT|"
        "UDHAAR_GAVE|SUPPLIER_PAYMENT|RETURN|EXPENSE|SALE\","
        "\"fields\":{\"item\":\"\",\"qty\":0,\"price\":0,\"cp\":0,\"sp\":0,\"total\":0,"
        "\"customer\":\"\",\"supplier\":\"\",\"paid\":\"paid|baaki\",\"paid_now\":0,"
        "\"mode\":\"cash|upi\",\"category\":\"\",\"low_alert\":0,\"against_item\":\"\"}}]}. "
        "Use an existing name exactly when it matches. Omit empty fields. Numbers must be greater than 0."
    )


def _openai_user(conn, text, tab) -> str:
    items = []
    for row in conn.execute("SELECT name, cp, sp FROM items ORDER BY id"):
        items.append(f"{row['name']} (cp {row['cp'] if row['cp'] is not None else '-'}, sp {row['sp'] if row['sp'] is not None else '-'})")
    customers = ", ".join(_names(conn, "customers")) or "-"
    suppliers = ", ".join(_names(conn, "suppliers")) or "-"
    return (
        f"Sentence: {text}\n"
        f"Tab: {tab or '-'}\n"
        f"Items: {'; '.join(items) or '-'}\n"
        f"Customers: {customers}\n"
        f"Suppliers: {suppliers}"
    )


def _validate_openai(conn, parsed):
    if not isinstance(parsed, dict) or not isinstance(parsed.get("entries"), list) or not parsed["entries"]:
        return None
    clauses = []
    items = _names(conn, "items")
    customers = _names(conn, "customers")
    suppliers = _names(conn, "suppliers")
    for entry in parsed["entries"]:
        if not isinstance(entry, dict):
            return None
        intent = _intent_name(entry.get("intent"))
        if intent not in INTENTS:
            return None
        raw = entry.get("fields") or {}
        if not isinstance(raw, dict):
            return None
        fields = {}
        for key in ("qty", "price", "cp", "sp", "total", "paid_now", "low_alert"):
            if raw.get(key) in (None, "", 0):
                continue
            try:
                number = float(raw[key])
            except (TypeError, ValueError):
                return None
            if number <= 0:
                return None
            if key == "price":
                fields["unit_price"] = number
            else:
                fields[key] = number
        _openai_name(fields, "item", raw.get("item"), items)
        _openai_name(fields, "customer", raw.get("customer"), customers)
        _openai_name(fields, "supplier", raw.get("supplier"), suppliers)
        against = raw.get("against_item")
        if against and "item" not in fields and "item_words" not in fields:
            _openai_name(fields, "item", against, items)
        paid = raw.get("paid")
        if isinstance(paid, str) and paid.strip().lower() in {"paid", "baaki"}:
            fields["paid"] = paid.strip().lower()
        mode = raw.get("mode")
        if isinstance(mode, str) and mode.strip().lower() in {"cash", "upi"}:
            fields["mode"] = mode.strip().lower()
        category = raw.get("category")
        if isinstance(category, str) and category.strip():
            fields["category"] = category.strip()
        clauses.append({"intent": intent, "fields": fields})
    return clauses


def _openai_name(fields, key, spoken, catalog) -> None:
    if not isinstance(spoken, str) or not spoken.strip():
        return
    cleaned = spoken.strip()
    for name in catalog:
        if name.lower() == cleaned.lower():
            fields[key] = name
            return
    winners = _match_names(cleaned.split(), catalog)
    if len(winners) == 1:
        fields[key] = winners[0]
        return
    if len(winners) > 1:
        fields["options"] = winners
        if key == "item":
            fields["item_words"] = cleaned.split()
        else:
            fields["ask_party"] = key
        return
    if key == "item":
        fields["item_words"] = cleaned.split()
    else:
        fields[key] = _title(cleaned)


def _ask(intent, fields, field, reply, clauses=None, index=0) -> dict:
    fields = dict(fields)
    fields["prompt"] = reply
    fields.pop("ask_party", None)
    intent = _intent_name(intent) or intent
    context = _context(intent, fields, field)
    if clauses is not None:
        snapshot = [_public_clause(clause) for clause in clauses]
        if snapshot:
            snapshot[index] = {"intent": intent, "fields": context["fields"]}
            context["clauses"] = snapshot
            context["index"] = index
    return {"status": "ask", "reply": reply, "field": field, "context": context}


def _attach(outcome, clauses, index) -> dict:
    if outcome.get("status") == "not_understood":
        return outcome
    context = outcome.get("context")
    if context is None:
        context = _context(clauses[index].get("intent"), outcome.get("fields") or {}, outcome.get("field"))
        outcome["context"] = context
    snapshot = [_public_clause(clause) for clause in clauses]
    if snapshot:
        snapshot[index] = {
            "intent": context.get("intent") or clauses[index].get("intent"),
            "fields": context.get("fields") or {},
        }
        context["clauses"] = snapshot
        context["index"] = index
    outcome.pop("fields", None)
    outcome.pop("rows", None)
    if outcome.get("status") == "ask":
        return {
            "status": "ask",
            "reply": outcome.get("reply"),
            "field": outcome.get("field"),
            "context": context,
        }
    if outcome.get("status") in ("not_enough_stock", "too_many_returns"):
        return {
            "status": outcome.get("status"),
            "reply": outcome.get("reply"),
            "context": context,
        }
    return outcome


def _context(intent, fields, field=None) -> dict:
    ctx = {"intent": _intent_name(intent), "fields": _public_fields(fields)}
    if field:
        ctx["field"] = field
    return ctx


def _public_clause(clause) -> dict:
    return {
        "intent": _intent_name(clause.get("intent")),
        "fields": _public_fields(clause.get("fields") or {}),
    }


def _public_fields(fields) -> dict:
    public = {}
    for key in FIELD_KEYS:
        if key in fields and fields[key] is not None:
            public[key] = fields[key]
    if fields.get("item_words"):
        public["item_words"] = list(fields["item_words"])
    return public


def _clean_fields(fields) -> dict:
    if not isinstance(fields, dict):
        return {}
    cleaned = {}
    for key, value in fields.items():
        if key in {"item_words", "options"} and isinstance(value, list):
            cleaned[key] = [str(part) for part in value]
        elif key in FIELD_KEYS or key == "item_words":
            cleaned[key] = value
    return cleaned


def _clauses_from(context) -> list:
    raw = context.get("clauses")
    if isinstance(raw, list) and raw:
        clauses = []
        for clause in raw:
            if not isinstance(clause, dict):
                continue
            clauses.append({
                "intent": _intent_name(clause.get("intent")),
                "fields": _clean_fields(clause.get("fields")),
            })
        if clauses:
            return clauses
    return [{
        "intent": _intent_name(context.get("intent")),
        "fields": _clean_fields(context.get("fields")),
    }]


def _intent_name(intent):
    if not isinstance(intent, str):
        return None
    return INTENT_ALIAS.get(intent, intent)


def _set_named(fields, key, words, names, allow_new) -> None:
    winners = _match_names(words, names)
    if len(winners) == 1:
        fields[key] = winners[0]
    elif len(winners) > 1:
        fields["options"] = winners
        fields["need"] = key
    elif words and allow_new:
        fields[key] = _title(" ".join(words))


def _find_party(tokens, customers, suppliers, tab):
    prefer = "supplier" if tab in {"purchases", "stock"} else "customer" if tab == "udhaar" else ""
    content = [
        (index, token) for index, token in enumerate(tokens)
        if isinstance(token, str) and token not in SKIP and token not in MARKERS
    ]
    best = None
    length = len(content)
    while length > 0:
        found = False
        for start in range(0, len(content) - length + 1):
            idxs = [content[start + offset][0] for offset in range(length)]
            if idxs[-1] - idxs[0] != length - 1 and not _stops_only_between(tokens, idxs):
                continue
            words = [content[start + offset][1] for offset in range(length)]
            choice = _pick_party(words, customers, suppliers, prefer)
            if choice and (best is None or length > best[0]):
                best = (length, choice[0], choice[1], idxs)
                found = True
        if found:
            break
        length -= 1
    if best is None:
        return "", None, []
    return best[1], best[2], best[3]


def _pick_party(words, customers, suppliers, prefer):
    cust = _cover_names(words, customers)
    sup = _cover_names(words, suppliers)
    if prefer == "supplier" and len(sup) == 1:
        return "supplier", sup[0]
    if prefer == "customer" and len(cust) == 1:
        return "customer", cust[0]
    if len(sup) == 1 and len(cust) == 0:
        return "supplier", sup[0]
    if len(cust) == 1 and len(sup) == 0:
        return "customer", cust[0]
    if len(sup) == 1 and len(cust) == 1:
        return ("supplier", sup[0]) if prefer == "supplier" else ("customer", cust[0])
    return None


def _item_words(tokens, skip_at) -> list:
    skip = set(skip_at or [])
    words = []
    for index, token in enumerate(tokens):
        if index in skip or not isinstance(token, str):
            continue
        if token in SKIP or token in MARKERS:
            continue
        words.append(token)
    return words


def _words_before(tokens, marker) -> list:
    words = []
    for token in tokens:
        if token == marker:
            break
        if isinstance(token, str) and token not in SKIP and token not in MARKERS:
            words.append(token)
    return words


def _words_after(tokens, marker) -> list:
    found = False
    words = []
    for token in tokens:
        if not found:
            if token == marker:
                found = True
            continue
        if _is_num(token) or token in MARKERS:
            break
        if token in SKIP:
            if words:
                break
            continue
        words.append(token)
        if len(words) >= 3:
            break
    return words


def _indexes_before(tokens, marker) -> list:
    indexes = []
    for index, token in enumerate(tokens):
        if token == marker:
            break
        indexes.append(index)
    return indexes


def _indexes_after(tokens, marker, count) -> list:
    indexes = []
    found = False
    for index, token in enumerate(tokens):
        if not found:
            if token == marker:
                found = True
                indexes.append(index)
            continue
        if isinstance(token, str) and token not in SKIP and token not in MARKERS:
            indexes.append(index)
            if len(indexes) > count:
                break
    return indexes


def _stops_only_between(tokens, indexes) -> bool:
    if not indexes:
        return False
    for index in range(indexes[0], indexes[-1] + 1):
        if index in indexes:
            continue
        token = tokens[index]
        if isinstance(token, tuple) or token not in SKIP:
            return False
    return True


def _estimate_total(conn, fields, item):
    if fields.get("total") is not None:
        return float(fields["total"])
    unit = fields.get("cp") or fields.get("unit_price")
    if unit is not None and fields.get("qty") is not None:
        return float(money(float(unit) * float(fields["qty"])))
    row = conn.execute(
        "SELECT cp FROM items WHERE LOWER(TRIM(name)) = LOWER(?)", (item,),
    ).fetchone()
    if row is not None and row["cp"] and fields.get("qty") is not None:
        return float(money(float(row["cp"]) * float(fields["qty"])))
    return None


def _purchase_cost(conn, row_id):
    row = conn.execute("SELECT cost FROM purchases WHERE id = ?", (row_id,)).fetchone()
    return row["cost"] if row else 0


def _detect_paid(tokens):
    words = [token for token in tokens if isinstance(token, str)]
    if "baaki" in words or "baqi" in words:
        return "baaki"
    if ("udhaar" in words or "udhar" in words) and "pe" in words:
        return "baaki"
    if "baad" in words and ("mein" in words or "me" in words):
        return "baaki"
    for index, word in enumerate(words[:-1]):
        if word == "de" and words[index + 1] in {"diye", "diya"}:
            return "paid"
    if "paid" in words or "cash" in words:
        return "paid"
    return None


def _detect_mode(tokens) -> str:
    words = [token for token in tokens if isinstance(token, str)]
    if any(word in UPI_WORDS for word in words):
        return "upi"
    return "cash"


def _category(tokens):
    words = [token for token in tokens if isinstance(token, str)]
    for index, word in enumerate(words):
        if word in {"ka", "ki", "ke"} and index:
            previous = words[index - 1]
            if previous not in SKIP and previous not in MARKERS and _as_float(previous) is None:
                return previous
    for word in words:
        if word in EXPENSE_WEAK:
            return word
    for word in words:
        if word in EXPENSE_STRONG:
            return word
    return None


def _pending_udhaar(conn, customer_name, item_name):
    row = conn.execute(
        "SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(?)", (customer_name,),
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


def _customer_balance(conn, name) -> float:
    row = conn.execute(
        "SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(?)", (name,),
    ).fetchone()
    if row is None:
        return 0
    detail = customer_detail(conn, row["id"])
    balance = detail["balance"] if detail else 0
    return balance if balance and balance > 0 else 0


def _supplier_dues(conn, name) -> float:
    row = conn.execute(
        "SELECT id FROM suppliers WHERE LOWER(TRIM(name)) = LOWER(?)", (name,),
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


def _which(names) -> str:
    if len(names) == 2:
        return f"Kaunsa? {names[0]} ya {names[1]}?"
    return f"Kaunsa? {', '.join(names[:-1])} ya {names[-1]}?"


def _not_understood() -> dict:
    return {"status": "not_understood", "reply": NOT_UNDERSTOOD}


def _names(conn, table) -> list:
    if table not in {"items", "customers", "suppliers"}:
        return []
    return [row["name"] for row in conn.execute(f"SELECT name FROM {table} ORDER BY id")]


def _query_pairs(words) -> list:
    pairs = []
    for word in words:
        if not isinstance(word, str) or word in SKIP:
            continue
        base = ALIASES.get(word, word)
        skel = _skeleton(base)
        if skel:
            pairs.append((base, skel))
    return pairs


def _word_hit(base, skel, catalog_word) -> bool:
    if _skeleton(catalog_word) != skel:
        return False
    if len(skel) > 1:
        return True
    catalog = catalog_word.lower()
    return catalog.startswith(base) or base.startswith(catalog)


def _cover_names(words, names) -> list:
    pairs = _query_pairs(words)
    if not pairs or not names:
        return []
    winners = []
    for name in names:
        parts = re.findall(r"[a-z0-9]+", name.lower())
        if all(any(_word_hit(base, skel, part) for part in parts) for base, skel in pairs):
            winners.append(name)
    return winners


def _match_names(words, names) -> list:
    pairs = _query_pairs(words)
    if not pairs or not names:
        return []
    scored = []
    for name in names:
        parts = re.findall(r"[a-z0-9]+", name.lower())
        hits = sum(1 for base, skel in pairs if any(_word_hit(base, skel, part) for part in parts))
        if hits:
            scored.append((hits, name))
    if not scored:
        return []
    best = max(hit for hit, _name in scored)
    winners = []
    for hit, name in scored:
        if hit == best and name not in winners:
            winners.append(name)
    return winners


def _skeleton(word) -> str:
    chars = []
    for char in word.lower():
        if not char.isalpha():
            continue
        if chars and chars[-1] == char:
            continue
        chars.append(char)
    return "".join(char for char in chars if char not in "aeiou")


def _window(tokens, index) -> list:
    return _at_distance(tokens, index, 1) + _at_distance(tokens, index, 2)


def _at_distance(tokens, index, dist) -> list:
    words = []
    for pos in (index - dist, index + dist):
        if pos < 0 or pos >= len(tokens):
            continue
        token = tokens[pos]
        if isinstance(token, str):
            words.append(token)
    return words


def _leftover_numbers(tokens, roles) -> list:
    values = []
    for index, token in enumerate(tokens):
        if _is_num(token) and roles.get(index) not in {
            "skip", "unit_price", "total", "cp", "sp", "paid_now", "low_alert", "qty", "amount",
        }:
            values.append(token[1])
    return values


def _prepare(text) -> list:
    return _collapse_numbers(_normalise(text).split())


def _normalise(text) -> str:
    text = str(text).replace("₹", " rupaye ")
    text = text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    text = _replace_known(text)
    text = _transliterate(text).lower()
    chars = []
    for index, char in enumerate(text):
        if char.isascii() and char.isalnum():
            chars.append(char)
        elif char == "." and index and index + 1 < len(text) and text[index - 1].isdigit() and text[index + 1].isdigit():
            chars.append(char)
        else:
            chars.append(" ")
    text = " ".join("".join(chars).split())
    return text.replace(" kar do", " kardo").replace(" daal do", " daalo")


def _replace_known(text) -> str:
    keys = sorted(DEV_WORDS, key=len, reverse=True)
    out = []
    index = 0
    while index < len(text):
        matched = False
        for key in keys:
            if text.startswith(key, index):
                out.append(" " + DEV_WORDS[key] + " ")
                index += len(key)
                matched = True
                break
        if not matched:
            out.append(text[index])
            index += 1
    return "".join(out)


def _transliterate(text) -> str:
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char in CONSONANTS:
            base = CONSONANTS[char]
            index += 1
            if index < len(text) and text[index] == "्":
                out.append(base)
                index += 1
            elif index < len(text) and text[index] in MATRA:
                out.append(base + MATRA[text[index]])
                index += 1
            else:
                nxt = text[index] if index < len(text) else ""
                out.append(base + ("a" if nxt in CONSONANTS else ""))
            if index < len(text) and text[index] in {"ं", "ँ"}:
                out.append("n")
                index += 1
            continue
        if char in VOWELS:
            out.append(VOWELS[char])
            index += 1
            if index < len(text) and text[index] in {"ं", "ँ"}:
                out.append("n")
                index += 1
            continue
        if char in MATRA or char in {"्", "ं", "ँ", "़"}:
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _collapse_numbers(words) -> list:
    out = []
    index = 0
    while index < len(words):
        value, nxt = _read_number(words, index)
        if value is None:
            out.append(words[index])
            index += 1
        else:
            out.append(("n", value))
            index = nxt
    return out


def _read_number(words, index):
    if index >= len(words):
        return None, index
    word = words[index]
    digit = _as_float(word)
    if digit is not None:
        return digit, index + 1
    if word not in ONES and word not in FRAC and word not in SCALES:
        return None, index
    current = None
    seen = False
    while index < len(words):
        word = words[index]
        if word in FRAC and current is None:
            current = FRAC[word]
            seen = True
            index += 1
            continue
        if word in ONES and current is None:
            current = ONES[word]
            seen = True
            index += 1
            if index < len(words) and words[index] in SCALES:
                continue
            break
        if word in SCALES:
            current = (1 if current is None else current) * SCALES[word]
            seen = True
            index += 1
            if index < len(words) and (
                words[index] in ONES or words[index] in FRAC or _as_float(words[index]) is not None
            ):
                extra, index = _read_number(words, index)
                if extra is not None:
                    current += extra
            break
        break
    if not seen:
        return None, index
    return current, index


def _numbers(tokens) -> list:
    return [token[1] for token in tokens if _is_num(token)]


def _is_num(token) -> bool:
    return isinstance(token, tuple) and token and token[0] == "n"


def _as_float(word):
    if not isinstance(word, str):
        return None
    try:
        return float(word)
    except ValueError:
        return None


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


def _short(name) -> str:
    if not name:
        return "Saaman"
    base = str(name).split("(")[0].strip()
    parts = base.split()
    while len(parts) > 1 and (
        any(char.isdigit() for char in parts[-1]) or parts[-1].lower() in SIZE_WORDS
    ):
        parts.pop()
    base = " ".join(parts).strip() or str(name)
    return base[:1].upper() + base[1:]


def _title(text) -> str:
    return " ".join(part.capitalize() for part in str(text).split())


def _say(value) -> str:
    if value is None:
        return "0"
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}"
