import streamlit as st

def render_alerts(container, snapshot: dict):
    alerts = snapshot.get("recent_alerts", snapshot.get("alerts", []))
    
    with container.container():
        st.subheader("Regression Alerts")
        if not alerts:
            st.write("No active alerts.")
            return
            
        for alert in alerts:
            model = alert.get("model", "Unknown")
            metric = alert.get("metric", "Unknown")
            delta_pct = alert.get("delta_pct", 0)
            
            st.warning(f"🚨 **{model}** - {metric} dropped by {abs(delta_pct)}%")
