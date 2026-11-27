import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.calc import (
    customer_balances,
    customer_detail,
    expenses_for_date,
    expenses_list,
    expenses_today,
    low_stock,
    money,
    munafa_today,
    purchases_list,
    sales_for_date,
    sales_list,
    sales_today,
    stock_list,
    supplier_detail,
    supplier_dues,
)
from app.db import get_conn, init_db, now_ist, seed_if_empty
from app.ledger import (
    create_item,
    delete_ledger,
    save_expense,
    save_purchase,
    save_return,
    save_sale,
    save_supplier_payment,
    save_udhaar_gave,
    save_udhaar_got,
    update_item,
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"
INDEX_FILE = BASE_DIR / "static" / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    seed_if_empty()
    yield


app = FastAPI(title="Bolkar Khata", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


def ai_key_status() -> str:
    gemini = os.environ.get("GEMINI_API_KEY", "")
    sarvam = os.environ.get("SARVAM_API_KEY", "")
    if gemini or sarvam:
        return "set"
    return "not set"


@app.get("/")
def index():
    return FileResponse(INDEX_FILE)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "Bolkar Khata", "ai_key": ai_key_status()}


@app.get("/api/tables")
def tables():
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY rowid"
        ).fetchall()
        counts = {}
        for row in rows:
            name = row["name"]
            counts[name] = conn.execute(
                f'SELECT COUNT(*) AS n FROM "{name}"'
            ).fetchone()["n"]
        return counts
    finally:
        conn.close()


def _day(date: str | None) -> str:
    if date is None:
        return now_ist().strftime("%Y-%m-%d")
    try:
        parsed = datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="date must be YYYY-MM-DD")
    return parsed.strftime("%Y-%m-%d")


def _query(fn):
    conn = get_conn()
    try:
        return fn(conn)
    finally:
        conn.close()


@app.get("/api/summary")
def summary():
    def read(conn):
        balances = customer_balances(conn)
        dues = supplier_dues(conn)
        return {
            "date": now_ist().strftime("%Y-%m-%d"),
            "sales": sales_today(conn),
            "expenses": expenses_today(conn),
            "munafa": munafa_today(conn),
            "udhaar_total": balances["total"],
            "supplier_dues_total": dues["total"],
            "low_stock": low_stock(conn),
        }

    return _query(read)


@app.get("/api/stock")
def stock():
    return _query(stock_list)


@app.get("/api/sales")
def sales(date: str | None = None):
    day = _day(date)

    def read(conn):
        return {
            "date": day,
            "sales": sales_list(conn, day),
            "totals": sales_for_date(conn, day),
        }

    return _query(read)


@app.get("/api/udhaar/customers")
def udhaar_customers():
    return _query(customer_balances)


@app.get("/api/udhaar/customers/{customer_id}")
def udhaar_customer(customer_id: int):
    def read(conn):
        detail = customer_detail(conn, customer_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        extras = conn.execute(
            """
            SELECT u.id, i.name AS item_name, u.qty
            FROM udhaar u
            LEFT JOIN items i ON i.id = u.item_id
            WHERE u.customer_id = ?
            """,
            (customer_id,),
        ).fetchall()
        by_id = {row["id"]: row for row in extras}
        for item in detail["rows"]:
            extra = by_id[item["id"]]
            item["item_name"] = extra["item_name"]
            item["qty"] = extra["qty"]
        return detail

    return _query(read)


@app.get("/api/purchases")
def purchases(date: str | None = None):
    day = _day(date)
    return _query(lambda conn: {"date": day, "purchases": purchases_list(conn, day)})


@app.get("/api/suppliers")
def suppliers():
    return _query(supplier_dues)


@app.get("/api/suppliers/{supplier_id}")
def supplier(supplier_id: int):
    def read(conn):
        detail = supplier_detail(conn, supplier_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Supplier not found")
        return detail

    return _query(read)


@app.get("/api/expenses")
def expenses(date: str | None = None):
    day = _day(date)

    def read(conn):
        return {
            "date": day,
            "expenses": expenses_list(conn, day),
            "total": expenses_for_date(conn, day),
        }

    return _query(read)


@app.get("/api/returns")
def returns(date: str | None = None):
    day = _day(date)

    def read(conn):
        rows = conn.execute(
            """
            SELECT r.id, i.name AS item_name, r.qty, r.amount, r.created_at
            FROM returns r
            JOIN items i ON i.id = r.item_id
            WHERE r.created_at LIKE ? || '%'
            ORDER BY r.created_at DESC, r.id DESC
            """,
            (day,),
        ).fetchall()
        listed = [
            {
                "id": row["id"],
                "item_name": row["item_name"],
                "qty": row["qty"],
                "amount": money(row["amount"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
        return {
            "date": day,
            "returns": listed,
            "total": money(sum(row["amount"] for row in listed)),
        }

    return _query(read)


def _write(fn):
    conn = get_conn()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        result = fn(conn)
        if isinstance(result, dict) and result.get("status") in ("saved", "deleted"):
            conn.execute("COMMIT")
        else:
            conn.execute("ROLLBACK")
        return result
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


@app.post("/api/items")
def post_item(body: dict = Body(...)):
    return _write(lambda conn: create_item(conn, body))


@app.put("/api/items/{item_id}")
def put_item(item_id: int, body: dict = Body(...)):
    def run(conn):
        result = update_item(conn, item_id, body)
        if result is None:
            raise HTTPException(status_code=404, detail="Not found")
        return result

    return _write(run)


@app.post("/api/sales")
def create_sale(body: dict = Body(...)):
    return _write(lambda conn: save_sale(conn, body))


@app.post("/api/udhaar/gave")
def create_udhaar_gave(body: dict = Body(...)):
    return _write(lambda conn: save_udhaar_gave(conn, body))


@app.post("/api/udhaar/got")
def create_udhaar_got(body: dict = Body(...)):
    return _write(lambda conn: save_udhaar_got(conn, body))


@app.post("/api/purchases")
def create_purchase(body: dict = Body(...)):
    return _write(lambda conn: save_purchase(conn, body))


@app.post("/api/supplier-payments")
def create_supplier_payment(body: dict = Body(...)):
    return _write(lambda conn: save_supplier_payment(conn, body))


@app.post("/api/expenses")
def create_expense(body: dict = Body(...)):
    return _write(lambda conn: save_expense(conn, body))


@app.post("/api/returns")
def create_return(body: dict = Body(...)):
    return _write(lambda conn: save_return(conn, body))


@app.delete("/api/{table}/{row_id}")
def remove_ledger(table: str, row_id: int):
    def run(conn):
        result = delete_ledger(conn, table, row_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Not found")
        return result

    return _write(run)
