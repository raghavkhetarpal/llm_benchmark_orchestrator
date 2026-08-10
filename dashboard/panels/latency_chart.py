import streamlit as st

def render_latency(container, snapshot: dict, previous_snapshot: dict):
    p50_data = snapshot.get("latency_p50", {})
    p99_data = snapshot.get("latency_p99", {})
    
    prev_p50 = previous_snapshot.get("latency_p50", {}) if previous_snapshot else {}
    prev_p99 = previous_snapshot.get("latency_p99", {}) if previous_snapshot else {}
    
    with container.container():
        st.subheader("Latency")
        
        models = set(p50_data.keys()).union(set(p99_data.keys()))
        if not models:
            st.write("No latency data available.")
            return
            
        col_p50, col_p99 = st.columns(2)
        
        with col_p50:
            st.markdown("**p50 Latency (ms)**")
            for model in sorted(models):
                val = p50_data.get(model)
                prev_val = prev_p50.get(model)
                delta = None
                if val is not None and prev_val is not None:
                    delta = val - prev_val
                
                if val is not None:
                    st.metric(label=model, value=f"{val} ms", delta=f"{delta} ms" if delta is not None else None, delta_color="inverse")

        with col_p99:
            st.markdown("**p99 Latency (ms)**")
            for model in sorted(models):
                val = p99_data.get(model)
                prev_val = prev_p99.get(model)
                delta = None
                if val is not None and prev_val is not None:
                    delta = val - prev_val
                
                if val is not None:
                    st.metric(label=model, value=f"{val} ms", delta=f"{delta} ms" if delta is not None else None, delta_color="inverse")
