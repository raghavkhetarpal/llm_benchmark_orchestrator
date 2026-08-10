import streamlit as st
import pandas as pd
import altair as alt

def render_worker_utilization(container, snapshot: dict):
    worker_util = snapshot.get("worker_utilization", {})
    
    with container.container():
        st.subheader("Worker Utilization")
        if not worker_util:
            st.write("No worker utilization data.")
            return

        # Prepare data for horizontal bar chart
        data = []
        for model, util in worker_util.items():
            if isinstance(util, dict):
                pct = util.get("utilization_pct", 0)
            else:
                pct = util  # fallback if it's just a number
            
            # Determine color
            if pct < 70:
                color = "#28a745" # Green
            elif pct <= 90:
                color = "#ffc107" # Amber
            else:
                color = "#dc3545" # Red
                
            data.append({"Model": model, "Utilization %": pct, "Color": color})
            
        df = pd.DataFrame(data)
        
        chart = alt.Chart(df).mark_bar().encode(
            x=alt.X("Utilization %:Q", scale=alt.Scale(domain=[0, 100])),
            y=alt.Y("Model:N", sort='-x'),
            color=alt.Color("Color:N", scale=None)  # use the literal color values
        ).properties(height=300)
        
        st.altair_chart(chart, use_container_width=True)
