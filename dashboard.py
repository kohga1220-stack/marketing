"""Streamlit ポートフォリオダッシュボード"""
import os
import sqlite3
from datetime import datetime, timezone

import pandas as pd
import plotly.express as px
import streamlit as st

from init_db import DB_PATH, main as init_db_main

# 起動時に DB を自動初期化
if not os.path.exists(DB_PATH):
    init_db_main()

st.set_page_config(
    page_title="ポートフォリオ",
    page_icon="📈",
    layout="wide",
)


# ── helpers ────────────────────────────────────────────────────────────────

def get_conn() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH)


@st.cache_data(ttl=60)
def load_portfolio() -> pd.DataFrame:
    conn = get_conn()
    latest_prices = pd.read_sql(
        """SELECT ticker, price_usd, usdjpy, price_jpy
           FROM prices
           WHERE (ticker, fetched_at) IN (
               SELECT ticker, MAX(fetched_at) FROM prices GROUP BY ticker
           )""",
        conn,
    )
    holdings = pd.read_sql("SELECT * FROM holdings", conn)
    conn.close()

    df = holdings.merge(latest_prices, on="ticker", how="left")
    df["current_jpy"] = (df["implied_shares"] * df["price_jpy"]).fillna(df["cost_jpy"])
    df["gain_jpy"] = df["current_jpy"] - df["cost_jpy"]
    df["gain_pct"] = (df["gain_jpy"] / df["cost_jpy"] * 100).round(2)
    return df


def monthly_accum_total(df: pd.DataFrame) -> int:
    total = 0
    for _, row in df.iterrows():
        if row["accum_type"] == "daily":
            total += row["accum_per_txn"] * 30
        elif row["accum_type"] == "monthly_on_28":
            total += row["accum_per_txn"]
    return total


def accum_label(row) -> str:
    if row["accum_type"] == "daily":
        return f"毎日 ¥{row['accum_per_txn']:,}"
    if row["accum_type"] == "monthly_on_28":
        return f"毎月28日 ¥{row['accum_per_txn']:,}"
    return "なし"


# ── page ───────────────────────────────────────────────────────────────────

st.title("📈 ポートフォリオ")
st.caption(f"表示時刻: {datetime.now().strftime('%Y/%m/%d %H:%M')}")

if st.button("🔄 データ再読込"):
    st.cache_data.clear()
    st.rerun()

df = load_portfolio()

if df.empty:
    st.warning("データがありません。`python3 init_db.py` を実行してください。")
    st.stop()

total_value = df["current_jpy"].sum()
total_cost  = df["cost_jpy"].sum()
total_gain  = total_value - total_cost
gain_pct    = total_gain / total_cost * 100 if total_cost else 0
monthly     = monthly_accum_total(df)

# ── KPI ────────────────────────────────────────────────────────────────────

c1, c2, c3, c4 = st.columns(4)
c1.metric("総評価額",   f"¥{total_value:,.0f}")
c2.metric(
    "損益",
    f"¥{total_gain:,.0f}",
    delta=f"{gain_pct:+.2f}%",
    delta_color="normal",
)
c3.metric("月間積立額（概算）", f"¥{monthly:,}")
c4.metric("銘柄数", len(df))

st.divider()

# ── donut + table ──────────────────────────────────────────────────────────

col_l, col_r = st.columns([2, 3])

with col_l:
    fig_donut = px.pie(
        df,
        values="current_jpy",
        names="name",
        title="構成比",
        hole=0.45,
    )
    fig_donut.update_traces(textposition="inside", textinfo="percent+label")
    fig_donut.update_layout(showlegend=False)
    st.plotly_chart(fig_donut, use_container_width=True)

with col_r:
    st.subheader("保有一覧")
    table = df.assign(積立=df.apply(accum_label, axis=1))[[
        "name", "ticker", "units_display",
        "cost_jpy", "current_jpy", "gain_jpy", "gain_pct", "積立",
    ]].rename(columns={
        "name":          "銘柄名",
        "ticker":        "ティッカー",
        "units_display": "保有数量",
        "cost_jpy":      "取得額(¥)",
        "current_jpy":   "評価額(¥)",
        "gain_jpy":      "損益(¥)",
        "gain_pct":      "損益率(%)",
    })

    styled = (
        table.style
        .format({
            "取得額(¥)": "{:,.0f}",
            "評価額(¥)": "{:,.0f}",
            "損益(¥)":   "{:+,.0f}",
            "損益率(%)": "{:+.2f}",
        })
        .applymap(
            lambda v: "color: green" if isinstance(v, float) and v > 0
                      else ("color: red" if isinstance(v, float) and v < 0 else ""),
            subset=["損益(¥)", "損益率(%)"],
        )
    )
    st.dataframe(styled, use_container_width=True, hide_index=True)

st.divider()

# ── price history ──────────────────────────────────────────────────────────

st.subheader("価格履歴")

tickers = sorted(df["ticker"].unique().tolist())
selected = st.selectbox("ティッカーを選択", tickers)

conn = get_conn()
hist = pd.read_sql(
    "SELECT fetched_at, price_jpy FROM prices WHERE ticker = ? ORDER BY fetched_at",
    conn,
    params=(selected,),
)
conn.close()

if hist.empty:
    st.info("価格履歴がまだありません。fetch_prices.py を実行すると蓄積されます。")
else:
    hist["fetched_at"] = pd.to_datetime(hist["fetched_at"])
    fig_line = px.line(
        hist,
        x="fetched_at",
        y="price_jpy",
        title=f"{selected} 価格履歴 (¥)",
        labels={"fetched_at": "日時", "price_jpy": "価格 (¥)"},
    )
    st.plotly_chart(fig_line, use_container_width=True)

st.divider()

# ── accumulation form ──────────────────────────────────────────────────────

st.subheader("積み立て記録")

with st.expander("積み立てを追加する"):
    with st.form("accum_form"):
        f_ticker = st.selectbox("ティッカー", tickers)
        f_amount = st.number_input("金額 (円)", min_value=1, step=100, value=200)
        f_date   = st.date_input("日付", value=datetime.today())
        f_note   = st.text_input("メモ", value="")
        if st.form_submit_button("追加"):
            conn = get_conn()
            conn.execute(
                "INSERT INTO accumulation_records (ticker, amount_jpy, recorded_at, note) VALUES (?,?,?,?)",
                (f_ticker, f_amount, str(f_date), f_note),
            )
            conn.commit()
            conn.close()
            st.success(f"{f_ticker} ¥{f_amount:,} を記録しました")
            st.rerun()

conn = get_conn()
records = pd.read_sql(
    """SELECT ticker, amount_jpy, recorded_at, note
       FROM accumulation_records
       ORDER BY recorded_at DESC
       LIMIT 30""",
    conn,
)
conn.close()

if not records.empty:
    st.dataframe(
        records.rename(columns={
            "ticker":      "ティッカー",
            "amount_jpy":  "金額(¥)",
            "recorded_at": "日付",
            "note":        "メモ",
        }),
        use_container_width=True,
        hide_index=True,
    )
