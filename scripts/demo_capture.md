# Demo Capture Script

Follow this script to record a one-take screen-capture showing the end-to-end functionality of the Distributed LLM Benchmark Orchestrator. 

## Preparation

1.  **Environment Check:** Ensure `.env` is fully populated with real API keys for Groq, OpenAI, and Gemini. 
2.  **Reset State:** Clear the databases to ensure a clean dashboard slate.
    ```bash
    # Reset Postgres
    docker compose exec postgres psql -U user -d orchestrator -c "TRUNCATE jobs CASCADE;"
    # Reset Redis
    docker compose exec redis redis-cli FLUSHALL
    ```
3.  **Start Services:**
    *   **Terminal 1 (Left Split - Top):** Start the API/Dispatcher
        ```bash
        uvicorn api.main:app --reload --port 8000
        ```
    *   **Terminal 2 (Left Split - Bottom):** Ready the `curl` command (do not press enter yet).
        ```bash
        curl -X POST "http://localhost:8000/benchmark/run" \
             -H "Content-Type: application/json" \
             -d '{"prompt": "Write a highly detailed explanation of the theory of relativity.", "models": ["llama-3.1-8b-instant", "llama-3.3-70b-versatile", "gemini-3.5-flash"], "priority": 1}'
        ```
    *   **Browser (Right Split):** Open the Streamlit dashboard (`http://localhost:8501`). Start it if you haven't: `PYTHONPATH="." streamlit run dashboard/app.py`. Ensure the dashboard is visible and currently showing empty metrics.

## Recording Sequence

**Action 1: Start Recording.**
Make sure both the terminal window and the browser window are clearly visible.

**Action 2: Submit the Job.**
In Terminal 2, hit `Enter` to run the `curl` command. 
*What to show:* Highlight the immediate JSON response in the terminal, demonstrating the API returning a `202 Accepted` and a `job_id` asynchronously before the job is actually processed.

**Action 3: Observe the Dashboard Spike.**
Move your mouse to the Streamlit dashboard on the right. 
*What to show:* Point to the **Queue Depth** and **Worker Utilization** charts. You should see an immediate spike in queue depth, followed by worker utilization jumping up as the dispatcher acquires tokens and fires off the requests to Groq and Gemini concurrently.

**Action 4: Watch the Live Updates.**
Wait for approximately 15–30 seconds.
*What to show:* The **Win Rate** and **Latency Chart** panels should dynamically update as the different models return their responses, get scored by the Judge, and get flushed to the database. Point out the latency differences (e.g., Groq returning faster than Gemini). If any alerts trigger, show the **System Alerts** panel.

**Action 5: Validate the Data.**
Once the queue depth returns to 0, point to the final state of the **Win Rate** leaderboard and the **Latency Chart** to show the completed evaluation scores (Accuracy, Coherence, Safety, etc.) for the multi-model job.

**Action 6: Stop Recording.**
