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


def _ensure_settings_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)"
    )


def get_setting(key: str, default: str) -> str:
    conn = get_conn()
    _ensure_settings_table(conn)
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row[0] if row else default


def set_setting(key: str, value) -> None:
    conn = get_conn()
    _ensure_settings_table(conn)
    conn.execute(
        """INSERT INTO settings (key, value) VALUES (?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        (key, str(value)),
    )
    conn.commit()
    conn.close()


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


@st.cache_data(ttl=60)
def load_prev_change() -> pd.DataFrame:
    """ティッカーごとに「直近日」と「その前の日」の終値を取り、前日比を返す。"""
    conn = get_conn()
    prices = pd.read_sql(
        "SELECT ticker, price_jpy, fetched_at FROM prices ORDER BY fetched_at", conn
    )
    conn.close()
    if prices.empty:
        return pd.DataFrame(columns=["ticker", "prev_price_jpy", "day_change_pct"])

    prices["date"] = pd.to_datetime(prices["fetched_at"]).dt.date
    # 各 (ticker, date) でその日の最終価格を採用
    daily = (
        prices.sort_values("fetched_at")
        .groupby(["ticker", "date"], as_index=False)
        .last()
    )

    rows = []
    for ticker, g in daily.groupby("ticker"):
        g = g.sort_values("date")
        cur = g.iloc[-1]["price_jpy"]
        if len(g) >= 2:
            prev = g.iloc[-2]["price_jpy"]
            pct = (cur - prev) / prev * 100 if prev else None
            rows.append({"ticker": ticker, "prev_price_jpy": prev, "day_change_pct": pct})
        else:
            rows.append({"ticker": ticker, "prev_price_jpy": None, "day_change_pct": None})
    return pd.DataFrame(rows)


@st.cache_data(ttl=60)
def load_value_history() -> pd.DataFrame:
    """日次のポートフォリオ総評価額（¥）を時系列で返す。"""
    conn = get_conn()
    prices = pd.read_sql(
        "SELECT ticker, price_jpy, fetched_at FROM prices ORDER BY fetched_at", conn
    )
    holdings = pd.read_sql("SELECT ticker, implied_shares FROM holdings", conn)
    conn.close()
    if prices.empty:
        return pd.DataFrame(columns=["date", "value_jpy"])

    prices["date"] = pd.to_datetime(prices["fetched_at"]).dt.date
    latest = (
        prices.sort_values("fetched_at")
        .groupby(["date", "ticker"], as_index=False)
        .last()
    )
    # 同一ティッカーの複数保有は株数を合算
    shares = holdings.groupby("ticker", as_index=False)["implied_shares"].sum()
    merged = latest.merge(shares, on="ticker", how="left")
    merged["value_jpy"] = merged["implied_shares"].fillna(0) * merged["price_jpy"]
    daily = merged.groupby("date", as_index=False)["value_jpy"].sum()
    daily["date"] = pd.to_datetime(daily["date"])
    return daily.sort_values("date")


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


# ── sidebar ─────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("⚙️ 設定")
    _default_target = int(float(get_setting("target_jpy", "10000000")))
    target_jpy = st.number_input(
        "目標金額 (¥)",
        min_value=0,
        step=100_000,
        value=_default_target,
        help="目標達成率・積立予測の計算に使います。",
    )
    if st.button("💾 目標を保存"):
        set_setting("target_jpy", target_jpy)
        st.success("保存しました")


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

# 前日比をマージ
prev = load_prev_change()
df = df.merge(prev, on="ticker", how="left")
df["day_change_jpy"] = (
    df["implied_shares"] * (df["price_jpy"] - df["prev_price_jpy"])
).fillna(0)

total_value = df["current_jpy"].sum()
total_cost  = df["cost_jpy"].sum()
total_gain  = total_value - total_cost
gain_pct    = total_gain / total_cost * 100 if total_cost else 0
monthly     = monthly_accum_total(df)

# 前日比（全体）
day_change_jpy = df["day_change_jpy"].sum()
prev_total = total_value - day_change_jpy
day_change_pct = day_change_jpy / prev_total * 100 if prev_total else 0

# ── KPI ────────────────────────────────────────────────────────────────────

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("総評価額", f"¥{total_value:,.0f}")
c2.metric(
    "損益",
    f"¥{total_gain:,.0f}",
    delta=f"{gain_pct:+.2f}%",
    delta_color="normal",
)
c3.metric(
    "前日比",
    f"¥{day_change_jpy:,.0f}",
    delta=f"{day_change_pct:+.2f}%",
    delta_color="normal",
)
c4.metric("月間積立額（概算）", f"¥{monthly:,}")
c5.metric("銘柄数", len(df))

st.divider()

# ── 目標達成率・積立予測 ─────────────────────────────────────────────────────

st.subheader("🎯 目標達成率・積立予測")

if target_jpy <= 0:
    st.info("サイドバーで目標金額を設定してください。")
else:
    achieve_pct = total_value / target_jpy * 100
    remaining = max(target_jpy - total_value, 0)

    g1, g2, g3 = st.columns(3)
    g1.metric("目標金額", f"¥{target_jpy:,.0f}")
    g2.metric("達成率", f"{achieve_pct:.1f}%")
    g3.metric("残り", f"¥{remaining:,.0f}")

    st.progress(min(achieve_pct / 100, 1.0))

    if remaining <= 0:
        st.success("🎉 目標を達成しています！")
    elif monthly > 0:
        months_needed = remaining / monthly
        years = int(months_needed // 12)
        months = int(round(months_needed % 12))
        eta = pd.Timestamp.today() + pd.DateOffset(months=int(round(months_needed)))
        period = (f"約{years}年{months}ヶ月" if years else f"約{months}ヶ月")
        st.caption(
            f"現在の積立ペース（月¥{monthly:,}）で目標まで **{period}**"
            f"（{eta.strftime('%Y年%m月')}頃）。"
            "※価格変動・運用益は考慮しない単純試算です。"
        )
    else:
        st.caption("積立設定がないため、到達時期は試算できません。")

st.divider()

# ── 資産推移グラフ ───────────────────────────────────────────────────────────

st.subheader("💹 資産推移")

value_hist = load_value_history()
if len(value_hist) < 2:
    st.info("推移グラフには2日以上の価格履歴が必要です。fetch_prices.py の蓄積をお待ちください。")
else:
    fig_area = px.area(
        value_hist,
        x="date",
        y="value_jpy",
        title="ポートフォリオ総評価額の推移 (¥)",
        labels={"date": "日付", "value_jpy": "総評価額 (¥)"},
    )
    fig_area.update_traces(line_color="#4fc3f7", fillcolor="rgba(79,195,247,0.2)")
    st.plotly_chart(fig_area, use_container_width=True)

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
        "cost_jpy", "current_jpy", "gain_jpy", "gain_pct",
        "day_change_jpy", "day_change_pct", "積立",
    ]].rename(columns={
        "name":           "銘柄名",
        "ticker":         "ティッカー",
        "units_display":  "保有数量",
        "cost_jpy":       "取得額(¥)",
        "current_jpy":    "評価額(¥)",
        "gain_jpy":       "損益(¥)",
        "gain_pct":       "損益率(%)",
        "day_change_jpy": "前日比(¥)",
        "day_change_pct": "前日比(%)",
    })

    styled = (
        table.style
        .format({
            "取得額(¥)":  "{:,.0f}",
            "評価額(¥)":  "{:,.0f}",
            "損益(¥)":    "{:+,.0f}",
            "損益率(%)":  "{:+.2f}",
            "前日比(¥)":  "{:+,.0f}",
            "前日比(%)":  "{:+.2f}",
        }, na_rep="—")
        .map(
            lambda v: "color: green" if isinstance(v, float) and v > 0
                      else ("color: red" if isinstance(v, float) and v < 0 else ""),
            subset=["損益(¥)", "損益率(%)", "前日比(¥)", "前日比(%)"],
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
