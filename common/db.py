"""SQLite database for earnings candidates, hype scores, and chain snapshots."""

import csv
import io
import logging
import os
import sqlite3
from typing import Optional

logger = logging.getLogger(__name__)

_DB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_DB_PATH = os.path.join(_DB_DIR, "earningsbot.db")


def _get_conn() -> sqlite3.Connection:
    os.makedirs(_DB_DIR, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create all tables if they don't exist."""
    conn = _get_conn()
    conn.executescript(_SCHEMA)
    conn.close()
    logger.info(f"[DB] Initialized database at {_DB_PATH}")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS earnings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT NOT NULL,
    earnings_date   TEXT NOT NULL,
    market_cap      REAL,
    sector          TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(ticker, earnings_date)
);

CREATE TABLE IF NOT EXISTS hype_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT NOT NULL,
    earnings_date   TEXT NOT NULL,
    scored_at       TEXT DEFAULT (datetime('now')),
    reddit_score    REAL DEFAULT 0,
    stocktwits_score REAL DEFAULT 0,
    twitter_score   REAL DEFAULT 0,
    gtrends_score   REAL DEFAULT 0,
    composite_score REAL DEFAULT 0,
    reddit_mentions INTEGER DEFAULT 0,
    stocktwits_mentions INTEGER DEFAULT 0,
    twitter_mentions INTEGER DEFAULT 0,
    FOREIGN KEY (ticker, earnings_date) REFERENCES earnings(ticker, earnings_date)
);

CREATE TABLE IF NOT EXISTS chain_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT NOT NULL,
    earnings_date   TEXT NOT NULL,
    snapshot_at     TEXT DEFAULT (datetime('now')),
    option_symbol   TEXT NOT NULL,
    expiry          TEXT NOT NULL,
    strike          REAL NOT NULL,
    contract_type   TEXT NOT NULL,
    bid             REAL,
    ask             REAL,
    mid             REAL,
    iv              REAL,
    delta           REAL,
    gamma           REAL,
    theta           REAL,
    vega            REAL,
    volume          INTEGER,
    open_interest   INTEGER,
    underlying_price REAL,
    FOREIGN KEY (ticker, earnings_date) REFERENCES earnings(ticker, earnings_date)
);

CREATE INDEX IF NOT EXISTS idx_hype_ticker_date ON hype_scores(ticker, earnings_date);
CREATE INDEX IF NOT EXISTS idx_snapshots_ticker_date ON chain_snapshots(ticker, earnings_date);
"""


# ── Convenience helpers ──

def upsert_earnings(ticker: str, earnings_date: str, market_cap: Optional[float] = None,
                    sector: Optional[str] = None):
    conn = _get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO earnings (ticker, earnings_date, market_cap, sector) VALUES (?, ?, ?, ?)",
        (ticker, earnings_date, market_cap, sector),
    )
    conn.commit()
    conn.close()


def insert_hype_score(ticker: str, earnings_date: str, reddit: float = 0, stocktwits: float = 0,
                      twitter: float = 0, gtrends: float = 0, composite: float = 0,
                      reddit_mentions: int = 0, stocktwits_mentions: int = 0,
                      twitter_mentions: int = 0):
    conn = _get_conn()
    conn.execute(
        """INSERT INTO hype_scores
           (ticker, earnings_date, reddit_score, stocktwits_score, twitter_score,
            gtrends_score, composite_score, reddit_mentions, stocktwits_mentions, twitter_mentions)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (ticker, earnings_date, reddit, stocktwits, twitter, gtrends, composite,
         reddit_mentions, stocktwits_mentions, twitter_mentions),
    )
    conn.commit()
    conn.close()


def insert_chain_snapshot(rows: list[dict]):
    if not rows:
        return
    conn = _get_conn()
    conn.executemany(
        """INSERT INTO chain_snapshots
           (ticker, earnings_date, option_symbol, expiry, strike, contract_type,
            bid, ask, mid, iv, delta, gamma, theta, vega, volume, open_interest, underlying_price)
           VALUES (:ticker, :earnings_date, :option_symbol, :expiry, :strike, :contract_type,
                   :bid, :ask, :mid, :iv, :delta, :gamma, :theta, :vega, :volume,
                   :open_interest, :underlying_price)""",
        rows,
    )
    conn.commit()
    conn.close()


def get_top_candidates(min_score: float, upcoming_only: bool = True) -> list[dict]:
    conn = _get_conn()
    query = """
        SELECT h.ticker, h.earnings_date, h.composite_score, h.scored_at,
               h.reddit_mentions, h.stocktwits_mentions, h.twitter_mentions
        FROM hype_scores h
        JOIN earnings e ON h.ticker = e.ticker AND h.earnings_date = e.earnings_date
        WHERE h.composite_score >= ?
    """
    params = [min_score]
    if upcoming_only:
        query += " AND e.earnings_date >= date('now')"
    query += " ORDER BY h.composite_score DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def export_csv(table: str) -> str:
    conn = _get_conn()
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    conn.close()
    if not rows:
        return ""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(rows[0].keys())
    writer.writerows([tuple(r) for r in rows])
    return output.getvalue()
