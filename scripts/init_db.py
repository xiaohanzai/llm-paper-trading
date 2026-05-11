"""Create data/trader.db with the v1.1 §2 schema. Idempotent."""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "trader.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT NOT NULL,
    tick_key        TEXT NOT NULL,
    summary         TEXT NOT NULL,
    full_reasoning  TEXT,
    skills_used     TEXT,
    action          TEXT,
    tickers         TEXT
);

CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_submitted TEXT NOT NULL,
    ib_order_id  INTEGER UNIQUE,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL,
    qty          INTEGER NOT NULL,
    order_type   TEXT NOT NULL,
    limit_price  REAL,
    status       TEXT NOT NULL,
    decision_id  INTEGER REFERENCES decisions(id)
);

CREATE TABLE IF NOT EXISTS fills (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    ib_order_id INTEGER NOT NULL,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL,
    qty         INTEGER NOT NULL,
    price       REAL NOT NULL,
    commission  REAL
);

CREATE TABLE IF NOT EXISTS positions_snapshot (
    ts        TEXT NOT NULL,
    symbol    TEXT NOT NULL,
    qty       INTEGER NOT NULL,
    avg_cost  REAL NOT NULL,
    mkt_price REAL,
    unrealized REAL,
    PRIMARY KEY (ts, symbol)
);

CREATE TABLE IF NOT EXISTS nav_snapshot (
    ts            TEXT PRIMARY KEY,
    net_liq       REAL NOT NULL,
    cash          REAL NOT NULL,
    buying_power  REAL NOT NULL,
    day_pnl       REAL,
    unrealized    REAL,
    realized_ytd  REAL
);

CREATE TABLE IF NOT EXISTS theses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol        TEXT NOT NULL,
    opened_ts     TEXT NOT NULL,
    closed_ts     TEXT,
    state         TEXT NOT NULL,
    thesis        TEXT NOT NULL,
    target_price  REAL,
    stop_price    REAL,
    invalidation  TEXT,
    outcome       TEXT
);

CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
CREATE INDEX IF NOT EXISTS idx_orders_ts    ON orders(ts_submitted);
CREATE INDEX IF NOT EXISTS idx_positions_ts ON positions_snapshot(ts);
"""


OPENING_NAV = 100_000.0


def main():
    import datetime as dt
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    # Seed an opening NAV snapshot so starting_nav anchors to $100k regardless
    # of when the first trade lands.
    existing = con.execute("SELECT COUNT(*) FROM nav_snapshot").fetchone()[0]
    if not existing:
        ts = dt.datetime.utcnow().isoformat() + "Z"
        con.execute(
            "INSERT INTO nav_snapshot(ts, net_liq, cash, buying_power, day_pnl,"
            " unrealized, realized_ytd) VALUES (?,?,?,?,?,?,?)",
            (ts, OPENING_NAV, OPENING_NAV, OPENING_NAV, 0.0, 0.0, 0.0),
        )
    con.commit()
    con.close()
    print(f"initialized {DB_PATH}")


if __name__ == "__main__":
    main()
