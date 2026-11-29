from app.calc import customer_detail, money, supplier_detail, udhaar_move_label
from app.db import now_ist

DELETABLE = (
    "sales",
    "udhaar",
    "purchases",
    "supplier_payments",
    "expenses",
    "returns",
)


def _now() -> str:
    return now_ist().strftime("%Y-%m-%dT%H:%M:%S")


def _num(value):
    number = round(float(value), 4)
    if number == int(number):
        return int(number)
    return number


def _fmt(value) -> str:
    number = _num(value)
    return str(number)


def _text(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _positive(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")) or number <= 0:
        return None
    return number


def _provided(body: dict, key: str) -> bool:
    if key not in body or body[key] is None:
        return False
    if isinstance(body[key], str) and not body[key].strip():
        return False
    return True


def _ask(field: str, question: str) -> dict:
    return {"status": "ask", "field": field, "question": question}


def _unknown(field: str, name: str) -> dict:
    return {
        "status": "unknown",
        "field": field,
        "name": name,
        "question": (
            f"{name} stock mein nahi hai. Kaunsa saaman? "
            "(Naya saaman pehle Stock ya Kharid mein jodiye.)"
            if field == "item" else f"{name} list mein nahi hai."
        ),
    }


def _too_many_returns(name: str, sold, allowed, asked) -> dict:
    sold_n = _num(sold)
    allowed_n = _num(allowed)
    if sold_n == 0:
        question = f"{name} abhi tak becha hi nahi gaya, wapas nahi ho sakta."
    elif allowed_n == 0:
        question = (
            f"{_fmt(sold_n)} {name} beche gaye the, "
            f"saare pehle hi wapas ho chuke hain."
        )
    else:
        have = _fmt(allowed_n)
        question = (
            f"Sirf {have} {name} wapas ho sakte hain ({_fmt(sold_n)} beche gaye the). "
            f"{have} wapas lene hain?"
        )
    return {
        "status": "too_many_returns",
        "item": name,
        "sold": sold_n,
        "allowed": allowed_n,
        "asked": _num(asked),
        "question": question,
    }


def _return_id(body: dict) -> int | None:
    raw = body.get("id")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return None
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return number


def _return_room(conn, item_id: int, exclude_id: int | None):
    sales = conn.execute(
        "SELECT COALESCE(SUM(qty), 0) AS qty FROM sales WHERE item_id = ?",
        (item_id,),
    ).fetchone()["qty"]
    gave = conn.execute(
        """
        SELECT COALESCE(SUM(qty), 0) AS qty FROM udhaar
        WHERE type = 'gave' AND item_id = ? AND qty IS NOT NULL
        """,
        (item_id,),
    ).fetchone()["qty"]
    if exclude_id:
        returned = conn.execute(
            "SELECT COALESCE(SUM(qty), 0) AS qty FROM returns WHERE item_id = ? AND id != ?",
            (item_id, exclude_id),
        ).fetchone()["qty"]
    else:
        returned = conn.execute(
            "SELECT COALESCE(SUM(qty), 0) AS qty FROM returns WHERE item_id = ?",
            (item_id,),
        ).fetchone()["qty"]
    sold_n = float(sales or 0) + float(gave or 0)
    allowed = float(sold_n) - float(returned or 0)
    if allowed < 0:
        allowed = 0
    return sold_n, allowed


def _not_enough(name: str, available, asked, verb: str = "bechna") -> dict:
    have = _fmt(available)
    need = _fmt(asked)
    return {
        "status": "not_enough_stock",
        "item": name,
        "available": _num(available),
        "asked": _num(asked),
        "question": f"Stock mein sirf {have} {name} hai, {need} nahi. {have} {verb} hai?",
    }


def _saved(table: str, row_id: int, message: str, changes: list) -> dict:
    return {
        "status": "saved",
        "table": table,
        "id": row_id,
        "message": message,
        "changes": changes,
    }


def _deleted(table: str, row_id: int, message: str, changes: list) -> dict:
    return {
        "status": "deleted",
        "table": table,
        "id": row_id,
        "message": message,
        "changes": changes,
    }


def _blocked(question: str) -> dict:
    return {"status": "blocked", "question": question}


def _body(body) -> dict:
    return body if isinstance(body, dict) else {}


def _find(conn, table: str, name: str):
    return conn.execute(
        f"SELECT * FROM {table} WHERE LOWER(TRIM(name)) = LOWER(?)",
        (name,),
    ).fetchone()


def _note(body: dict) -> str | None:
    return _text(body.get("note"))


def _apply_stock(conn, item_id: int, name: str, before, delta) -> dict:
    after = round(float(before) + float(delta), 4)
    if abs(after) < 1e-9:
        after = 0.0
    conn.execute("UPDATE items SET qty = ? WHERE id = ?", (after, item_id))
    return {"what": "stock", "name": name, "from": _num(before), "to": _num(after)}


def _short(stock, qty) -> bool:
    return float(qty) > float(stock) + 1e-9


def _mode(body: dict):
    if not _provided(body, "mode"):
        return "cash", None
    if not isinstance(body.get("mode"), str):
        return None, _ask("mode", "Cash ya UPI?")
    mode = body["mode"].strip().lower()
    if mode not in ("cash", "upi"):
        return None, _ask("mode", "Cash ya UPI?")
    return mode, None


def _selling_price(body: dict, item):
    question = f"{item['name']} ek ka bechne ka daam kitna?"
    if _provided(body, "price"):
        price = _positive(body.get("price"))
        if price is None:
            return None, False, _ask("sp", question)
        # A price said while selling is for this sale only. It becomes the list price
        # only when the item has no selling price yet.
        has_list_price = item["sp"] is not None and float(item["sp"]) > 0
        return money(price), not has_list_price, None
    if item["sp"] is not None and float(item["sp"]) > 0:
        return money(item["sp"]), False, None
    return None, False, _ask("sp", question)


def _cost_price(body: dict, item):
    question = f"{item['name']} ek ka kharidne ka daam kitna?"
    if _provided(body, "cp"):
        cp = _positive(body.get("cp"))
        if cp is None:
            return None, False, _ask("cp", question)
        return money(cp), True, None
    if item["cp"] is not None and float(item["cp"]) > 0:
        return money(item["cp"]), False, None
    return None, False, _ask("cp", question)


def _set_prices(conn, item_id: int, sp=None, cp=None):
    if sp is None and cp is None:
        return
    sets = []
    params = []
    if sp is not None:
        sets.append("sp = ?")
        params.append(sp)
    if cp is not None:
        sets.append("cp = ?")
        params.append(cp)
    params.append(item_id)
    conn.execute(f"UPDATE items SET {', '.join(sets)} WHERE id = ?", params)


def _accept_price_ok(body: dict) -> bool:
    flag = body.get("price_ok") if isinstance(body, dict) else None
    if flag is True or flag == 1:
        return True
    if isinstance(flag, str) and flag.strip().lower() in ("true", "1", "yes", "haan"):
        return True
    return False


def _price_set(value) -> bool:
    if value is None:
        return False
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def _guard_price_change(item_name, old_cp, old_sp, new_cp=None, new_sp=None, set_cp=False, set_sp=False,
                        incoming=False):
    """Block odd cp/sp changes unless price_ok is set. Returns check_price dict or None."""
    touch_cp = bool(set_cp and new_cp is not None and _different(old_cp, new_cp))
    touch_sp = bool(set_sp and new_sp is not None and _different(old_sp, new_sp))
    if not touch_cp and not touch_sp:
        return None

    eff_cp = money(new_cp) if touch_cp else (money(old_cp) if _price_set(old_cp) else None)
    eff_sp = money(new_sp) if touch_sp else (money(old_sp) if _price_set(old_sp) else None)

    if touch_cp and eff_sp is not None and float(new_cp) > float(eff_sp) + 1e-9:
        return _check_price_result(
            item_name, "cp", old_cp, new_cp, reason="cp_above_sp", other_sp=eff_sp,
            incoming=incoming,
        )
    if touch_sp and eff_cp is not None and float(new_sp) < float(eff_cp) - 1e-9:
        return _check_price_result(
            item_name, "sp", old_sp, new_sp, reason="sp_below_cp", other_cp=eff_cp,
        )
    if touch_cp and _price_set(old_cp):
        old = float(old_cp)
        fresh = float(new_cp)
        if fresh > old * 2 + 1e-9 or fresh < old / 2 - 1e-9:
            return _check_price_result(item_name, "cp", old_cp, new_cp, reason="jump", incoming=incoming)
    if touch_sp and _price_set(old_sp):
        old = float(old_sp)
        fresh = float(new_sp)
        if fresh > old * 2 + 1e-9 or fresh < old / 2 - 1e-9:
            return _check_price_result(item_name, "sp", old_sp, new_sp, reason="jump")
    return None


def _check_price_result(item_name, field, old_value, new_value, reason, other_cp=None, other_sp=None,
                        incoming=False):
    name = item_name or "Saaman"
    new_n = _num(new_value)
    old_n = _num(old_value) if old_value is not None and _price_set(old_value) else None
    if incoming and field == "cp" and reason == "cp_above_sp":
        # New stock at this rate (the cost price itself becomes an average).
        message = (
            f"{name} ka naya maal ₹{new_n} ek ka aaya hai, jo bechne ke daam "
            f"₹{_num(other_sp)} se zyada hai. Sahi hai?"
        )
    elif incoming and field == "cp" and reason == "jump":
        message = f"{name} ka naya maal ₹{new_n} ek ka aaya hai (abhi kharid daam ₹{old_n} hai). Sahi hai?"
    elif reason == "cp_above_sp":
        sp_n = _num(other_sp)
        if old_n is not None:
            message = (
                f"{name} ka kharid daam ₹{old_n} se ₹{new_n} ho jayega, "
                f"aur bechne ka daam ₹{sp_n} hai. Sahi hai?"
            )
        else:
            message = (
                f"{name} ka kharid daam ₹{new_n} ho jayega, "
                f"aur bechne ka daam ₹{sp_n} hai. Sahi hai?"
            )
    elif reason == "sp_below_cp":
        cp_n = _num(other_cp)
        if old_n is not None:
            message = (
                f"{name} ka bechne ka daam ₹{old_n} se ₹{new_n} ho jayega, "
                f"aur kharid daam ₹{cp_n} hai. Sahi hai?"
            )
        else:
            message = (
                f"{name} ka bechne ka daam ₹{new_n} ho jayega, "
                f"aur kharid daam ₹{cp_n} hai. Sahi hai?"
            )
    else:
        kind = "kharid daam" if field == "cp" else "bechne ka daam"
        message = f"{name} ka {kind} ₹{old_n} se ₹{new_n} ho jayega. Sahi hai?"
    return {
        "status": "check_price",
        "item": name,
        "field": field,
        "old": old_n,
        "new": new_n,
        "message": message,
        "question": message,
    }


def _paid(body: dict):
    if not _provided(body, "paid") or not isinstance(body.get("paid"), str):
        return None
    paid = body["paid"].strip().lower()
    if paid not in ("paid", "baaki"):
        return None
    return paid


def save_sale(conn, body) -> dict:
    body = _body(body)
    item_name = _text(body.get("item"))
    if not item_name:
        return _ask("item", "Kaunsa saaman?")
    qty = _positive(body.get("qty"))
    if qty is None:
        return _ask("qty", f"Kitne {item_name}?")
    item = _find(conn, "items", item_name)
    if item is None:
        return _unknown("item", item_name)
    unit, set_sp, problem = _selling_price(body, item)
    if problem:
        return problem
    cp, set_cp, problem = _cost_price(body, item)
    if problem:
        return problem
    mode, problem = _mode(body)
    if problem:
        return problem
    if _short(item["qty"], qty):
        return _not_enough(item["name"], item["qty"], qty)
    if not _accept_price_ok(body):
        problem = _guard_price_change(
            item["name"], item["cp"], item["sp"],
            new_cp=cp if set_cp else None, new_sp=unit if set_sp else None,
            set_cp=set_cp, set_sp=set_sp,
        )
        if problem:
            return problem

    _set_prices(conn, item["id"], sp=unit if set_sp else None, cp=cp if set_cp else None)
    change = _apply_stock(conn, item["id"], item["name"], item["qty"], -qty)
    amount = money(unit * qty)
    cur = conn.execute(
        """
        INSERT INTO sales (item_id, qty, amount, cp_at_sale, mode, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (item["id"], qty, amount, cp, mode, _now()),
    )
    return _saved(
        "sales",
        cur.lastrowid,
        f"{_fmt(qty)} {item['name']} {mode} mein becha, {_fmt(amount)} rupaye.",
        [change],
    )


def save_udhaar_gave(conn, body) -> dict:
    body = _body(body)
    customer_name = _text(body.get("customer"))
    if not customer_name:
        return _ask("customer", "Kiska udhaar?")
    item_name = _text(body.get("item"))
    if not item_name:
        return _ask("item", "Kaunsa saaman?")
    qty = _positive(body.get("qty"))
    if qty is None:
        return _ask("qty", f"Kitne {item_name}?")
    item = _find(conn, "items", item_name)
    if item is None:
        return _unknown("item", item_name)
    unit, set_sp, problem = _selling_price(body, item)
    if problem:
        return problem
    cp, set_cp, problem = _cost_price(body, item)
    if problem:
        return problem
    if _short(item["qty"], qty):
        return _not_enough(item["name"], item["qty"], qty, verb="dena")
    if not _accept_price_ok(body):
        problem = _guard_price_change(
            item["name"], item["cp"], item["sp"],
            new_cp=cp if set_cp else None, new_sp=unit if set_sp else None,
            set_cp=set_cp, set_sp=set_sp,
        )
        if problem:
            return problem

    customer = _find(conn, "customers", customer_name)
    if customer is None:
        cur = conn.execute(
            "INSERT INTO customers (name) VALUES (?)",
            (customer_name,),
        )
        customer_id = cur.lastrowid
        customer_name = customer_name
    else:
        customer_id = customer["id"]
        customer_name = customer["name"]

    _set_prices(conn, item["id"], sp=unit if set_sp else None, cp=cp if set_cp else None)
    change = _apply_stock(conn, item["id"], item["name"], item["qty"], -qty)
    amount = money(unit * qty)
    cost = money(cp * qty)
    cur = conn.execute(
        """
        INSERT INTO udhaar (
          customer_id, type, item_id, qty, amount, cost, note, created_at
        ) VALUES (?, 'gave', ?, ?, ?, ?, ?, ?)
        """,
        (customer_id, item["id"], qty, amount, cost, _note(body), _now()),
    )
    return _saved(
        "udhaar",
        cur.lastrowid,
        f"{customer_name} ko {_fmt(qty)} {item['name']} udhaar diya, {_fmt(amount)} rupaye.",
        [change],
    )


def _against_id(body: dict, missing: str = "Ye udhaar is customer ka nahi hai."):
    if not _provided(body, "against_id"):
        return None, None
    raw = body.get("against_id")
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return None, None
    if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
        return None, _ask("against_id", missing)
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return None, _ask("against_id", missing)
    if number <= 0:
        return None, _ask("against_id", missing)
    return number, None


def save_udhaar_got(conn, body) -> dict:
    body = _body(body)
    customer_name = _text(body.get("customer"))
    if not customer_name:
        return _ask("customer", "Kiska udhaar?")
    amount = _positive(body.get("amount"))
    if amount is None:
        return _ask("amount", "Kitne rupaye?")
    customer = _find(conn, "customers", customer_name)
    if customer is None:
        return _unknown("customer", customer_name)
    amount = money(amount)
    before = customer_detail(conn, customer["id"])
    against_id, problem = _against_id(body)
    if problem:
        return problem
    if against_id is not None:
        match = None
        for row in before["rows"]:
            if row["id"] == against_id:
                match = row
                break
        if match is None:
            return _ask("against_id", "Ye udhaar is customer ka nahi hai.")
        if amount > float(match["baaki"]) + 1e-9:
            return _ask("amount", f"Is udhaar mein sirf ₹{_fmt(match['baaki'])} baaki hai.")
    else:
        total_baaki = money(sum(row["baaki"] for row in before["rows"]))
        if amount > float(total_baaki) + 1e-9:
            if total_baaki <= 0:
                return _ask("amount", f"{customer['name']} ka koi baaki nahi hai.")
            return _ask("amount", f"{customer['name']} ka kul baaki sirf ₹{_fmt(total_baaki)} hai.")
    cur = conn.execute(
        """
        INSERT INTO udhaar (customer_id, type, amount, cost, note, created_at, against_id)
        VALUES (?, 'got', ?, 0, ?, ?, ?)
        """,
        (customer["id"], amount, _note(body), _now(), against_id),
    )
    after = customer_detail(conn, customer["id"])
    before_by = {row["id"]: row for row in before["rows"]}
    changes = []
    parts = []
    moved = sorted(after["rows"], key=lambda row: (row.get("created_at") or "", row["id"]))
    for row in moved:
        old = before_by.get(row["id"])
        old_status = old["status"] if old else None
        old_mila = old["mila"] if old else 0
        if old_status != row["status"]:
            changes.append({
                "what": "udhaar",
                "id": row["id"],
                "name": udhaar_move_label(row.get("item_name"), row.get("created_at")),
                "from": old_status,
                "to": row["status"],
            })
        delta = money(row["mila"] - old_mila)
        if delta > 0:
            label = udhaar_move_label(row.get("item_name"), row.get("created_at"))
            if row["status"] == "pura":
                parts.append(f"{label} pura mila")
            else:
                parts.append(f"{label} ₹{_fmt(delta)} mila")
    message = f"{customer['name']} se ₹{_fmt(amount)} mile"
    if parts:
        message += ": " + ", ".join(parts) + "."
    else:
        message += "."
    return _saved("udhaar", cur.lastrowid, message, changes)


def _purchase_cost(body: dict, item, qty: float, item_name: str):
    question = f"{item_name} ek ka kharidne ka daam kitna?"
    if _provided(body, "cost"):
        cost = _positive(body.get("cost"))
        if cost is None:
            return None, None, _ask("cp", question)
        total = money(cost)
        return total, money(total / qty), None
    if _provided(body, "rate"):
        rate = _positive(body.get("rate"))
        if rate is None:
            return None, None, _ask("cp", question)
        unit = money(rate)
        return money(unit * qty), unit, None
    if _provided(body, "price"):
        price = _positive(body.get("price"))
        if price is None:
            return None, None, _ask("cp", question)
        unit = money(price)
        return money(unit * qty), unit, None
    if _provided(body, "cp"):
        unit = _positive(body.get("cp"))
        if unit is None:
            return None, None, _ask("cp", question)
        unit = money(unit)
        return money(unit * qty), unit, None
    if item is not None and item["cp"] is not None and float(item["cp"]) > 0:
        unit = money(item["cp"])
        return money(unit * qty), unit, None
    return None, None, _ask("cp", question)


def save_purchase(conn, body) -> dict:
    body = _body(body)
    supplier_name = _text(body.get("supplier"))
    if not supplier_name:
        return _ask("supplier", "Kis supplier se?")
    item_name = _text(body.get("item"))
    if not item_name:
        return _ask("item", "Kaunsa saaman?")
    qty = _positive(body.get("qty"))
    if qty is None:
        return _ask("qty", f"Kitne {item_name}?")
    paid = _paid(body)
    if paid is None:
        return _ask("paid", "Paise de diye ya baaki?")
    item = _find(conn, "items", item_name)
    label = item["name"] if item is not None else item_name
    total, unit_cp, problem = _purchase_cost(body, item, qty, label)
    if problem:
        return problem
    new_sp = None
    if _provided(body, "sp"):
        new_sp = _positive(body.get("sp"))
        if new_sp is None:
            return _ask("sp", f"{label} ek ka bechne ka daam kitna?")
        new_sp = money(new_sp)

    supplier = _find(conn, "suppliers", supplier_name)
    if supplier is None:
        cur = conn.execute(
            "INSERT INTO suppliers (name) VALUES (?)",
            (supplier_name,),
        )
        supplier_id = cur.lastrowid
    else:
        supplier_id = supplier["id"]
        supplier_name = supplier["name"]

    if item is None:
        if not _accept_price_ok(body):
            problem = _guard_price_change(
                item_name, None, None, new_cp=unit_cp, new_sp=new_sp,
                set_cp=True, set_sp=new_sp is not None,
            )
            if problem:
                return problem
        cur = conn.execute(
            "INSERT INTO items (name, qty, supplier_id) VALUES (?, 0, ?)",
            (item_name, supplier_id),
        )
        item_id = cur.lastrowid
        before = 0
        stored_name = item_name
    else:
        if not _accept_price_ok(body):
            problem = _guard_price_change(
                item["name"], item["cp"], item["sp"],
                new_cp=unit_cp, new_sp=new_sp, set_cp=True, set_sp=new_sp is not None,
                incoming=True,
            )
            if problem:
                return problem
        item_id = item["id"]
        before = item["qty"]
        stored_name = item["name"]
        if item["supplier_id"] is None:
            conn.execute(
                "UPDATE items SET supplier_id = ? WHERE id = ? AND supplier_id IS NULL",
                (supplier_id, item_id),
            )

    old_cp = None if item is None else item["cp"]
    average_cp = average_cost(before, old_cp, qty, unit_cp)
    conn.execute("UPDATE items SET cp = ? WHERE id = ?", (average_cp, item_id))
    if new_sp is not None:
        conn.execute("UPDATE items SET sp = ? WHERE id = ?", (new_sp, item_id))
    change = _apply_stock(conn, item_id, stored_name, before, qty)
    cur = conn.execute(
        """
        INSERT INTO purchases (supplier_id, item_id, qty, cost, paid, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (supplier_id, item_id, qty, total, paid, _now()),
    )
    return _saved(
        "purchases",
        cur.lastrowid,
        f"{supplier_name} se {_fmt(qty)} {stored_name} kharida, {_fmt(total)} rupaye "
        f"({_fmt(unit_cp)} ek ka), {paid}."
        + (f" Average kharid daam ab {_fmt(average_cp)}." if _different(average_cp, unit_cp) else "")
        + (f" Bechne ka daam {_fmt(new_sp)}." if new_sp is not None else ""),
        [change],
    )


def average_cost(old_qty, old_cp, new_qty, new_cp):
    """Cost price after new stock comes in: the average of what is now on the shelf.
    10 old @ 25 + 20 new @ 28 -> (250 + 560) / 30 = 27."""
    old_qty = float(old_qty or 0)
    if old_cp is None or float(old_cp) <= 0 or old_qty <= 0:
        return money(new_cp)
    total_qty = old_qty + float(new_qty)
    if total_qty <= 0:
        return money(new_cp)
    return money((old_qty * float(old_cp) + float(new_qty) * float(new_cp)) / total_qty)


def save_supplier_payment(conn, body) -> dict:
    body = _body(body)
    supplier_name = _text(body.get("supplier"))
    if not supplier_name:
        return _ask("supplier", "Kis supplier se?")
    amount = _positive(body.get("amount"))
    if amount is None:
        return _ask("amount", "Kitne rupaye?")
    supplier = _find(conn, "suppliers", supplier_name)
    if supplier is None:
        return _unknown("supplier", supplier_name)
    amount = money(amount)
    before = supplier_detail(conn, supplier["id"])
    wrong = "Ye kharid is supplier ki nahi hai."
    against_id, problem = _against_id(body, wrong)
    if problem:
        return problem
    if against_id is not None:
        match = None
        for row in before["purchases"]:
            if row["id"] == against_id:
                match = row
                break
        if match is None:
            return _ask("against_id", wrong)
        if amount > float(match["baaki"]) + 1e-9:
            return _ask("amount", f"Is kharid mein sirf ₹{_fmt(match['baaki'])} baaki hai.")
    else:
        total_baaki = money(sum(row["baaki"] for row in before["purchases"]))
        if amount > float(total_baaki) + 1e-9:
            if total_baaki <= 0:
                return _ask("amount", f"{supplier['name']} ka koi baaki nahi hai.")
            return _ask("amount", f"{supplier['name']} ka kul baaki sirf ₹{_fmt(total_baaki)} hai.")
    cur = conn.execute(
        """
        INSERT INTO supplier_payments (supplier_id, amount, note, created_at, against_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        (supplier["id"], amount, _note(body), _now(), against_id),
    )
    after = supplier_detail(conn, supplier["id"])
    before_by = {row["id"]: row for row in before["purchases"]}
    changes = []
    parts = []
    moved = sorted(after["purchases"], key=lambda row: (row.get("created_at") or "", row["id"]))
    for row in moved:
        old = before_by.get(row["id"])
        old_status = old["status"] if old else None
        old_diya = old["diya"] if old else 0
        if old_status != row["status"]:
            changes.append({
                "what": "kharid",
                "id": row["id"],
                "name": udhaar_move_label(row.get("item_name"), row.get("created_at")),
                "from": old_status,
                "to": row["status"],
            })
        delta = money(row["diya"] - old_diya)
        if delta > 0:
            label = udhaar_move_label(row.get("item_name"), row.get("created_at"))
            if row["status"] == "pura":
                parts.append(f"{label} pura chuk gaya")
            else:
                parts.append(f"{label} ₹{_fmt(delta)} chuka")
    message = f"{supplier['name']} ko ₹{_fmt(amount)} diye"
    if parts:
        message += ": " + ", ".join(parts) + "."
    else:
        message += "."
    return _saved("supplier_payments", cur.lastrowid, message, changes)


def save_expense(conn, body) -> dict:
    body = _body(body)
    category = _text(body.get("category"))
    if not category:
        return _ask("category", "Kis cheez ka kharcha?")
    amount = _positive(body.get("amount"))
    if amount is None:
        return _ask("amount", "Kitne rupaye?")
    amount = money(amount)
    cur = conn.execute(
        """
        INSERT INTO expenses (category, amount, note, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (category, amount, _note(body), _now()),
    )
    return _saved(
        "expenses",
        cur.lastrowid,
        f"{category} ka kharcha {_fmt(amount)} rupaye.",
        [],
    )


def save_return(conn, body) -> dict:
    body = _body(body)
    item_name = _text(body.get("item"))
    if not item_name:
        return _ask("item", "Kaunsa saaman?")
    qty = _positive(body.get("qty"))
    if qty is None:
        return _ask("qty", f"Kitne {item_name}?")
    item = _find(conn, "items", item_name)
    if item is None:
        return _unknown("item", item_name)
    sold, allowed = _return_room(conn, item["id"], _return_id(body))
    if qty > allowed + 1e-9:
        return _too_many_returns(item["name"], sold, allowed, qty)

    lead = ""
    customer_name = _text(body.get("customer"))
    if customer_name:
        customer = _find(conn, "customers", customer_name)
        if customer is None:
            return _unknown("customer", customer_name)
        cut = _return_from_udhaar(conn, body, customer, item, qty)
        if cut is not None:
            return cut
        lead = f"{customer['name']} ka is saaman ka baaki udhaar nahi mila, isliye paise wapas: "

    prior = _prior_sale_for_return(conn, item["id"])
    refund = None
    if _provided(body, "amount"):
        refund = _positive(body.get("amount"))
        if refund is None:
            return _ask("amount", f"{item['name']} wapas pe kitne rupaye dena hai?")
    elif _provided(body, "total"):
        refund = _positive(body.get("total"))
        if refund is None:
            return _ask("amount", f"{item['name']} wapas pe kitne rupaye dena hai?")

    if refund is not None:
        amount = money(refund)
    elif prior is not None:
        amount = money(prior["unit_price"] * qty)
    elif item["sp"] is not None and float(item["sp"]) > 0:
        amount = money(float(item["sp"]) * qty)
    else:
        return _ask("amount", f"{item['name']} wapas pe kitne rupaye dena hai?")

    if prior is not None:
        cost = money(prior["unit_cost"] * qty)
    elif item["cp"] is not None and float(item["cp"]) > 0:
        cost = money(float(item["cp"]) * qty)
    else:
        cost = money(0)

    change = _apply_stock(conn, item["id"], item["name"], item["qty"], qty)
    cur = conn.execute(
        """
        INSERT INTO returns (item_id, qty, amount, cost, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (item["id"], qty, amount, cost, _note(body), _now()),
    )
    return _saved(
        "returns",
        cur.lastrowid,
        f"{lead}{_fmt(qty)} {item['name']} wapas aaya, {_fmt(amount)} rupaye.",
        [change],
    )


def _return_from_udhaar(conn, body, customer, item, qty):
    """Item came back from a customer who still owes for it: lower that customer's udhaar
    instead of giving money back. If the item is worth more than what is still owed on it,
    the owed part is cut from udhaar and only the extra is given back in cash.
    Returns None when this customer owes nothing for this item."""
    detail = customer_detail(conn, customer["id"])
    rows = sorted(
        (detail or {}).get("rows") or [],
        key=lambda row: (row.get("created_at") or "", row["id"]),
        reverse=True,
    )
    spoken = None
    if _provided(body, "amount"):
        spoken = _positive(body.get("amount"))
    elif _provided(body, "total"):
        spoken = _positive(body.get("total"))
    for row in rows:
        if row.get("item_name") != item["name"]:
            continue
        have = float(row.get("qty") or 0)
        baaki = float(row.get("baaki") or 0)
        if have + 1e-9 < qty or baaki <= 0 or have <= 0:
            continue
        unit = float(row["amount"]) / have
        unit_cost = float(row.get("cost") or 0) / have
        value = money(spoken if spoken is not None else unit * qty)
        full_cost = money(unit_cost * qty)
        cut = money(min(value, baaki))
        cash = money(value - cut)
        cut_cost = money(full_cost * (cut / value)) if value > 0 else 0
        change = _apply_stock(conn, item["id"], item["name"], item["qty"], qty)
        cur = conn.execute(
            """
            INSERT INTO returns (item_id, qty, amount, cost, note, created_at, udhaar_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item["id"], qty, cut, cut_cost, _note(body), _now(), row["id"]),
        )
        first_id = cur.lastrowid
        if cash > 0:
            # The extra beyond what was owed is a normal cash refund (qty already counted above).
            conn.execute(
                """
                INSERT INTO returns (item_id, qty, amount, cost, note, created_at)
                VALUES (?, 0, ?, ?, ?, ?)
                """,
                (item["id"], cash, money(full_cost - cut_cost), _note(body), _now()),
            )
        left = money(max(float(detail.get("balance") or 0) - cut, 0))
        message = (
            f"{_fmt(qty)} {item['name']} wapas aaya. {customer['name']} ke udhaar se "
            f"{_fmt(cut)} rupaye kam."
        )
        if cash > 0:
            message += f" Baaki {_fmt(cash)} rupaye cash wapas diye."
        message += f" Ab {customer['name']} pe {_fmt(left)} rupaye baaki."
        return _saved("returns", first_id, message, [change])
    return None

def _prior_sale_for_return(conn, item_id: int):
    """Most recent sale of this item, else most recent udhaar gave. Unit price and cost."""
    sale = conn.execute(
        """
        SELECT qty, amount, cp_at_sale
        FROM sales
        WHERE item_id = ? AND qty > 0
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (item_id,),
    ).fetchone()
    if sale is not None:
        qty = float(sale["qty"])
        return {
            "unit_price": float(sale["amount"]) / qty,
            "unit_cost": float(sale["cp_at_sale"] or 0),
        }
    gave = conn.execute(
        """
        SELECT qty, amount, cost
        FROM udhaar
        WHERE type = 'gave' AND item_id = ? AND qty IS NOT NULL AND qty > 0
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (item_id,),
    ).fetchone()
    if gave is None:
        return None
    qty = float(gave["qty"])
    return {
        "unit_price": float(gave["amount"]) / qty,
        "unit_cost": float(gave["cost"] or 0) / qty,
    }


def _delete_sale(conn, row_id: int):
    row = conn.execute(
        """
        SELECT s.qty, i.id AS item_id, i.name AS item_name, i.qty AS stock
        FROM sales s
        JOIN items i ON i.id = s.item_id
        WHERE s.id = ?
        """,
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    change = _apply_stock(conn, row["item_id"], row["item_name"], row["stock"], row["qty"])
    conn.execute("DELETE FROM sales WHERE id = ?", (row_id,))
    return _deleted(
        "sales",
        row_id,
        f"Sale hata di, {_fmt(row['qty'])} {row['item_name']} stock mein wapas.",
        [change],
    )


def _delete_udhaar(conn, row_id: int):
    row = conn.execute(
        """
        SELECT u.type, u.qty, u.amount, u.item_id, u.customer_id,
               c.name AS customer_name, i.name AS item_name, i.qty AS stock
        FROM udhaar u
        JOIN customers c ON c.id = u.customer_id
        LEFT JOIN items i ON i.id = u.item_id
        WHERE u.id = ?
        """,
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    if row["type"] == "gave":
        came_back = conn.execute(
            "SELECT COUNT(*) AS n FROM returns WHERE udhaar_id = ?", (row_id,)
        ).fetchone()["n"]
        if came_back:
            return _blocked(
                "Is udhaar ka kuch saaman wapas aa chuka hai. Pehle Wapas wali entry hatao."
            )
        detail = customer_detail(conn, row["customer_id"])
        for entry in (detail or {}).get("rows") or []:
            if entry["id"] == row_id and float(entry.get("mila") or 0) > 0:
                return _blocked(
                    f"Is udhaar pe ₹{_fmt(entry['mila'])} mil chuke hain. "
                    "Pehle 'paise mile' wali entry hatao."
                )
    if row["type"] == "gave" and row["item_id"] is not None and row["qty"]:
        change = _apply_stock(
            conn, row["item_id"], row["item_name"], row["stock"], row["qty"]
        )
        message = (
            f"Udhaar hata diya, {_fmt(row['qty'])} {row['item_name']} stock mein wapas."
        )
        changes = [change]
    elif row["type"] == "got":
        message = f"{row['customer_name']} se mile ₹{_fmt(row['amount'])} hata diye."
        changes = []
    else:
        message = f"{row['customer_name']} ka {_fmt(row['amount'])} rupaye udhaar hata diya."
        changes = []
    if row["type"] == "gave":
        conn.execute(
            "UPDATE udhaar SET against_id = NULL WHERE against_id = ?",
            (row_id,),
        )
    conn.execute("DELETE FROM udhaar WHERE id = ?", (row_id,))
    return _deleted("udhaar", row_id, message, changes)


def _delete_purchase(conn, row_id: int):
    row = conn.execute(
        """
        SELECT p.qty, p.cost, p.supplier_id, i.id AS item_id, i.name AS item_name,
               i.qty AS stock, i.cp AS item_cp
        FROM purchases p
        JOIN items i ON i.id = p.item_id
        WHERE p.id = ?
        """,
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    detail = supplier_detail(conn, row["supplier_id"])
    for entry in (detail or {}).get("purchases") or []:
        if entry["id"] == row_id and entry.get("status") != "paid" and float(entry.get("diya") or 0) > 0:
            return _blocked(
                f"Is kharid pe ₹{_fmt(entry['diya'])} de chuke hain. "
                "Pehle 'paise diye' wali entry hatao."
            )
    if float(row["stock"]) + 1e-9 < float(row["qty"]):
        return _blocked("Ye maal bik chuka hai, purchase delete nahi ho sakti.")
    change = _apply_stock(conn, row["item_id"], row["item_name"], row["stock"], -float(row["qty"]))
    conn.execute(
        "UPDATE supplier_payments SET against_id = NULL WHERE against_id = ?",
        (row_id,),
    )
    conn.execute("DELETE FROM purchases WHERE id = ?", (row_id,))
    changes = [change]
    message = f"Purchase hata di, {_fmt(row['qty'])} {row['item_name']} stock se kam."
    restored = _restore_cp_after_delete(conn, row)
    if restored is not None:
        changes.append(restored)
        message += f" Kharid daam wapas ₹{restored['to']}."
    return _deleted("purchases", row_id, message, changes)


def _restore_cp_after_delete(conn, row):
    """Take the deleted purchase back out of the average cost price.
    Shelf before delete: S items at cost C. Remove q items bought at rate r:
    new cost = (S*C - q*r) / (S - q). If nothing is left, use the latest remaining purchase."""
    qty = float(row["qty"] or 0)
    if qty <= 0 or row["item_cp"] is None:
        return None
    rate = float(row["cost"] or 0) / qty
    shelf = float(row["stock"] or 0)
    current = float(row["item_cp"])
    new_cp = None
    if shelf - qty > 1e-9:
        value = shelf * current - qty * rate
        if value > 0:
            new_cp = money(value / (shelf - qty))
    if new_cp is None:
        latest = conn.execute(
            """
            SELECT qty, cost FROM purchases
            WHERE item_id = ? AND qty > 0
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (row["item_id"],),
        ).fetchone()
        if latest is None:
            return None
        new_cp = money(float(latest["cost"] or 0) / float(latest["qty"]))
    if not _different(new_cp, current):
        return None
    conn.execute("UPDATE items SET cp = ? WHERE id = ?", (new_cp, row["item_id"]))
    return {"what": "cp", "name": row["item_name"], "from": _show(current), "to": _show(new_cp)}

def _delete_return(conn, row_id: int):
    row = conn.execute(
        """
        SELECT r.qty, r.udhaar_id, r.created_at, i.id AS item_id, i.name AS item_name, i.qty AS stock
        FROM returns r
        JOIN items i ON i.id = r.item_id
        WHERE r.id = ?
        """,
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    if float(row["stock"]) + 1e-9 < float(row["qty"]):
        return _blocked("Ye maal bik chuka hai, return delete nahi ho sakti.")
    change = _apply_stock(conn, row["item_id"], row["item_name"], row["stock"], -float(row["qty"]))
    conn.execute("DELETE FROM returns WHERE id = ?", (row_id,))
    if row["udhaar_id"] is not None:
        # The cash part of the same return (when it was worth more than what was owed).
        conn.execute(
            """
            DELETE FROM returns
            WHERE item_id = ? AND qty = 0 AND udhaar_id IS NULL AND created_at = ?
            """,
            (row["item_id"], row["created_at"]),
        )
    return _deleted(
        "returns",
        row_id,
        f"Return hata diya, {_fmt(row['qty'])} {row['item_name']} stock se kam.",
        [change],
    )


def _delete_supplier_payment(conn, row_id: int):
    row = conn.execute(
        """
        SELECT p.amount, s.name AS supplier_name
        FROM supplier_payments p
        JOIN suppliers s ON s.id = p.supplier_id
        WHERE p.id = ?
        """,
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM supplier_payments WHERE id = ?", (row_id,))
    return _deleted(
        "supplier_payments",
        row_id,
        f"{row['supplier_name']} ka {_fmt(row['amount'])} rupaye payment hata diya.",
        [],
    )


def _delete_expense(conn, row_id: int):
    row = conn.execute(
        "SELECT category, amount FROM expenses WHERE id = ?",
        (row_id,),
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM expenses WHERE id = ?", (row_id,))
    return _deleted(
        "expenses",
        row_id,
        f"{row['category']} ka {_fmt(row['amount'])} rupaye kharcha hata diya.",
        [],
    )


_DELETE = {
    "sales": _delete_sale,
    "udhaar": _delete_udhaar,
    "purchases": _delete_purchase,
    "supplier_payments": _delete_supplier_payment,
    "expenses": _delete_expense,
    "returns": _delete_return,
}


def delete_ledger(conn, table: str, row_id: int):
    handler = _DELETE.get(table)
    if handler is None:
        return None
    return handler(conn, row_id)


def _sent(body: dict, key: str) -> bool:
    return key in body and body[key] is not None


def _non_negative(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")) or number < 0:
        return None
    return number


_ITEM_NUMBER_QUESTIONS = {
    "cp": "Kharidne ka daam kitna?",
    "sp": "Bechne ka daam kitna?",
    "qty": "Kitna stock?",
    "low_alert": "Kam stock ki limit kitni?",
}


def _item_number(body: dict, key: str, as_money: bool):
    if not _sent(body, key):
        return False, None, None
    number = _non_negative(body.get(key))
    if number is None:
        return True, None, _ask(key, _ITEM_NUMBER_QUESTIONS[key])
    if as_money:
        number = money(number)
    else:
        number = round(number, 4)
    return True, number, None


def _exists(item) -> dict:
    return {
        "status": "exists",
        "id": item["id"],
        "question": f"{item['name']} pehle se hai.",
    }


def _show(value):
    if value is None or isinstance(value, str):
        return value
    return _num(value)


def _different(before, after) -> bool:
    if isinstance(before, str) or isinstance(after, str):
        return before != after
    if before is None or after is None:
        return before is not after
    return _num(before) != _num(after)


def _link_supplier(conn, body):
    if "supplier" not in body or body.get("supplier") is None:
        return None, False
    name = _text(body.get("supplier"))
    if not name:
        return None, True
    found = _find(conn, "suppliers", name)
    if found is not None:
        return found["id"], True
    cur = conn.execute("INSERT INTO suppliers (name) VALUES (?)", (name,))
    return cur.lastrowid, True


def _supplier_name(conn, supplier_id):
    if supplier_id is None:
        return None
    row = conn.execute("SELECT name FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    return None if row is None else row["name"]


def create_item(conn, body) -> dict:
    body = _body(body)
    name = _text(body.get("name")) if _sent(body, "name") or "name" in body else None
    if not name:
        return _ask("name", "Saaman ka naam?")
    existing = _find(conn, "items", name)
    if existing is not None:
        return _exists(existing)

    values = {"cp": None, "sp": None, "qty": 0, "low_alert": 5}
    for key, as_money in (("cp", True), ("sp", True), ("qty", False), ("low_alert", False)):
        sent, number, problem = _item_number(body, key, as_money)
        if problem:
            return problem
        if sent:
            values[key] = number

    if not _accept_price_ok(body):
        problem = _guard_price_change(
            name, None, None,
            new_cp=values["cp"], new_sp=values["sp"],
            set_cp=values["cp"] is not None, set_sp=values["sp"] is not None,
        )
        if problem:
            return problem

    supplier_id, _sent_supplier = _link_supplier(conn, body)
    cur = conn.execute(
        """
        INSERT INTO items (name, qty, cp, sp, low_alert, supplier_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (name, values["qty"], values["cp"], values["sp"], values["low_alert"], supplier_id),
    )
    return {
        "status": "saved",
        "table": "items",
        "id": cur.lastrowid,
        "message": f"{name} add ho gaya.",
    }


def update_item(conn, item_id: int, body):
    body = _body(body)
    item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        return None

    new_name = item["name"]
    if _sent(body, "name") or "name" in body:
        renamed = _text(body.get("name"))
        if not renamed:
            return _ask("name", "Saaman ka naam?")
        other = _find(conn, "items", renamed)
        if other is not None and other["id"] != item["id"]:
            return _exists(other)
        new_name = renamed

    updates = {}
    for key, as_money in (("cp", True), ("sp", True), ("qty", False), ("low_alert", False)):
        sent, number, problem = _item_number(body, key, as_money)
        if problem:
            return problem
        if sent:
            updates[key] = number

    if not _accept_price_ok(body):
        problem = _guard_price_change(
            new_name, item["cp"], item["sp"],
            new_cp=updates.get("cp"), new_sp=updates.get("sp"),
            set_cp="cp" in updates, set_sp="sp" in updates,
        )
        if problem:
            return problem

    changes = []
    if new_name != item["name"]:
        changes.append(
            {"what": "name", "name": new_name, "from": item["name"], "to": new_name}
        )
    for key in ("cp", "sp", "qty", "low_alert"):
        if key not in updates or not _different(item[key], updates[key]):
            continue
        changes.append(
            {
                "what": key,
                "name": new_name,
                "from": _show(item[key]),
                "to": _show(updates[key]),
            }
        )

    sets = []
    params = []
    if new_name != item["name"]:
        sets.append("name = ?")
        params.append(new_name)
    for key in ("cp", "sp", "qty", "low_alert"):
        if key in updates and _different(item[key], updates[key]):
            sets.append(f"{key} = ?")
            params.append(updates[key])
    supplier_id, sent_supplier = _link_supplier(conn, body)
    if sent_supplier and item["supplier_id"] != supplier_id:
        changes.append({
            "what": "supplier",
            "name": new_name,
            "from": _supplier_name(conn, item["supplier_id"]),
            "to": _supplier_name(conn, supplier_id),
        })
        sets.append("supplier_id = ?")
        params.append(supplier_id)
    if sets:
        params.append(item_id)
        conn.execute(f"UPDATE items SET {', '.join(sets)} WHERE id = ?", params)

    return {
        "status": "saved",
        "table": "items",
        "id": item_id,
        "message": f"{new_name} update ho gaya.",
        "changes": changes,
    }
