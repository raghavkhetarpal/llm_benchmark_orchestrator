import asyncio, asyncpg, os
from dotenv import load_dotenv

load_dotenv()
async def main():
    conn = await asyncpg.connect(os.environ['POSTGRES_DSN'])
    
    # Query: get all Groq-only done jobs and their dispatch/completion times
    query = """
    SELECT j.job_id, j.models, j.created_at as job_created_at, max(r.created_at) as completed_at
    FROM jobs j
    JOIN results r ON j.job_id = r.job_id
    WHERE j.status = 'done' 
      AND j.created_at < '2026-06-27 18:00:00'
      AND NOT EXISTS (
          SELECT 1 FROM results r2 
          WHERE r2.job_id = j.job_id 
            AND left(r2.response, 15) = '[Worker Failed]'
      )
    GROUP BY j.job_id, j.models, j.created_at
    ORDER BY j.created_at
    """
    
    rows = await conn.fetch(query)
    groq_rows = []
    for r in rows:
        models = r['models']
        has_gemini = any('gemini' in m for m in models)
        if not has_gemini:
            groq_rows.append(r)
            
    if not groq_rows:
        print('No Groq-only jobs found.')
        return
        
    min_start = min(r['job_created_at'] for r in groq_rows)
    max_end = max(r['completed_at'] for r in groq_rows)
    total_secs = (max_end - min_start).total_seconds()
    num_jobs = len(groq_rows)
    
    print('--- GROQ-ONLY TIMESTAMPS ---')
    for r in groq_rows:
        dur = (r['completed_at'] - r['job_created_at']).total_seconds()
        print(f"Job {str(r['job_id'])[:8]}: Start {r['job_created_at'].time()}, End {r['completed_at'].time()}, Duration {dur:.2f}s")
        
    print(f'\nTotal Jobs: {num_jobs}')
    print(f'Time Span (First Groq Dispatch -> Last Groq Success): {total_secs:.2f}s')
    if total_secs > 0:
        print(f'Throughput: {num_jobs / total_secs:.2f} jobs/sec')
        
    await conn.close()

asyncio.run(main())
