import os
import sys
import time
import threading
import asyncio
import sqlite3
import math

import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from streamlit_autorefresh import st_autorefresh

from src.config import SETTINGS
from src.db import ensure_db, read_ticks
from src.ingestion import run_ingestion, IngestionState
from src.analytics import resample_ohlcv, compute_pair_analytics, run_adf_test
from src.export_utils import to_csv_bytes
from src.utils import TIMEFRAME_RULES


# ---------- Streamlit Launcher ----------
def _launch_streamlit():
    import streamlit.web.cli as stcli
    sys.argv = ["streamlit", "run", "app.py", "--server.headless=true"]
    sys.exit(stcli.main())


if __name__ == "__main__" and os.environ.get("STREAMLIT_RUN") != "1":
    os.environ["STREAMLIT_RUN"] = "1"
    _launch_streamlit()


# ---------- Page + Theme ----------
st.set_page_config(
    page_title="Gemscap Quant Analytics (Live)",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
      h1, h2, h3 { letter-spacing: 0.3px; }
      .stMetric { background: rgba(255,255,255,0.03); padding: 12px; border-radius: 14px; border: 1px solid rgba(255,255,255,0.06); }
      .stAlert { border-radius: 12px; }
      .small-muted { color: rgba(255,255,255,0.65); font-size: 0.9rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

ensure_db(SETTINGS.DB_PATH)


# ---------- Session State ----------
if "ingestion_state" not in st.session_state:
    st.session_state.ingestion_state = IngestionState()

if "ingestion_thread" not in st.session_state:
    st.session_state.ingestion_thread = None

# ✅ Persist rolling window across reruns / timeframe changes
if "rolling_window" not in st.session_state:
    st.session_state.rolling_window = 60


def start_ingestion(symbols):
    state: IngestionState = st.session_state.ingestion_state
    if state.running:
        return

    def runner():
        async def main():
            await run_ingestion(symbols, state)

        asyncio.run(main())

    t = threading.Thread(target=runner, daemon=True)
    st.session_state.ingestion_thread = t
    t.start()


def stop_ingestion():
    state: IngestionState = st.session_state.ingestion_state
    state.running = False


# ---------- Helpers for dynamic Lookback / Rolling ----------
TIMEFRAME_TO_MINUTES = {
    "1s": 1 / 60,   # 1 second = 1/60 minute
    "1m": 1,
    "5m": 5,
}

def bars_available_for(lookback_minutes: int, timeframe: str) -> int:
    tf_min = TIMEFRAME_TO_MINUTES[timeframe]
    return int(math.floor(lookback_minutes / tf_min))

def lookback_required_for(rolling_bars: int, timeframe: str) -> int:
    tf_min = TIMEFRAME_TO_MINUTES[timeframe]
    return int(math.ceil(rolling_bars * tf_min))


# ---------- Sidebar Controls ----------
st.sidebar.title("Controls")

symbols_default = "BTCUSDT,ETHUSDT"
symbols_in = st.sidebar.text_input("Symbols (comma-separated)", symbols_default)
symbols = [s.strip().upper() for s in symbols_in.split(",") if s.strip()]

pair_a = st.sidebar.selectbox("Asset A", symbols, index=0 if symbols else 0)
pair_b = st.sidebar.selectbox("Asset B", symbols, index=1 if len(symbols) > 1 else 0)

timeframe = st.sidebar.selectbox("Resample timeframe", ["1s", "1m", "5m"], index=0)

# --- Slider caps ---
ROLLING_MIN = 30
ROLLING_MAX_CAP = 500
LOOKBACK_MIN_BASE = 15
BUFFER_MULT = 1.2  # 20% buffer for lookback max


# ---------- ✅ Dynamic Lookback Slider ----------
# Min lookback must support at least ROLLING_MIN bars
lookback_min_dynamic = max(LOOKBACK_MIN_BASE, lookback_required_for(ROLLING_MIN, timeframe))

# Max lookback supports ROLLING_MAX_CAP bars (with buffer)
lookback_max_required = lookback_required_for(ROLLING_MAX_CAP, timeframe)
lookback_max_dynamic = int(math.ceil(lookback_max_required * BUFFER_MULT))

# Keep 1s from becoming too huge but still useful
if timeframe == "1s":
    lookback_max_dynamic = max(60, lookback_max_dynamic)

# Sensible defaults per timeframe
if timeframe == "5m":
    default_lookback = 1800
elif timeframe == "1m":
    default_lookback = 360
else:
    default_lookback = 60

default_lookback = min(max(default_lookback, lookback_min_dynamic), lookback_max_dynamic)

lookback = st.sidebar.slider(
    "Lookback (minutes)",
    min_value=int(lookback_min_dynamic),
    max_value=int(lookback_max_dynamic),
    value=int(default_lookback),
    step=1,
    key="lookback_minutes",
)


# ---------- ✅ Auto-adjust Rolling Window Slider ----------
bars_avail = bars_available_for(lookback, timeframe)

# Rolling max cannot exceed available bars, but also cannot be below ROLLING_MIN
rolling_max_dynamic = min(ROLLING_MAX_CAP, max(ROLLING_MIN, bars_avail))

# Choose a good default rolling per timeframe
if timeframe == "5m":
    default_roll = 360
elif timeframe == "1m":
    default_roll = 120
else:
    default_roll = 300

default_roll = min(max(default_roll, ROLLING_MIN), rolling_max_dynamic)

# Clamp session rolling into valid range when timeframe/lookback changes
st.session_state.rolling_window = min(
    max(int(st.session_state.rolling_window), ROLLING_MIN),
    int(rolling_max_dynamic),
)

rolling_window = st.sidebar.slider(
    "Rolling window (bars)",
    min_value=int(ROLLING_MIN),
    max_value=int(rolling_max_dynamic),
    value=int(st.session_state.rolling_window) if st.session_state.rolling_window else int(default_roll),
    step=10,
    key="rolling_window_slider",
)

# Persist
st.session_state.rolling_window = rolling_window

st.sidebar.caption(f"Bars available: {bars_avail} | Rolling max: {rolling_max_dynamic}")

# If bars available still too low (rare due to dynamic min lookback), stop early
if bars_avail < ROLLING_MIN:
    st.sidebar.error(
        f"Not enough data bars for analytics.\n\n"
        f"Bars available: {bars_avail}\n"
        f"Minimum required: {ROLLING_MIN}\n\n"
        f"Increase Lookback."
    )

st.sidebar.markdown("---")
z_alert_on = st.sidebar.checkbox("Enable Z-Score Alert", value=True)
z_thresh = st.sidebar.slider("Alert threshold |z| >", 1.0, 4.0, 2.0, 0.1)

# ✅ Auto Refresh Controls
st.sidebar.markdown("---")
auto_refresh_on = st.sidebar.checkbox("Auto refresh", value=True)
refresh_ms = st.sidebar.slider("Refresh interval (ms)", 250, 5000, 1000, 250)

if auto_refresh_on:
    st_autorefresh(interval=refresh_ms, key="auto_refresh")

st.sidebar.markdown("---")
col1, col2 = st.sidebar.columns(2)
with col1:
    if st.button("Start Live Feed"):
        start_ingestion(symbols)
with col2:
    if st.button("Stop Feed"):
        stop_ingestion()

state: IngestionState = st.session_state.ingestion_state
st.sidebar.write(f"**Ingestion:** {'RUNNING' if state.running else 'STOPPED'}")
st.sidebar.write(f"**DB:** {SETTINGS.DB_PATH}")

if state.last_error:
    st.sidebar.error(state.last_error)

if state.last_heartbeat:
    st.sidebar.caption(f"Last tick write: {time.strftime('%H:%M:%S', time.localtime(state.last_heartbeat))}")


# ---------- System Health ----------
def get_tick_count():
    try:
        con = sqlite3.connect(str(SETTINGS.DB_PATH))
        n = con.execute("SELECT COUNT(*) FROM ticks").fetchone()[0]
        con.close()
        return int(n)
    except Exception:
        return 0


st.sidebar.markdown("### 🧠 System Health")
tick_count = get_tick_count()
st.sidebar.write(f"Ticks stored: **{tick_count:,}**")
st.sidebar.write(f"Rolling window: **{rolling_window}**")

now = time.time()
if "last_tick_count" not in st.session_state:
    st.session_state.last_tick_count = tick_count
    st.session_state.last_tick_time = now
    ticks_per_sec = 0.0
else:
    dt = max(now - st.session_state.last_tick_time, 1e-6)
    dcount = tick_count - st.session_state.last_tick_count
    ticks_per_sec = max(dcount / dt, 0.0)
    st.session_state.last_tick_count = tick_count
    st.session_state.last_tick_time = now

st.sidebar.metric("Ticks / sec", f"{ticks_per_sec:.1f}")


# ---------- Data Load ----------
# Stop cleanly if still invalid
if bars_avail < ROLLING_MIN:
    st.title("Gemscap Quant Developer Assignment — Live Pair Analytics")
    st.warning("Increase Lookback to generate enough bars for analytics.")
    st.stop()

df_a_ticks = read_ticks(SETTINGS.DB_PATH, pair_a, lookback_minutes=lookback)
df_b_ticks = read_ticks(SETTINGS.DB_PATH, pair_b, lookback_minutes=lookback)

rule = TIMEFRAME_RULES[timeframe]
ohlc_a = resample_ohlcv(df_a_ticks, rule)
ohlc_b = resample_ohlcv(df_b_ticks, rule)

st.title("Gemscap Quant Developer Assignment — Live Pair Analytics")
st.markdown(
    '<div class="small-muted">Real-time tick ingestion → resampling → pair analytics (OLS hedge, spread, z-score, ADF, rolling correlation)</div>',
    unsafe_allow_html=True,
)


# ---------- Main Layout ----------
top_left, top_right = st.columns([1.25, 1])

with top_left:
    st.subheader("📈 Price Charts (Resampled Close)")

    if ohlc_a.empty or ohlc_b.empty:
        st.warning("Not enough data yet. Click **Start Live Feed** and wait 20–60 seconds.")
    else:
        fig = go.Figure()
        fig.add_trace(go.Scatter(name=f"{pair_a} Close", x=ohlc_a.index, y=ohlc_a["close"], mode="lines"))
        fig.add_trace(go.Scatter(
            name=f"{pair_b} Close", x=ohlc_b.index, y=ohlc_b["close"], mode="lines", line=dict(dash="dot")
        ))
        fig.update_layout(
            height=420,
            template="plotly_dark",
            legend=dict(orientation="h"),
            margin=dict(l=10, r=10, t=35, b=10),
        )
        st.plotly_chart(fig, use_container_width=True)

with top_right:
    st.subheader("📊 Key Stats (Near Real-Time)")

    if ohlc_a.empty or ohlc_b.empty:
        st.info("Waiting for data…")
    else:
        hedge, spread, z, corr, stats = compute_pair_analytics(
            ohlc_a["close"], ohlc_b["close"], rolling_window=rolling_window
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Hedge Ratio (OLS)", f"{stats.get('hedge_ratio', float('nan')):.4f}" if pd.notna(stats.get("hedge_ratio", None)) else "NA")
        m2.metric("Spread (last)", f"{stats.get('spread_last', float('nan')):.2f}" if pd.notna(stats.get("spread_last", None)) else "NA")
        m3.metric("Z-Score (last)", f"{stats.get('z_last', float('nan')):.2f}" if pd.notna(stats.get("z_last", None)) else "NA")
        m4.metric("Rolling Corr", f"{stats.get('corr_last', float('nan')):.2f}" if pd.notna(stats.get("corr_last", None)) else "NA")

        if z_alert_on and pd.notna(stats.get("z_last", None)):
            if abs(stats["z_last"]) > z_thresh:
                st.error(f"🚨 ALERT: |Z| = {abs(stats['z_last']):.2f} > {z_thresh:.2f}")
            else:
                st.success(f"✅ Alert OK: |Z| = {abs(stats['z_last']):.2f}")

        st.caption(f"Bars: {stats.get('n_points', 0)} | Timeframe: {timeframe} | Lookback: {lookback}m | Rolling: {rolling_window}")

st.markdown("---")

mid_left, mid_right = st.columns([1.25, 1])

with mid_left:
    st.subheader("📉 Spread & Z-Score (Dual Axis)")

    if ohlc_a.empty or ohlc_b.empty:
        st.info("Waiting for data…")
    else:
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(name="Spread", x=spread.index, y=spread.values, mode="lines"))
        fig2.add_trace(go.Scatter(name="Z-Score", x=z.index, y=z.values, mode="lines", yaxis="y2"))
        fig2.update_layout(
            height=420,
            template="plotly_dark",
            legend=dict(orientation="h"),
            margin=dict(l=10, r=10, t=35, b=10),
            yaxis=dict(title="Spread"),
            yaxis2=dict(title="Z-Score", overlaying="y", side="right"),
        )
        st.plotly_chart(fig2, use_container_width=True)

with mid_right:
    st.subheader("🔗 Rolling Correlation")

    if ohlc_a.empty or ohlc_b.empty:
        st.info("Waiting for data…")
    else:
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(name="Rolling Corr", x=corr.index, y=corr.values, mode="lines"))
        fig3.update_layout(
            height=420,
            template="plotly_dark",
            margin=dict(l=10, r=10, t=35, b=10),
            yaxis=dict(range=[-1, 1]),
        )
        st.plotly_chart(fig3, use_container_width=True)

st.markdown("---")

bottom_left, bottom_right = st.columns([1.25, 1])

with bottom_left:
    st.subheader("🧪 ADF Test (Stationarity) on Spread")
    st.write("Click the button to run ADF on the current spread series (needs enough data).")

    if st.button("Run ADF Test Now"):
        if ohlc_a.empty or ohlc_b.empty:
            st.warning("Not enough data.")
        else:
            pval, stat = run_adf_test(spread)
            if pval is None:
                st.warning("Need more data (at least ~60 points).")
            else:
                st.success(f"ADF p-value: {pval:.6f} | ADF stat: {stat:.4f}")
                st.caption("Lower p-value (e.g., < 0.05) suggests stationarity (mean-reversion-friendly).")

with bottom_right:
    st.subheader("⬇️ Exports")

    if ohlc_a.empty or ohlc_b.empty:
        st.info("Exports will appear after data is available.")
    else:
        export_df = pd.DataFrame(
            {
                f"{pair_a}_close": ohlc_a["close"],
                f"{pair_b}_close": ohlc_b["close"],
                "spread": spread,
                "zscore": z,
                "rolling_corr": corr,
            }
        ).dropna()

        st.download_button(
            "Download Analytics CSV",
            data=to_csv_bytes(export_df),
            file_name=f"analytics_{pair_a}_{pair_b}_{timeframe}.csv",
            mime="text/csv",
        )
        st.download_button(
            "Download Raw Ticks (A) CSV",
            data=to_csv_bytes(df_a_ticks),
            file_name=f"ticks_{pair_a}.csv",
            mime="text/csv",
        )
        st.download_button(
            "Download Raw Ticks (B) CSV",
            data=to_csv_bytes(df_b_ticks),
            file_name=f"ticks_{pair_b}.csv",
            mime="text/csv",
        )

st.caption("Auto-refresh is enabled (if selected). You no longer need to press R.")
