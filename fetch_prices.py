"""定期価格取得 (launchd から毎日18:00に実行)"""
import logging
import os
import sqlite3
from datetime import datetime, timezone

import yfinance as yf

_DIR     = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(_DIR, "portfolio.db")
LOG_PATH = os.path.join(_DIR, "fetch_prices.log")

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def fetch_usdjpy() -> float:
    try:
        rate = float(yf.Ticker("JPY=X").fast_info.last_price)
        logging.info(f"USD/JPY: {rate:.2f}")
        return rate
    except Exception as e:
        logging.warning(f"USDJPY fetch failed: {e}  using fallback 150.0")
        return 150.0


def main() -> None:
    logging.info("=== fetch_prices start ===")

    if not os.path.exists(DB_PATH):
        logging.error(f"DB not found: {DB_PATH}  先に init_db.py を実行してください")
        return

    conn = sqlite3.connect(DB_PATH)
    tickers = [r[0] for r in conn.execute("SELECT DISTINCT ticker FROM holdings").fetchall()]

    if not tickers:
        logging.warning("holdings テーブルが空です")
        conn.close()
        return

    usdjpy = fetch_usdjpy()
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
            logging.info(f"{ticker}: ${price_usd:.2f}  ¥{price_jpy:,.0f}")
        except Exception as e:
            logging.error(f"{ticker}: fetch failed — {e}")

    conn.commit()
    conn.close()
    logging.info("=== fetch_prices done ===")


if __name__ == "__main__":
    main()
