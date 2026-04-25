"""DB初期化・保有データ投入・初回価格取得"""
import os
import sqlite3
from datetime import datetime, timezone

import yfinance as yf

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "portfolio.db")

# 保有ポートフォリオ初期データ
# accum_type: 'daily' | 'monthly_on_28' | 'none'
# accum_per_txn: 1回あたりの積立額（円）
HOLDINGS = [
    {"ticker": "VT",   "name": "オルカン",       "units_display": "6098口",         "cost_jpy": 21810, "accum_type": "none",          "accum_per_txn": 0},
    {"ticker": "SPY",  "name": "S&P500",          "units_display": "4330口",         "cost_jpy": 18045, "accum_type": "daily",         "accum_per_txn": 200},
    {"ticker": "ACWI", "name": "全世界バランス",  "units_display": "8278口",         "cost_jpy": 10850, "accum_type": "daily",         "accum_per_txn": 200},
    {"ticker": "GLD",  "name": "純金ファンド",    "units_display": "908口",          "cost_jpy":  5123, "accum_type": "monthly_on_28", "accum_per_txn": 5000},
    {"ticker": "NVDA", "name": "NVDA",            "units_display": "0.0727520836株", "cost_jpy":  2380, "accum_type": "none",          "accum_per_txn": 0},
    {"ticker": "GLD",  "name": "ゴールドコース",  "units_display": "0.0509324068株", "cost_jpy":  3478, "accum_type": "none",          "accum_per_txn": 0},
]


def create_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS holdings (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker          TEXT    NOT NULL,
            name            TEXT    NOT NULL,
            units_display   TEXT    NOT NULL,
            implied_shares  REAL,
            cost_jpy        REAL    NOT NULL,
            accum_type      TEXT    NOT NULL DEFAULT 'none',
            accum_per_txn   INTEGER NOT NULL DEFAULT 0,
            created_at      TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS prices (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT    NOT NULL,
            price_usd   REAL    NOT NULL,
            usdjpy      REAL    NOT NULL,
            price_jpy   REAL    NOT NULL,
            fetched_at  TEXT    NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_prices_ticker_time
            ON prices (ticker, fetched_at DESC);

        CREATE TABLE IF NOT EXISTS accumulation_records (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT    NOT NULL,
            amount_jpy  INTEGER NOT NULL,
            recorded_at TEXT    NOT NULL,
            note        TEXT    NOT NULL DEFAULT ''
        );
    """)
    conn.commit()


def insert_holdings(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM holdings").fetchone()[0] > 0:
        print("保有データは既に存在します。スキップします。")
        return

    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        """INSERT INTO holdings
               (ticker, name, units_display, cost_jpy, accum_type, accum_per_txn, created_at)
           VALUES
               (:ticker, :name, :units_display, :cost_jpy, :accum_type, :accum_per_txn, :created_at)""",
        [{**h, "created_at": now} for h in HOLDINGS],
    )
    conn.commit()
    print("保有データを初期投入しました")


def fetch_initial_prices(conn: sqlite3.Connection) -> None:
    try:
        usdjpy = float(yf.Ticker("JPY=X").fast_info.last_price)
        print(f"USD/JPY: {usdjpy:.2f}")
    except Exception as e:
        print(f"USDJPY取得失敗: {e}  → フォールバック 150.0 を使用")
        usdjpy = 150.0

    tickers = [r[0] for r in conn.execute("SELECT DISTINCT ticker FROM holdings").fetchall()]
    now = datetime.now(timezone.utc).isoformat()

    for ticker in tickers:
        try:
            price_usd = float(yf.Ticker(ticker).fast_info.last_price)
            price_jpy = price_usd * usdjpy
            conn.execute(
                "INSERT INTO prices (ticker, price_usd, usdjpy, price_jpy, fetched_at) VALUES (?,?,?,?,?)",
                (ticker, price_usd, usdjpy, price_jpy, now),
            )
            conn.execute(
                """UPDATE holdings SET implied_shares = cost_jpy / ?
                   WHERE ticker = ? AND implied_shares IS NULL""",
                (price_jpy, ticker),
            )
            print(f"  {ticker}: ${price_usd:.2f} → ¥{price_jpy:,.0f}")
        except Exception as e:
            print(f"  {ticker}: 取得失敗 → {e}")

    conn.commit()
    print("価格取得が完了しました")


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    create_tables(conn)
    insert_holdings(conn)
    fetch_initial_prices(conn)
    conn.close()
    print(f"\nDB: {DB_PATH}")


if __name__ == "__main__":
    main()
