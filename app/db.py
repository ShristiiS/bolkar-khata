import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"
DB_PATH = DATA_DIR / "khata.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_conn()
    try:
        conn.executescript(schema)
        changed = False
        udhaar_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(udhaar)")
        }
        if "against_id" not in udhaar_columns:
            conn.execute(
                "ALTER TABLE udhaar ADD COLUMN against_id INTEGER REFERENCES udhaar(id)"
            )
            changed = True
        payment_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(supplier_payments)")
        }
        if "against_id" not in payment_columns:
            conn.execute(
                "ALTER TABLE supplier_payments ADD COLUMN against_id INTEGER REFERENCES purchases(id)"
            )
            changed = True
        item_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(items)")
        }
        if "supplier_id" not in item_columns:
            conn.execute(
                "ALTER TABLE items ADD COLUMN supplier_id INTEGER REFERENCES suppliers(id)"
            )
            changed = True
        return_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(returns)")
        }
        if "udhaar_id" not in return_columns:
            conn.execute(
                "ALTER TABLE returns ADD COLUMN udhaar_id INTEGER REFERENCES udhaar(id)"
            )
            changed = True
        if changed:
            conn.commit()
    finally:
        conn.close()


def seed_if_empty() -> None:
    conn = get_conn()
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()["n"]
        if count != 0:
            return

        today = now_ist()
        yesterday = today - timedelta(days=1)

        def at(day: datetime, hour: int, minute: int) -> str:
            return _iso(day.replace(hour=hour, minute=minute, second=0, microsecond=0))

        items = [
            ("Biscuit (Parle-G)", 40, 10, 15, 30),
            ("Doodh (Amul 500ml)", 24, 25, 30, 10),
            ("Chini 1kg", 260, 42, 48, 20),
            ("Atta 5kg", 12, 200, 240, 5),
        ]
        item_ids = {}
        for name, qty, cp, sp, low_alert in items:
            cur = conn.execute(
                "INSERT INTO items (name, qty, cp, sp, low_alert) VALUES (?, ?, ?, ?, ?)",
                (name, qty, cp, sp, low_alert),
            )
            item_ids[name] = cur.lastrowid

        customers = ["Gupta ji", "Sunita didi"]
        customer_ids = {}
        for name in customers:
            cur = conn.execute("INSERT INTO customers (name) VALUES (?)", (name,))
            customer_ids[name] = cur.lastrowid

        suppliers = ["Amul Dairy", "Parle"]
        supplier_ids = {}
        for name in suppliers:
            cur = conn.execute("INSERT INTO suppliers (name) VALUES (?)", (name,))
            supplier_ids[name] = cur.lastrowid

        sales = [
            ("Doodh (Amul 500ml)", 10, 300, 25, "cash", at(today, 9, 10)),
            ("Atta 5kg", 2, 480, 200, "upi", at(today, 10, 5)),
        ]
        for name, qty, amount, cp_at_sale, mode, created_at in sales:
            conn.execute(
                """
                INSERT INTO sales (item_id, qty, amount, cp_at_sale, mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_ids[name], qty, amount, cp_at_sale, mode, created_at),
            )

        udhaar = [
            ("Gupta ji", "gave", "Atta 5kg", 1, 240, 200, at(yesterday, 18, 30)),
            ("Sunita didi", "gave", "Doodh (Amul 500ml)", 6, 180, 150, at(yesterday, 19, 0)),
        ]
        for name, kind, item_name, qty, amount, cost, created_at in udhaar:
            conn.execute(
                """
                INSERT INTO udhaar (customer_id, type, item_id, qty, amount, cost, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_ids[name],
                    kind,
                    item_ids[item_name],
                    qty,
                    amount,
                    cost,
                    created_at,
                ),
            )

        conn.execute(
            """
            INSERT INTO purchases (supplier_id, item_id, qty, cost, paid, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                supplier_ids["Amul Dairy"],
                item_ids["Doodh (Amul 500ml)"],
                24,
                600,
                "paid",
                at(today, 8, 0),
            ),
        )

        conn.execute(
            """
            INSERT INTO expenses (category, amount, note, created_at)
            VALUES (?, ?, ?, ?)
            """,
            ("Transport", 50, "Auto", at(today, 8, 30)),
        )

        conn.commit()
    finally:
        conn.close()
