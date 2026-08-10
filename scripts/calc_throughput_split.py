import asyncio, asyncpg, os, json
from dotenv import load_dotenv

load_dotenv()
async def main():
    conn = await asyncpg.connect(os.environ['POSTGRES_DSN'])
    
    # We want jobs that completed successfully (done)
    # Get all done jobs and their first dispatch time & last success time
    query = """
    SELECT 
        j.job_id, 
        j.models, 
        j.created_at as job_created_at,
        min(r.created_at) as first_result,
        max(r.created_at) as last_result
    FROM jobs j
    JOIN results r ON j.job_id = r.job_id
    WHERE j.status = 'done' AND left(r.response, 15) != '[Worker Failed]'
    GROUP BY j.job_id, j.models, j.created_at
    """
    
    rows = await conn.fetch(query)
    
    all_jobs = []
    groq_jobs = []
    
    for r in rows:
        models = r['models']
        start = r['job_created_at']
        end = r['last_result']
        all_jobs.append((start, end))
        
        # Check if it has any gemini model
        has_gemini = any('gemini' in m for m in models)
        if not has_gemini:
            groq_jobs.append((start, end))
            
    def calc_throughput(jobs_list, name):
        if not jobs_list:
            print(f"{name}: 0 jobs")
            return
        
        min_start = min(j[0] for j in jobs_list)
        max_end = max(j[1] for j in jobs_list)
        
        total_secs = (max_end - min_start).total_seconds()
        num_jobs = len(jobs_list)
        
        print(f"{name}:")
        print(f"  Total Successful Jobs: {num_jobs}")
        print(f"  Time range (first dispatch to last success): {total_secs:.2f}s")
        if total_secs > 0:
            print(f"  Throughput: {num_jobs / total_secs:.2f} jobs/sec\n")
            
    calc_throughput(all_jobs, "Aggregate Full-Mix (Healthy Path)")
    calc_throughput(groq_jobs, "Groq-Only Models (No Quota Exhaustion)")
    
    await conn.close()

asyncio.run(main())
