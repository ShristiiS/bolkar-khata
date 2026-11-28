-- Bolkar Khata database (SQLite). Times are stored as ISO text in Asia/Kolkata time.

CREATE TABLE IF NOT EXISTS suppliers (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  name  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS items (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT    NOT NULL UNIQUE,
  qty         REAL    NOT NULL DEFAULT 0,
  cp          REAL,
  sp          REAL,
  low_alert   REAL    NOT NULL DEFAULT 5,
  supplier_id INTEGER REFERENCES suppliers(id)
);

CREATE TABLE IF NOT EXISTS customers (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  name  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS entries (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  transcript  TEXT,
  clip_path   TEXT,
  lang        TEXT,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id     INTEGER NOT NULL REFERENCES items(id),
  qty         REAL    NOT NULL,
  amount      REAL    NOT NULL,
  cp_at_sale  REAL    NOT NULL DEFAULT 0,
  mode        TEXT    NOT NULL CHECK (mode IN ('cash','upi')),
  created_at  TEXT    NOT NULL,
  entry_id    INTEGER REFERENCES entries(id)
);

CREATE TABLE IF NOT EXISTS udhaar (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id  INTEGER NOT NULL REFERENCES customers(id),
  type         TEXT    NOT NULL CHECK (type IN ('gave','got')),
  item_id      INTEGER REFERENCES items(id),
  qty          REAL,
  amount       REAL    NOT NULL,
  cost         REAL    NOT NULL DEFAULT 0,
  note         TEXT,
  created_at   TEXT    NOT NULL,
  entry_id     INTEGER REFERENCES entries(id),
  against_id   INTEGER REFERENCES udhaar(id)
);

CREATE TABLE IF NOT EXISTS purchases (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  supplier_id  INTEGER NOT NULL REFERENCES suppliers(id),
  item_id      INTEGER NOT NULL REFERENCES items(id),
  qty          REAL    NOT NULL,
  cost         REAL    NOT NULL,
  paid         TEXT    NOT NULL CHECK (paid IN ('paid','baaki')),
  created_at   TEXT    NOT NULL,
  entry_id     INTEGER REFERENCES entries(id)
);

CREATE TABLE IF NOT EXISTS supplier_payments (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  supplier_id  INTEGER NOT NULL REFERENCES suppliers(id),
  amount       REAL    NOT NULL,
  note         TEXT,
  created_at   TEXT    NOT NULL,
  entry_id     INTEGER REFERENCES entries(id),
  against_id   INTEGER REFERENCES purchases(id)
);

CREATE TABLE IF NOT EXISTS expenses (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  category    TEXT NOT NULL,
  amount      REAL NOT NULL,
  note        TEXT,
  created_at  TEXT NOT NULL,
  entry_id    INTEGER REFERENCES entries(id)
);

CREATE TABLE IF NOT EXISTS returns (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id     INTEGER NOT NULL REFERENCES items(id),
  qty         REAL    NOT NULL,
  amount      REAL    NOT NULL,
  cost        REAL    NOT NULL DEFAULT 0,
  note        TEXT,
  created_at  TEXT    NOT NULL,
  entry_id    INTEGER REFERENCES entries(id)
);
