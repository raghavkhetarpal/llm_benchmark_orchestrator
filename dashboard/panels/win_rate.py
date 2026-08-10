import streamlit as st
import pandas as pd

def render_win_rate(container, snapshot: dict):
    # Could be in "leaderboard" or "win_rate", handling gracefully
    leaderboard = snapshot.get("leaderboard", snapshot.get("win_rate", []))
    
    with container.container():
        st.subheader("Win Rate Leaderboard")
        if not leaderboard:
            st.write("No leaderboard data available.")
            return
            
        df = pd.DataFrame(leaderboard)
        st.dataframe(df.sort_values(by="win_rate_pct", ascending=False), use_container_width=True, hide_index=True)
