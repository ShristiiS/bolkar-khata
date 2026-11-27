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


def sales_list(conn, day: str) -> list:
    rows = conn.execute(
        f"""
        SELECT
          s.id, s.item_id, i.name AS item_name, s.qty, s.amount,
          s.cp_at_sale, s.mode, s.created_at
        FROM sales s
        JOIN items i ON i.id = s.item_id
        WHERE {_day_clause("s.created_at")}
        ORDER BY s.created_at DESC, s.id DESC
        """,
        (day,),
    ).fetchall()
    return [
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


def expenses_for_date(conn, day: str) -> float:
    row = conn.execute(
        f"SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE {_day_clause()}",
        (day,),
    ).fetchone()
    return money(row["total"])


def expenses_today(conn) -> float:
    return expenses_for_date(conn, today_str())


def expenses_list(conn, day: str) -> list:
    rows = conn.execute(
        f"""
        SELECT id, category, amount, note, created_at
        FROM expenses
        WHERE {_day_clause()}
        ORDER BY created_at DESC, id DESC
        """,
        (day,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "category": row["category"],
            "amount": money(row["amount"]),
            "note": row["note"],
            "created_at": row["created_at"],
        }
        for row in rows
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


def stock_list(conn) -> list:
    rows = conn.execute(
        """
        SELECT id, name, qty, cp, sp, low_alert
        FROM items
        ORDER BY id DESC
        """
    ).fetchall()
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "qty": row["qty"],
            "cp": None if row["cp"] is None else money(row["cp"]),
            "sp": None if row["sp"] is None else money(row["sp"]),
            "low_alert": row["low_alert"],
            "low": row["qty"] <= row["low_alert"],
        }
        for row in rows
    ]


def customer_balances(conn) -> dict:
    rows = conn.execute(
        """
        SELECT
          c.id,
          c.name,
          COALESCE(SUM(CASE WHEN u.type = 'gave' THEN u.amount ELSE 0 END), 0)
            - COALESCE(SUM(CASE WHEN u.type = 'got' THEN u.amount ELSE 0 END), 0) AS balance,
          MAX(u.created_at) AS last_activity
        FROM customers c
        LEFT JOIN udhaar u ON u.customer_id = c.id
        GROUP BY c.id
        ORDER BY (last_activity IS NULL), last_activity DESC, c.id DESC
        """
    ).fetchall()
    customers = [
        {
            "id": row["id"],
            "name": row["name"],
            "balance": money(row["balance"]),
            "last_activity": row["last_activity"],
        }
        for row in rows
    ]
    return {
        "customers": customers,
        "total": money(sum(customer["balance"] for customer in customers)),
    }


def customer_detail(conn, customer_id: int):
    customer = conn.execute(
        "SELECT id, name FROM customers WHERE id = ?",
        (customer_id,),
    ).fetchone()
    if customer is None:
        return None
    balance_row = conn.execute(
        """
        SELECT
          COALESCE(SUM(CASE WHEN type = 'gave' THEN amount ELSE 0 END), 0)
            - COALESCE(SUM(CASE WHEN type = 'got' THEN amount ELSE 0 END), 0) AS balance
        FROM udhaar
        WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    udhaar_rows = conn.execute(
        """
        SELECT id, type, amount, cost, note, created_at
        FROM udhaar
        WHERE customer_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (customer_id,),
    ).fetchall()
    return {
        "customer": {"id": customer["id"], "name": customer["name"]},
        "balance": money(balance_row["balance"]),
        "rows": [
            {
                "id": row["id"],
                "type": row["type"],
                "amount": money(row["amount"]),
                "cost": money(row["cost"]),
                "note": row["note"],
                "created_at": row["created_at"],
            }
            for row in udhaar_rows
        ],
    }


def supplier_dues(conn) -> dict:
    rows = conn.execute(
        """
        SELECT
          s.id,
          s.name,
          COALESCE((
            SELECT SUM(p.cost) FROM purchases p
            WHERE p.supplier_id = s.id AND p.paid = 'baaki'
          ), 0)
            - COALESCE((
            SELECT SUM(sp.amount) FROM supplier_payments sp
            WHERE sp.supplier_id = s.id
          ), 0) AS dues,
          (
            SELECT MAX(p.created_at) FROM purchases p
            WHERE p.supplier_id = s.id
          ) AS last_purchase
        FROM suppliers s
        ORDER BY (last_purchase IS NULL), last_purchase DESC, s.id DESC
        """
    ).fetchall()
    suppliers = [
        {
            "id": row["id"],
            "name": row["name"],
            "dues": money(row["dues"]),
            "last_purchase": row["last_purchase"],
        }
        for row in rows
    ]
    return {
        "suppliers": suppliers,
        "total": money(sum(supplier["dues"] for supplier in suppliers)),
    }


def purchases_list(conn, day: str) -> list:
    rows = conn.execute(
        f"""
        SELECT
          p.id, s.name AS supplier_name, i.name AS item_name,
          p.qty, p.cost, p.paid, p.created_at
        FROM purchases p
        JOIN suppliers s ON s.id = p.supplier_id
        JOIN items i ON i.id = p.item_id
        WHERE {_day_clause("p.created_at")}
        ORDER BY p.created_at DESC, p.id DESC
        """,
        (day,),
    ).fetchall()
    return [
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


def supplier_detail(conn, supplier_id: int):
    supplier = conn.execute(
        "SELECT id, name FROM suppliers WHERE id = ?",
        (supplier_id,),
    ).fetchone()
    if supplier is None:
        return None
    dues_row = conn.execute(
        """
        SELECT
          COALESCE((
            SELECT SUM(cost) FROM purchases
            WHERE supplier_id = ? AND paid = 'baaki'
          ), 0)
            - COALESCE((
            SELECT SUM(amount) FROM supplier_payments
            WHERE supplier_id = ?
          ), 0) AS dues
        """,
        (supplier_id, supplier_id),
    ).fetchone()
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
        SELECT id, amount, note, created_at
        FROM supplier_payments
        WHERE supplier_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (supplier_id,),
    ).fetchall()
    return {
        "supplier": {"id": supplier["id"], "name": supplier["name"]},
        "dues": money(dues_row["dues"]),
        "purchases": [
            {
                "id": row["id"],
                "item_name": row["item_name"],
                "qty": row["qty"],
                "cost": money(row["cost"]),
                "paid": row["paid"],
                "created_at": row["created_at"],
            }
            for row in purchase_rows
        ],
        "payments": [
            {
                "id": row["id"],
                "amount": money(row["amount"]),
                "note": row["note"],
                "created_at": row["created_at"],
            }
            for row in payment_rows
        ],
    }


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
    got_rows = conn.execute(
        f"""
        SELECT customer_id, amount
        FROM udhaar
        WHERE type = 'got' AND {_day_clause()}
        """,
        (day,),
    ).fetchall()
    udhaar_profit = 0.0
    for row in got_rows:
        udhaar_profit += row["amount"] * _margin_ratio(conn, row["customer_id"])
    returns_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount - cost), 0) AS loss
        FROM returns
        WHERE {_day_clause()}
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
