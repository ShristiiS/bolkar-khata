import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.calc import (
    customer_balances,
    customer_detail,
    expenses_list,
    expenses_today,
    low_stock,
    money,
    munafa_today,
    page_rows,
    purchase_entries,
    purchases_list,
    returns_list,
    sales_list,
    sales_today,
    sales_totals,
    stock_list,
    supplier_detail,
    supplier_dues,
    supplier_items,
    udhaar_entries,
)
from app.db import get_conn, init_db, now_ist, seed_if_empty
from app.understand import local_ai_status, ovh_ai_status, understand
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
CLIPS_DIR = DATA_DIR / "clips"
INDEX_FILE = BASE_DIR / "static" / "index.html"
MAX_CLIP_BYTES = 2 * 1024 * 1024
CLIP_TYPES = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    seed_if_empty()
    yield


app = FastAPI(title="Bolkar Khata", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(INDEX_FILE)


@app.get("/api/health")
def health():
    try:
        local_ai, local_model = local_ai_status()
    except Exception:
        local_ai, local_model = "off", os.environ.get("LOCAL_MODEL", "").strip() or "qwen3:1.7b"
    try:
        ovh_ai = ovh_ai_status()
    except Exception:
        ovh_ai = "off"
    return {
        "status": "ok",
        "app": "Bolkar Khata",
        "free_ai": "on",
        "ovh_ai": ovh_ai,
        "local_ai": local_ai,
        "local_model": local_model,
    }


def _stamp() -> str:
    return now_ist().strftime("%Y-%m-%dT%H:%M:%S")


def _clip_type(header: str | None) -> str | None:
    media = (header or "").split(";", 1)[0].strip().lower()
    return CLIP_TYPES.get(media)


def _entry_day_span(from_day: str | None, to_day: str | None):
    span = _from_to(from_day, to_day)
    if span is not None:
        return span[1], span[2]
    today = now_ist().strftime("%Y-%m-%d")
    return today, today


@app.post("/api/entries")
def post_entry(body: dict = Body(...)):
    raw = body.get("transcript")
    transcript = _text(raw if isinstance(raw, str) else None)
    if transcript is None:
        raise HTTPException(status_code=422, detail="transcript is required")
    raw_lang = body.get("lang")
    lang = _text(raw_lang if isinstance(raw_lang, str) else None)
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "INSERT INTO entries (transcript, lang, created_at) VALUES (?, ?, ?)",
            (transcript, lang, _stamp()),
        )
        conn.commit()
        return {"id": cur.lastrowid}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.get("/api/entries")
def list_entries(
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int = 50,
):
    if limit < 1:
        raise HTTPException(status_code=422, detail="limit must be 1 or more")
    start, end = _entry_day_span(from_day, to_day)

    def read(conn):
        rows = conn.execute(
            """
            SELECT id, transcript, lang, created_at, clip_path
            FROM entries
            WHERE substr(created_at, 1, 10) >= ?
              AND substr(created_at, 1, 10) <= ?
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (start, end, limit),
        ).fetchall()
        return {
            "from": start,
            "to": end,
            "entries": [
                {
                    "id": row["id"],
                    "transcript": row["transcript"],
                    "lang": row["lang"],
                    "created_at": row["created_at"],
                    "has_clip": bool(row["clip_path"]),
                }
                for row in rows
            ],
        }

    return _query(read)


@app.put("/api/entries/{entry_id}/clip")
async def put_entry_clip(entry_id: int, request: Request):
    ext = _clip_type(request.headers.get("content-type"))
    if ext is None:
        return JSONResponse(status_code=415, content={"status": "bad_type"})
    payload = await request.body()
    if len(payload) > MAX_CLIP_BYTES:
        return JSONResponse(status_code=413, content={"status": "too_big"})
    if not payload:
        return JSONResponse(status_code=400, content={"status": "empty"})

    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT id, clip_path FROM entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Not found")
        CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        relative = f"clips/{entry_id}.{ext}"
        target = CLIPS_DIR / f"{entry_id}.{ext}"
        target.write_bytes(payload)
        previous = row["clip_path"]
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "UPDATE entries SET clip_path = ? WHERE id = ?",
                (relative, entry_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            if target.is_file():
                target.unlink()
            raise
    finally:
        conn.close()

    if previous and previous != relative:
        old = (DATA_DIR / previous).resolve()
        if old.parent == CLIPS_DIR.resolve() and old.is_file():
            old.unlink()
    return {"status": "saved"}


@app.get("/api/entries/{entry_id}/clip")
def get_entry_clip(entry_id: int):
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT clip_path FROM entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or not row["clip_path"]:
        raise HTTPException(status_code=404, detail="Not found")
    path = (DATA_DIR / row["clip_path"]).resolve()
    root = CLIPS_DIR.resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    media = {
        ".webm": "audio/webm",
        ".ogg": "audio/ogg",
        ".mp4": "audio/mp4",
    }.get(path.suffix.lower())
    if media is None:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type=media)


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


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _choice(value: str | None, allowed: set, message: str) -> str | None:
    text = _text(value)
    if text is None:
        return None
    if text not in allowed:
        raise HTTPException(status_code=422, detail=message)
    return text


def _paging(limit: int | None, offset: int | None, engaged: bool):
    if limit is None and offset is None and not engaged:
        return None, 0
    if limit is None:
        limit = 20
    if offset is None:
        offset = 0
    if limit < 0 or offset < 0:
        raise HTTPException(status_code=422, detail="limit and offset must be 0 or more")
    return limit, offset


def _span(range_name: str | None):
    name = _text(range_name)
    if name is None or name == "sab":
        return ("all",), name
    today = now_ist().date()
    if name == "aaj":
        start = today
    elif name == "hafta":
        start = today - timedelta(days=6)
    elif name == "mahina":
        start = today - timedelta(days=29)
    else:
        raise HTTPException(
            status_code=422,
            detail="range must be aaj, hafta, mahina, or sab",
        )
    return ("span", start.isoformat(), today.isoformat()), name


def _window(range_name: str | None, date: str | None):
    if _text(range_name) is None:
        return ("day", _day(date)), None
    return _span(range_name)


def _iso_day(value: str | None, label: str):
    text = _text(value)
    if text is None:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{label} must be YYYY-MM-DD")
    return parsed.strftime("%Y-%m-%d")


def _from_to(from_day: str | None, to_day: str | None):
    start = _iso_day(from_day, "from")
    end = _iso_day(to_day, "to")
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise HTTPException(status_code=422, detail="from and to must both be YYYY-MM-DD")
    if start > end:
        raise HTTPException(status_code=422, detail="from must be on or before to")
    return ("span", start, end)


def _dated(window, range_name, **payload):
    span = payload.pop("_span", None)
    body = {}
    if span is not None:
        body["from"] = span[1]
        body["to"] = span[2]
    elif range_name is None:
        body["date"] = window[1]
    else:
        body["range"] = range_name
    body.update(payload)
    return body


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
def stock(
    q: str | None = None,
    filter: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    choice = _choice(filter, {"all", "low"}, "filter must be all or low")
    engaged = any(value is not None for value in (query, choice, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        rows = stock_list(conn, query, choice == "low")
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        if not engaged:
            return page
        return {"items": page, "total_count": total, "has_more": has_more}

    return _query(read)


@app.get("/api/sales")
def sales(
    date: str | None = None,
    q: str | None = None,
    range: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is not None:
        window, range_name = span, None
    else:
        window, range_name = _window(range, date)
    engaged = any(value is not None for value in (query, range_name, span, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        rows = sales_list(conn, window, query)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        return _dated(
            window,
            range_name,
            _span=span,
            sales=page,
            totals=sales_totals(rows),
            total_count=total,
            has_more=has_more,
        )

    return _query(read)


@app.get("/api/udhaar/entries")
def udhaar_entry_list(
    q: str | None = None,
    range: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is not None:
        window, range_name = span, None
    else:
        window, range_name = _span(range)
    page_limit, page_offset = _paging(limit, offset, True)

    def read(conn):
        rows = udhaar_entries(conn, query, window)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        payload = {"entries": page, "total_count": total, "has_more": has_more}
        if span is not None:
            payload["from"] = span[1]
            payload["to"] = span[2]
        elif range_name is not None:
            payload["range"] = range_name
        return payload

    return _query(read)


@app.get("/api/udhaar/customers")
def udhaar_customers(
    q: str | None = None,
    filter: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    choice = _choice(filter, {"baaki", "all"}, "filter must be baaki or all")
    engaged = any(value is not None for value in (query, choice, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        return customer_balances(
            conn,
            q=query,
            baaki_only=(choice == "baaki"),
            limit=page_limit,
            offset=page_offset,
        )

    return _query(read)


@app.get("/api/udhaar/customers/{customer_id}")
def udhaar_customer(
    customer_id: int,
    limit: int | None = None,
    offset: int | None = None,
):
    page_limit, page_offset = _paging(
        limit, offset, limit is not None or offset is not None
    )

    def read(conn):
        detail = customer_detail(conn, customer_id, page_limit, page_offset)
        if detail is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        return detail

    return _query(read)


@app.get("/api/purchases/entries")
def purchase_entry_list(
    q: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is None:
        today = now_ist().strftime("%Y-%m-%d")
        span = ("span", today, today)
    page_limit, page_offset = _paging(limit, offset, True)

    def read(conn):
        rows = purchase_entries(conn, query, span)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        return {
            "from": span[1],
            "to": span[2],
            "entries": page,
            "total_count": total,
            "has_more": has_more,
        }

    return _query(read)


@app.get("/api/purchases")
def purchases(
    date: str | None = None,
    q: str | None = None,
    range: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is not None:
        window, range_name = span, None
    else:
        window, range_name = _window(range, date)
    engaged = any(value is not None for value in (query, range_name, span, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        rows = purchases_list(conn, window, query)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        return _dated(
            window,
            range_name,
            _span=span,
            purchases=page,
            total_count=total,
            has_more=has_more,
        )

    return _query(read)


@app.get("/api/suppliers")
def suppliers(
    q: str | None = None,
    filter: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    choice = _choice(filter, {"baaki", "all"}, "filter must be baaki or all")
    engaged = any(value is not None for value in (query, choice, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        return supplier_dues(
            conn,
            q=query,
            baaki_only=(choice == "baaki"),
            limit=page_limit,
            offset=page_offset,
        )

    return _query(read)


@app.get("/api/suppliers/{supplier_id}/items")
def supplier_item_list(supplier_id: int):
    def read(conn):
        items = supplier_items(conn, supplier_id)
        if items is None:
            raise HTTPException(status_code=404, detail="Supplier not found")
        return items

    return _query(read)


@app.get("/api/suppliers/{supplier_id}")
def supplier(
    supplier_id: int,
    limit: int | None = None,
    offset: int | None = None,
):
    page_limit, page_offset = _paging(
        limit, offset, limit is not None or offset is not None
    )

    def read(conn):
        detail = supplier_detail(conn, supplier_id, page_limit, page_offset)
        if detail is None:
            raise HTTPException(status_code=404, detail="Supplier not found")
        return detail

    return _query(read)


@app.get("/api/expenses")
def expenses(
    date: str | None = None,
    q: str | None = None,
    range: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is not None:
        window, range_name = span, None
    else:
        window, range_name = _window(range, date)
    engaged = any(value is not None for value in (query, range_name, span, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        rows = expenses_list(conn, window, query)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        return _dated(
            window,
            range_name,
            _span=span,
            expenses=page,
            total=money(sum(row["amount"] for row in rows)),
            count=total,
            total_count=total,
            has_more=has_more,
        )

    return _query(read)


@app.get("/api/returns")
def returns(
    date: str | None = None,
    q: str | None = None,
    range: str | None = None,
    from_day: str | None = Query(None, alias="from"),
    to_day: str | None = Query(None, alias="to"),
    limit: int | None = None,
    offset: int | None = None,
):
    query = _text(q)
    span = _from_to(from_day, to_day)
    if span is not None:
        window, range_name = span, None
    else:
        window, range_name = _window(range, date)
    engaged = any(value is not None for value in (query, range_name, span, limit, offset))
    page_limit, page_offset = _paging(limit, offset, engaged)

    def read(conn):
        rows = returns_list(conn, window, query)
        page, total, has_more = page_rows(rows, page_limit, page_offset)
        public = [
            {
                "id": row["id"],
                "item_name": row["item_name"],
                "qty": row["qty"],
                "amount": row["amount"],
                "created_at": row["created_at"],
                "udhaar_customer": row.get("udhaar_customer"),
            }
            for row in page
        ]
        return _dated(
            window,
            range_name,
            _span=span,
            returns=public,
            total=money(sum(row["amount"] for row in rows)),
            returns_loss=money(sum(row["amount"] - row["cost"] for row in rows if not row.get("udhaar_id"))),
            total_count=total,
            has_more=has_more,
        )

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


@app.post("/api/voice")
def post_voice(body: dict = Body(...)):
    return _write(lambda conn: understand(conn, body))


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
