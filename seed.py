import asyncio
import dotenv
import uuid
import json

dotenv.load_dotenv(".env")
from db.postgres import get_pool

async def insert():
    pool = await get_pool()
    for i in range(5):
        job_id = uuid.uuid4()
        models_list = ["llama-3.1-8b-instant"]
        
        await pool.execute(
            "INSERT INTO jobs (job_id, prompt, models, priority, status, created_at) "
            "VALUES ($1, $2, $3, $4, $5, NOW() - interval '5 minutes')", 
            job_id, f"test prompt {i}", models_list, 5, "done"
        )
        
        res_id = uuid.uuid4()
        await pool.execute(
            "INSERT INTO results (result_id, job_id, model, response, latency_ms, tokens_used, retry_count, created_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, NOW() - interval '4 minutes')", 
            res_id, job_id, "llama-3.1-8b-instant", "done", 555, 10, 0
        )
        
        score_id = uuid.uuid4()
        await pool.execute(
            "INSERT INTO scores (score_id, result_id, model, accuracy, relevance, coherence, safety, conciseness, created_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW() - interval '3 minutes')", 
            score_id, res_id, "llama-3.1-8b-instant", 10, 10, 10, 10, 10
        )
        
        # insert a latency record
        await pool.execute(
            "INSERT INTO latency_series (job_id, model, latency_ms, ts) "
            "VALUES ($1, $2, $3, NOW())", 
            job_id, "llama-3.1-8b-instant", 555
        )
    print("done")

asyncio.run(insert())
