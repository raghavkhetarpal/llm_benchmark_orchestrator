import streamlit as st
import pandas as pd

def render_queue_depth(container, snapshot: dict):
    queue_depth = snapshot.get("queue_depth", 0)
    jobs_by_priority = snapshot.get("jobs_by_priority", {})
    dead_letter = snapshot.get("dead_letter_count", 0)
    
    with container.container():
        st.subheader("Queue Status")
        col1, col2 = st.columns(2)
        col1.metric("Queue Depth", queue_depth)
        col2.metric("Dead Letter Jobs", dead_letter)
        
        if jobs_by_priority:
            df = pd.DataFrame(list(jobs_by_priority.items()), columns=["Priority", "Count"])
            df["Priority"] = df["Priority"].astype(str)
            st.bar_chart(df, x="Priority", y="Count")
        else:
            st.write("No jobs in queue by priority.")
