from decimal import Decimal, ROUND_HALF_UP

from app.db import now_ist

TWOPLACES = Decimal("0.01")


def money(value) -> float:
    if value is None:
        value = 0
    amount = Decimal(str(value)).quantize(TWOPLACES, rounding=ROUND_HALF_UP)
    return float(amount)


def today_str() -> str:
    return now_ist().strftime("%Y-%m-%d")


def _day_clause(column: str = "created_at") -> str:
    return f"{column} LIKE ? || '%'"


def _created_clause(column: str, window) -> tuple:
    if not window or window[0] == "all":
        return "1 = 1", ()
    if window[0] == "day":
        return f"{column} LIKE ? || '%'", (window[1],)
    return (
        f"substr({column}, 1, 10) >= ? AND substr({column}, 1, 10) <= ?",
        (window[1], window[2]),
    )


def _has(value, needle: str) -> bool:
    return needle.casefold() in str(value or "").casefold()


def _in_window(created_at, window) -> bool:
    if not window or window[0] == "all":
        return True
    day = str(created_at or "")[:10]
    if window[0] == "day":
        return day == window[1]
    if window[0] == "span":
        return window[1] <= day <= window[2]
    return True


def _unit_price(amount, qty):
    if qty is None:
        return None
    try:
        count = float(qty)
    except (TypeError, ValueError):
        return None
    if count == 0:
        return None
    return money(float(amount) / count)


def page_rows(rows: list, limit, offset: int = 0):
    total = len(rows)
    if limit is None:
        return list(rows), total, False
    start = 0 if offset is None else offset
    return rows[start:start + limit], total, start + limit < total


def sales_for_date(conn, day: str) -> dict:
    row = conn.execute(
        f"""
        SELECT
          COALESCE(SUM(amount), 0) AS total,
          COALESCE(SUM(CASE WHEN mode = 'cash' THEN amount ELSE 0 END), 0) AS cash,
          COALESCE(SUM(CASE WHEN mode = 'upi' THEN amount ELSE 0 END), 0) AS upi,
          COUNT(*) AS count
        FROM sales
        WHERE {_day_clause()}
        """,
        (day,),
    ).fetchone()
    return {
        "total": money(row["total"]),
        "cash": money(row["cash"]),
        "upi": money(row["upi"]),
        "count": row["count"],
    }


def sales_today(conn) -> dict:
    return sales_for_date(conn, today_str())


def sales_list(conn, window, q: str | None = None) -> list:
    clause, params = _created_clause("s.created_at", window)
    rows = conn.execute(
        f"""
        SELECT
          s.id, s.item_id, i.name AS item_name, s.qty, s.amount,
          s.cp_at_sale, s.mode, s.created_at
        FROM sales s
        JOIN items i ON i.id = s.item_id
        WHERE {clause}
        ORDER BY s.created_at DESC, s.id DESC
        """,
        params,
    ).fetchall()
    listed = [
        {
            "id": row["id"],
            "item_id": row["item_id"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "amount": money(row["amount"]),
            "cp_at_sale": money(row["cp_at_sale"]),
            "mode": row["mode"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    if not q:
        return listed
    return [
        row for row in listed
        if _has(row["item_name"], q) or _has(row["mode"], q)
    ]


def sales_totals(rows: list) -> dict:
    cash = 0.0
    upi = 0.0
    total = 0.0
    for row in rows:
        amount = row["amount"]
        total += amount
        if row["mode"] == "cash":
            cash += amount
        elif row["mode"] == "upi":
            upi += amount
    return {
        "total": money(total),
        "cash": money(cash),
        "upi": money(upi),
        "count": len(rows),
    }


def expenses_for_date(conn, day: str) -> float:
    row = conn.execute(
        f"SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE {_day_clause()}",
        (day,),
    ).fetchone()
    return money(row["total"])


def expenses_today(conn) -> float:
    return expenses_for_date(conn, today_str())


def expenses_list(conn, window, q: str | None = None) -> list:
    clause, params = _created_clause("created_at", window)
    rows = conn.execute(
        f"""
        SELECT id, category, amount, note, created_at
        FROM expenses
        WHERE {clause}
        ORDER BY created_at DESC, id DESC
        """,
        params,
    ).fetchall()
    listed = [
        {
            "id": row["id"],
            "category": row["category"],
            "amount": money(row["amount"]),
            "note": row["note"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    if not q:
        return listed
    return [
        row for row in listed
        if _has(row["category"], q) or _has(row["note"], q)
    ]


def low_stock(conn) -> list:
    rows = conn.execute(
        """
        SELECT id, name, qty, low_alert
        FROM items
        WHERE qty <= low_alert
        ORDER BY id DESC
        """
    ).fetchall()
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "qty": row["qty"],
            "low_alert": row["low_alert"],
        }
        for row in rows
    ]


def stock_list(conn, q: str | None = None, low_only: bool = False) -> list:
    rows = conn.execute(
        """
        SELECT i.id, i.name, i.qty, i.cp, i.sp, i.low_alert, s.name AS supplier
        FROM items i
        LEFT JOIN suppliers s ON s.id = i.supplier_id
        ORDER BY i.id DESC
        """
    ).fetchall()
    items = [
        {
            "id": row["id"],
            "name": row["name"],
            "qty": row["qty"],
            "cp": None if row["cp"] is None else money(row["cp"]),
            "sp": None if row["sp"] is None else money(row["sp"]),
            "low_alert": row["low_alert"],
            "low": row["qty"] <= row["low_alert"],
            "supplier": row["supplier"],
        }
        for row in rows
    ]
    if q:
        items = [
            row for row in items
            if _has(row["name"], q) or _has(row["supplier"], q)
        ]
    if low_only:
        items = [row for row in items if row["qty"] <= row["low_alert"]]
    return items


def _udhaar_cuts(conn) -> dict:
    """Returns that were taken off an unpaid udhaar: {udhaar_id: {amount, cost, qty}}."""
    cuts = {}
    for row in conn.execute(
        "SELECT udhaar_id, amount, cost, qty FROM returns WHERE udhaar_id IS NOT NULL"
    ).fetchall():
        cut = cuts.setdefault(row["udhaar_id"], {"amount": 0.0, "cost": 0.0, "qty": 0.0})
        cut["amount"] += float(row["amount"] or 0)
        cut["cost"] += float(row["cost"] or 0)
        cut["qty"] += float(row["qty"] or 0)
    return cuts


def _cut_gave(item: dict, cuts: dict) -> dict:
    """Lower a 'gave' entry by what came back from it (so the customer owes less)."""
    cut = cuts.get(item["id"])
    if not cut:
        return item
    item["amount"] = money(max(float(item.get("amount") or 0) - cut["amount"], 0))
    item["cost"] = money(max(float(item.get("cost") or 0) - cut["cost"], 0))
    if item.get("qty") is not None:
        item["qty"] = max(float(item["qty"]) - cut["qty"], 0)
    return item


def _udhaar_groups(conn):
    rows = conn.execute(
        """
        SELECT
          u.id, u.customer_id, c.name AS customer_name, u.type, u.amount, u.cost,
          u.note, u.created_at, u.against_id, u.qty, i.name AS item_name
        FROM udhaar u
        JOIN customers c ON c.id = u.customer_id
        LEFT JOIN items i ON i.id = u.item_id
        """
    ).fetchall()
    grouped = {}
    names = {}
    cuts = _udhaar_cuts(conn)
    for row in rows:
        names[row["customer_id"]] = row["customer_name"]
        bucket = grouped.setdefault(row["customer_id"], {"gave": [], "got": []})
        item = {
            "id": row["id"],
            "amount": row["amount"],
            "cost": row["cost"],
            "note": row["note"],
            "created_at": row["created_at"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "against_id": row["against_id"],
        }
        if row["type"] == "got":
            bucket["got"].append(item)
        else:
            bucket["gave"].append(_cut_gave(item, cuts))
    return grouped, names


def customer_balances(conn, q: str | None = None, baaki_only: bool = False, limit=None, offset: int = 0) -> dict:
    rows = conn.execute(
        """
        SELECT c.id, c.name, MAX(u.created_at) AS last_activity
        FROM customers c
        LEFT JOIN udhaar u ON u.customer_id = c.id
        GROUP BY c.id
        """
    ).fetchall()
    grouped, _names = _udhaar_groups(conn)
    customers = []
    for row in rows:
        bucket = grouped.get(row["id"], {"gave": [], "got": []})
        share = allocate_udhaar(bucket["gave"], bucket["got"])
        pending = sum(1 for item in share["gave"] if item["baaki"] > 0)
        settled = sum(1 for item in share["gave"] if item["baaki"] == 0)
        last = row["last_activity"]
        customers.append({
            "id": row["id"],
            "name": row["name"],
            "balance": share["balance"],
            "last_activity": last,
            "pending_count": pending,
            "settled_count": settled,
            "last_date": None if not last else str(last)[:10],
        })
    total = money(sum(customer["balance"] for customer in customers if customer["balance"] > 0))
    owing_count = sum(1 for customer in customers if customer["balance"] > 0)
    all_count = len(customers)
    matched = customers
    if q:
        matched = [customer for customer in matched if _has(customer["name"], q)]
    if baaki_only:
        matched = [customer for customer in matched if customer["balance"] > 0]
    matched.sort(key=lambda customer: (-customer["balance"], customer["id"]))
    page, total_count, has_more = page_rows(matched, limit, offset)
    return {
        "customers": page,
        "total": total,
        "owing_count": owing_count,
        "all_count": all_count,
        "total_count": total_count,
        "has_more": has_more,
    }


_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def udhaar_date(created_at) -> str:
    text = str(created_at or "")
    if len(text) < 10 or text[4] != "-" or text[7] != "-":
        return ""
    try:
        month = int(text[5:7])
        day = int(text[8:10])
    except ValueError:
        return ""
    if month < 1 or month > 12 or day < 1:
        return ""
    return f"{day} {_MONTHS[month - 1]}"


def _qty_text(qty) -> str:
    if qty is None:
        return "1"
    number = money(qty)
    if number == int(number):
        return str(int(number))
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def udhaar_against_label(item_name, qty, created_at) -> str:
    item = item_name or "Saaman"
    label = f"{item} × {_qty_text(qty)}"
    when = udhaar_date(created_at)
    if when:
        return f"{label} ({when})"
    return label


def udhaar_move_label(item_name, created_at) -> str:
    item = item_name or "Saaman"
    when = udhaar_date(created_at)
    if when:
        return f"{item} ({when})"
    return item


def allocate_udhaar(gave_rows: list, got_rows: list) -> dict:
    gave = sorted(gave_rows, key=lambda row: (row.get("created_at") or "", row["id"]))
    applied = {row["id"]: 0.0 for row in gave}
    by_id = {row["id"]: row for row in gave}
    general = 0.0
    targeted = []
    loose = []
    for row in got_rows:
        if row.get("against_id"):
            targeted.append(row)
        else:
            loose.append(row)
    targeted.sort(key=lambda row: (row.get("created_at") or "", row["id"]))
    for pay in targeted:
        amount = money(pay["amount"])
        target = by_id.get(pay["against_id"])
        if target is None:
            general = money(general + amount)
            continue
        room = money(target["amount"] - applied[target["id"]])
        if room < 0:
            room = 0.0
        used = money(amount if amount < room else room)
        applied[target["id"]] = money(applied[target["id"]] + used)
        extra = money(amount - used)
        if extra > 0:
            general = money(general + extra)
    for pay in loose:
        general = money(general + money(pay["amount"]))
    settled = []
    total_baaki = 0.0
    for row in gave:
        room = money(row["amount"] - applied[row["id"]])
        if room < 0:
            room = 0.0
        used = money(general if general < room else room)
        mila = money(applied[row["id"]] + used)
        general = money(general - used)
        if general < 0:
            general = 0.0
        baaki = money(row["amount"] - mila)
        if baaki < 0:
            baaki = 0.0
        if baaki == 0:
            status = "pura"
        elif mila == 0:
            status = "baaki"
        else:
            status = "aadha"
        total_baaki = money(total_baaki + baaki)
        settled.append({
            "id": row["id"],
            "type": "gave",
            "amount": money(row["amount"]),
            "cost": money(row.get("cost") or 0),
            "note": row.get("note"),
            "created_at": row.get("created_at"),
            "item_name": row.get("item_name"),
            "qty": row.get("qty"),
            "mila": mila,
            "baaki": baaki,
            "status": status,
        })
    advance = general if general > 0 else 0.0
    return {
        "gave": settled,
        "advance": money(advance),
        "balance": money(total_baaki - advance),
    }


def customer_detail(conn, customer_id: int, limit=None, offset: int = 0):
    customer = conn.execute(
        "SELECT id, name FROM customers WHERE id = ?",
        (customer_id,),
    ).fetchone()
    if customer is None:
        return None
    udhaar_rows = conn.execute(
        """
        SELECT
          u.id, u.type, u.amount, u.cost, u.note, u.created_at, u.against_id,
          u.qty, i.name AS item_name
        FROM udhaar u
        LEFT JOIN items i ON i.id = u.item_id
        WHERE u.customer_id = ?
        ORDER BY u.created_at ASC, u.id ASC
        """,
        (customer_id,),
    ).fetchall()
    gave_rows = []
    got_rows = []
    cuts = _udhaar_cuts(conn)
    for row in udhaar_rows:
        item = {
            "id": row["id"],
            "amount": row["amount"],
            "cost": row["cost"],
            "note": row["note"],
            "created_at": row["created_at"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "against_id": row["against_id"],
        }
        if row["type"] == "got":
            got_rows.append(item)
        else:
            gave_rows.append(_cut_gave(item, cuts))
    share = allocate_udhaar(gave_rows, got_rows)
    labels = {
        row["id"]: udhaar_against_label(row.get("item_name"), row.get("qty"), row.get("created_at"))
        for row in gave_rows
    }
    payments = []
    for row in sorted(got_rows, key=lambda item: (item.get("created_at") or "", item["id"]), reverse=True):
        against_id = row.get("against_id")
        payments.append({
            "id": row["id"],
            "amount": money(row["amount"]),
            "created_at": row.get("created_at"),
            "against_id": against_id,
            "against_label": labels.get(against_id) if against_id else None,
        })
    gave = sorted(
        share["gave"],
        key=lambda item: (item.get("created_at") or "", item["id"]),
        reverse=True,
    )
    page, total_count, has_more = page_rows(gave, limit, offset)
    return {
        "customer": {"id": customer["id"], "name": customer["name"]},
        "balance": share["balance"],
        "advance": share["advance"],
        "rows": page,
        "payments": payments,
        "total_count": total_count,
        "has_more": has_more,
    }


def allocate_supplier(purchases: list, payments: list) -> dict:
    def settled_flag(row) -> bool:
        return str(row.get("paid") or "").lower() == "paid"

    open_rows = [row for row in purchases if not settled_flag(row)]
    closed_rows = [row for row in purchases if settled_flag(row)]
    ordered = sorted(open_rows, key=lambda row: (row.get("created_at") or "", row["id"]))
    applied = {row["id"]: 0.0 for row in ordered}
    by_id = {row["id"]: row for row in ordered}
    general = 0.0
    targeted = []
    loose = []
    for row in payments:
        if row.get("against_id"):
            targeted.append(row)
        else:
            loose.append(row)
    targeted.sort(key=lambda row: (row.get("created_at") or "", row["id"]))
    for pay in targeted:
        amount = money(pay["amount"])
        target = by_id.get(pay["against_id"])
        if target is None:
            general = money(general + amount)
            continue
        room = money(float(target["cost"]) - applied[target["id"]])
        if room < 0:
            room = 0.0
        used = money(amount if amount < room else room)
        applied[target["id"]] = money(applied[target["id"]] + used)
        extra = money(amount - used)
        if extra > 0:
            general = money(general + extra)
    for pay in loose:
        general = money(general + money(pay["amount"]))
    settled = []
    total_baaki = 0.0
    for row in ordered:
        cost = money(row["cost"])
        room = money(cost - applied[row["id"]])
        if room < 0:
            room = 0.0
        used = money(general if general < room else room)
        diya = money(applied[row["id"]] + used)
        general = money(general - used)
        if general < 0:
            general = 0.0
        baaki = money(cost - diya)
        if baaki < 0:
            baaki = 0.0
        if baaki == 0:
            status = "pura"
        elif diya == 0:
            status = "baaki"
        else:
            status = "aadha"
        total_baaki = money(total_baaki + baaki)
        settled.append(_settled_purchase(row, diya, baaki, status))
    for row in closed_rows:
        cost = money(row["cost"])
        settled.append(_settled_purchase(row, cost, 0.0, "paid"))
    advance = general if general > 0 else 0.0
    return {
        "purchases": settled,
        "advance": money(advance),
        "dues": money(total_baaki - advance),
        "total_baaki": total_baaki,
    }


def _settled_purchase(row, diya, baaki, status) -> dict:
    return {
        "id": row["id"],
        "supplier_id": row.get("supplier_id"),
        "supplier_name": row.get("supplier_name"),
        "item_name": row.get("item_name"),
        "qty": row.get("qty"),
        "cost": money(row["cost"]),
        "paid": row.get("paid"),
        "created_at": row.get("created_at"),
        "rate": _unit_price(row.get("cost"), row.get("qty")),
        "diya": diya,
        "baaki": baaki,
        "status": status,
    }


def _supplier_books(conn):
    purchase_rows = conn.execute(
        """
        SELECT
          p.id, p.supplier_id, s.name AS supplier_name, i.name AS item_name,
          p.qty, p.cost, p.paid, p.created_at
        FROM purchases p
        JOIN suppliers s ON s.id = p.supplier_id
        JOIN items i ON i.id = p.item_id
        """
    ).fetchall()
    payment_rows = conn.execute(
        """
        SELECT id, supplier_id, amount, note, created_at, against_id
        FROM supplier_payments
        """
    ).fetchall()
    purchases = {}
    payments = {}
    for row in purchase_rows:
        purchases.setdefault(row["supplier_id"], []).append({
            "id": row["id"],
            "supplier_id": row["supplier_id"],
            "supplier_name": row["supplier_name"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "cost": row["cost"],
            "paid": row["paid"],
            "created_at": row["created_at"],
        })
    for row in payment_rows:
        payments.setdefault(row["supplier_id"], []).append({
            "id": row["id"],
            "supplier_id": row["supplier_id"],
            "amount": row["amount"],
            "note": row["note"],
            "created_at": row["created_at"],
            "against_id": row["against_id"],
        })
    return purchases, payments


def _latest_at(rows) -> str | None:
    latest = None
    for row in rows:
        created = row.get("created_at")
        if created and (latest is None or str(created) > str(latest)):
            latest = created
    return latest


def supplier_dues(conn, q: str | None = None, baaki_only: bool = False, limit=None, offset: int = 0) -> dict:
    purchase_books, payment_books = _supplier_books(conn)
    rows = conn.execute("SELECT id, name FROM suppliers").fetchall()
    suppliers = []
    for row in rows:
        purchases = purchase_books.get(row["id"], [])
        payments = payment_books.get(row["id"], [])
        share = allocate_supplier(purchases, payments)
        last_purchase = _latest_at(purchases)
        last_activity = _latest_at(purchases + payments)
        suppliers.append({
            "id": row["id"],
            "name": row["name"],
            "dues": share["dues"],
            "last_purchase": last_purchase,
            "pending_count": sum(1 for item in share["purchases"] if item["baaki"] > 0),
            "paid_count": sum(1 for item in share["purchases"] if item["baaki"] == 0),
            "last_date": None if not last_activity else str(last_activity)[:10],
        })
    total = money(sum(supplier["dues"] for supplier in suppliers if supplier["dues"] > 0))
    owing_count = sum(1 for supplier in suppliers if supplier["dues"] > 0)
    all_count = len(suppliers)
    matched = suppliers
    if q:
        matched = [supplier for supplier in matched if _has(supplier["name"], q)]
    if baaki_only:
        matched = [supplier for supplier in matched if supplier["dues"] > 0]
    matched.sort(key=lambda supplier: (-supplier["dues"], supplier["id"]))
    page, total_count, has_more = page_rows(matched, limit, offset)
    return {
        "suppliers": page,
        "total": total,
        "owing_count": owing_count,
        "all_count": all_count,
        "total_count": total_count,
        "has_more": has_more,
    }


def purchases_list(conn, window, q: str | None = None) -> list:
    clause, params = _created_clause("p.created_at", window)
    rows = conn.execute(
        f"""
        SELECT
          p.id, s.name AS supplier_name, i.name AS item_name,
          p.qty, p.cost, p.paid, p.created_at
        FROM purchases p
        JOIN suppliers s ON s.id = p.supplier_id
        JOIN items i ON i.id = p.item_id
        WHERE {clause}
        ORDER BY p.created_at DESC, p.id DESC
        """,
        params,
    ).fetchall()
    listed = [
        {
            "id": row["id"],
            "supplier_name": row["supplier_name"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "cost": money(row["cost"]),
            "paid": row["paid"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    if not q:
        return listed
    return [
        row for row in listed
        if _has(row["supplier_name"], q) or _has(row["item_name"], q)
    ]


def supplier_detail(conn, supplier_id: int, limit=None, offset: int = 0):
    supplier = conn.execute(
        "SELECT id, name FROM suppliers WHERE id = ?",
        (supplier_id,),
    ).fetchone()
    if supplier is None:
        return None
    purchase_rows = conn.execute(
        """
        SELECT p.id, i.name AS item_name, p.qty, p.cost, p.paid, p.created_at
        FROM purchases p
        JOIN items i ON i.id = p.item_id
        WHERE p.supplier_id = ?
        ORDER BY p.created_at DESC, p.id DESC
        """,
        (supplier_id,),
    ).fetchall()
    payment_rows = conn.execute(
        """
        SELECT id, amount, note, created_at, against_id
        FROM supplier_payments
        WHERE supplier_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (supplier_id,),
    ).fetchall()
    purchase_inputs = [
        {
            "id": row["id"],
            "supplier_id": supplier_id,
            "supplier_name": supplier["name"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "cost": row["cost"],
            "paid": row["paid"],
            "created_at": row["created_at"],
        }
        for row in purchase_rows
    ]
    payment_inputs = [
        {
            "id": row["id"],
            "amount": row["amount"],
            "note": row["note"],
            "created_at": row["created_at"],
            "against_id": row["against_id"],
        }
        for row in payment_rows
    ]
    share = allocate_supplier(purchase_inputs, payment_inputs)
    by_id = {row["id"]: row for row in share["purchases"]}
    labels = {
        row["id"]: udhaar_against_label(row["item_name"], row["qty"], row["created_at"])
        for row in purchase_inputs
    }
    purchases = []
    for row in purchase_rows:
        shared = by_id[row["id"]]
        purchases.append({
            "id": row["id"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "cost": shared["cost"],
            "paid": row["paid"],
            "created_at": row["created_at"],
            "rate": shared["rate"],
            "diya": shared["diya"],
            "baaki": shared["baaki"],
            "status": shared["status"],
        })
    payments = []
    for row in payment_rows:
        against_id = row["against_id"]
        payments.append({
            "id": row["id"],
            "amount": money(row["amount"]),
            "note": row["note"],
            "created_at": row["created_at"],
            "against_id": against_id,
            "against_label": labels.get(against_id) if against_id else None,
        })
    combined = []
    for row in purchases:
        combined.append({
            "kind": "purchase",
            "id": row["id"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "cost": row["cost"],
            "paid": row["paid"],
            "created_at": row["created_at"],
            "rate": row["rate"],
            "diya": row["diya"],
            "baaki": row["baaki"],
            "status": row["status"],
        })
    for row in payments:
        combined.append({
            "kind": "payment",
            "id": row["id"],
            "amount": row["amount"],
            "note": row["note"],
            "created_at": row["created_at"],
            "against_id": row["against_id"],
            "against_label": row["against_label"],
        })
    combined.sort(
        key=lambda row: (row.get("created_at") or "", row["kind"], row["id"]),
        reverse=True,
    )
    page, total_count, has_more = page_rows(combined, limit, offset)
    return {
        "supplier": {"id": supplier["id"], "name": supplier["name"]},
        "dues": share["dues"],
        "advance": share["advance"],
        "purchases": purchases,
        "payments": payments,
        "rows": page,
        "total_count": total_count,
        "has_more": has_more,
    }


def supplier_items(conn, supplier_id: int):
    supplier = conn.execute(
        "SELECT id FROM suppliers WHERE id = ?",
        (supplier_id,),
    ).fetchone()
    if supplier is None:
        return None
    rows = conn.execute(
        """
        SELECT p.item_id, i.name AS item_name, p.qty, p.cost, p.created_at
        FROM purchases p
        JOIN items i ON i.id = p.item_id
        WHERE p.supplier_id = ?
        ORDER BY p.created_at DESC, p.id DESC
        """,
        (supplier_id,),
    ).fetchall()
    seen = set()
    items = []
    for row in rows:
        if row["item_id"] in seen:
            continue
        seen.add(row["item_id"])
        created = row["created_at"]
        items.append({
            "item": row["item_name"],
            "last_rate": _unit_price(row["cost"], row["qty"]),
            "last_date": None if not created else str(created)[:10],
        })
    linked = conn.execute(
        """
        SELECT id, name, cp
        FROM items
        WHERE supplier_id = ?
        ORDER BY name COLLATE NOCASE, id
        """,
        (supplier_id,),
    ).fetchall()
    for row in linked:
        if row["id"] in seen:
            continue
        items.append({
            "item": row["name"],
            "last_rate": None if row["cp"] is None else money(row["cp"]),
            "last_date": None,
        })
    return items


def purchase_entries(conn, q: str | None = None, window=None) -> list:
    purchase_books, payment_books = _supplier_books(conn)
    entries = []
    for supplier_id, purchases in purchase_books.items():
        share = allocate_supplier(purchases, payment_books.get(supplier_id, []))
        supplier_name = purchases[0].get("supplier_name") or ""
        for row in share["purchases"]:
            created = row.get("created_at")
            if not _in_window(created, window):
                continue
            item_name = row.get("item_name")
            if q and not (_has(supplier_name, q) or _has(item_name, q)):
                continue
            entries.append({
                "id": row["id"],
                "supplier_id": supplier_id,
                "supplier": supplier_name,
                "item": item_name,
                "qty": row.get("qty"),
                "rate": row["rate"],
                "cost": row["cost"],
                "paid": row["paid"],
                "diya": row["diya"],
                "baaki": row["baaki"],
                "status": row["status"],
                "created_at": created,
            })
    entries.sort(key=lambda row: (row.get("created_at") or "", row["id"]), reverse=True)
    return entries


def returns_list(conn, window, q: str | None = None) -> list:
    clause, params = _created_clause("r.created_at", window)
    rows = conn.execute(
        f"""
        SELECT r.id, i.name AS item_name, r.qty, r.amount, r.cost, r.created_at,
               r.udhaar_id, c.name AS udhaar_customer
        FROM returns r
        JOIN items i ON i.id = r.item_id
        LEFT JOIN udhaar u ON u.id = r.udhaar_id
        LEFT JOIN customers c ON c.id = u.customer_id
        WHERE {clause}
        ORDER BY r.created_at DESC, r.id DESC
        """,
        params,
    ).fetchall()
    listed = [
        {
            "id": row["id"],
            "item_name": row["item_name"],
            "qty": row["qty"],
            "amount": money(row["amount"]),
            "cost": money(row["cost"]),
            "created_at": row["created_at"],
            "udhaar_id": row["udhaar_id"],
            "udhaar_customer": row["udhaar_customer"],
        }
        for row in rows
    ]
    if not q:
        return listed
    return [row for row in listed if _has(row["item_name"], q) or _has(row["udhaar_customer"], q)]


def udhaar_entries(conn, q: str | None = None, window=None) -> list:
    grouped, names = _udhaar_groups(conn)
    entries = []
    for customer_id, bucket in grouped.items():
        share = allocate_udhaar(bucket["gave"], bucket["got"])
        customer = names.get(customer_id) or ""
        for row in share["gave"]:
            created = row.get("created_at")
            if not _in_window(created, window):
                continue
            item_name = row.get("item_name")
            if q and not (_has(customer, q) or _has(item_name, q)):
                continue
            entries.append({
                "id": row["id"],
                "customer_id": customer_id,
                "customer": customer,
                "item": item_name,
                "qty": row.get("qty"),
                "price": _unit_price(row["amount"], row.get("qty")),
                "amount": money(row["amount"]),
                "mila": row["mila"],
                "baaki": row["baaki"],
                "status": row["status"],
                "created_at": created,
            })
    entries.sort(key=lambda row: (row.get("created_at") or "", row["id"]), reverse=True)
    return entries


def _margin_ratio(conn, customer_id: int) -> float:
    row = conn.execute(
        """
        SELECT
          COALESCE(SUM(CASE WHEN type = 'gave' THEN amount ELSE 0 END), 0) AS gave_amount,
          COALESCE(SUM(CASE WHEN type = 'gave' THEN cost ELSE 0 END), 0) AS gave_cost
        FROM udhaar
        WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    gave_amount = row["gave_amount"]
    if not gave_amount:
        return 0.0
    return (gave_amount - row["gave_cost"]) / gave_amount


def _udhaar_profit_on(conn, day: str) -> float:
    """Profit from udhaar money received on `day`.
    Only the part of a payment that actually paid off a 'gave' entry counts,
    at that entry's own margin. Extra money (nothing owed) earns no profit."""
    rows = conn.execute(
        """
        SELECT id, customer_id, type, amount, cost, created_at, against_id
        FROM udhaar
        WHERE customer_id IN (
          SELECT DISTINCT customer_id FROM udhaar
          WHERE type = 'got' AND substr(created_at, 1, 10) = ?
        )
        """,
        (day,),
    ).fetchall()
    people = {}
    cuts = _udhaar_cuts(conn)
    for row in rows:
        bucket = people.setdefault(row["customer_id"], {"gave": [], "got": []})
        item = {
            "id": row["id"],
            "amount": row["amount"],
            "cost": row["cost"],
            "created_at": row["created_at"],
            "against_id": row["against_id"],
        }
        if row["type"] == "gave":
            bucket["gave"].append(_cut_gave(item, cuts))
        else:
            bucket["got"].append(item)
    profit = 0.0
    for bucket in people.values():
        upto_day = [g for g in bucket["got"] if str(g["created_at"] or "")[:10] <= day]
        before_day = [g for g in bucket["got"] if str(g["created_at"] or "")[:10] < day]
        after = {row["id"]: row for row in allocate_udhaar(bucket["gave"], upto_day)["gave"]}
        before = {row["id"]: row for row in allocate_udhaar(bucket["gave"], before_day)["gave"]}
        for gave_id, row in after.items():
            paid_today = float(row["mila"]) - float(before[gave_id]["mila"])
            amount = float(row["amount"] or 0)
            if paid_today <= 0 or amount <= 0:
                continue
            margin = (amount - float(row["cost"] or 0)) / amount
            profit += paid_today * margin
    return profit


def munafa_today(conn) -> dict:
    day = today_str()
    sales_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount - cp_at_sale * qty), 0) AS profit
        FROM sales
        WHERE {_day_clause()}
        """,
        (day,),
    ).fetchone()
    udhaar_profit = _udhaar_profit_on(conn, day)
    returns_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount - cost), 0) AS loss
        FROM returns
        WHERE udhaar_id IS NULL AND {_day_clause()}
        """,
        (day,),
    ).fetchone()
    sales_profit = money(sales_row["profit"])
    udhaar_profit = money(udhaar_profit)
    expenses = expenses_today(conn)
    returns_loss = money(returns_row["loss"])
    return {
        "sales_profit": sales_profit,
        "udhaar_profit": udhaar_profit,
        "expenses": expenses,
        "returns_loss": returns_loss,
        "munafa": money(sales_profit + udhaar_profit - expenses - returns_loss),
    }
