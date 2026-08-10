import asyncio
import os
from dotenv import load_dotenv
load_dotenv()

import streamlit as st

from websocket_client import connect_and_stream
from panels.queue_depth import render_queue_depth
from panels.worker_utilization import render_worker_utilization
from panels.latency_chart import render_latency
from panels.win_rate import render_win_rate
from panels.alerts import render_alerts

st.set_page_config(page_title="Orchestrator Dashboard", layout="wide")

WS_URL = os.getenv("DASHBOARD_WS_URL", "ws://localhost:8000/ws/metrics")

st.title("Distributed LLM Benchmark Orchestrator")

# Create containers
col_top1, col_top2 = st.columns(2)
with col_top1:
    queue_container = st.empty()
with col_top2:
    util_container = st.empty()

col_mid1, col_mid2 = st.columns(2)
with col_mid1:
    latency_container = st.empty()
with col_mid2:
    winrate_container = st.empty()

alerts_container = st.empty()

async def main_loop():
    previous_snapshot = {}
    async for snapshot in connect_and_stream(WS_URL):
        render_queue_depth(queue_container, snapshot)
        render_worker_utilization(util_container, snapshot)
        render_latency(latency_container, snapshot, previous_snapshot)
        render_win_rate(winrate_container, snapshot)
        render_alerts(alerts_container, snapshot)
        previous_snapshot = snapshot

if __name__ == "__main__":
    try:
        asyncio.run(main_loop())
    except KeyboardInterrupt:
        pass
