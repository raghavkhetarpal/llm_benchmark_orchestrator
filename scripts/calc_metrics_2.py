import asyncio, asyncpg, os
from dotenv import load_dotenv

load_dotenv()
async def main():
    conn = await asyncpg.connect(os.environ['POSTGRES_DSN'])
    
    # DLQ Messages
    dlq_res = await conn.fetch("SELECT model, response FROM results WHERE left(response, 15) = '[Worker Failed]'")
    print('--- DLQ Error Messages ---')
    for r in dlq_res:
        print(f"Model: {r['model']}")
        print(f"Error: {r['response']}\n")
        
    # Throughput (successful only)
    # Get all successful results
    succ_res = await conn.fetch("SELECT min(created_at) as start_time, max(created_at) as end_time, count(distinct job_id) as num_jobs FROM results WHERE left(response, 15) != '[Worker Failed]'")
    print('--- Throughput (Successful Results) ---')
    if succ_res and succ_res[0]['start_time']:
        start = succ_res[0]['start_time']
        end = succ_res[0]['end_time']
        num_jobs = succ_res[0]['num_jobs']
        total_secs = (end - start).total_seconds()
        print(f'Total Successful Jobs: {num_jobs}')
        print(f'Time range (first result to last result): {total_secs:.2f}s')
        if total_secs > 0:
            print(f'Steady-state result throughput: {num_jobs / total_secs:.2f} jobs/sec')
            
    # Also get time from first job enqueued to last successful result
    succ_jobs = await conn.fetch("SELECT min(jobs.created_at) as first_dispatch, max(results.created_at) as last_success FROM jobs JOIN results ON jobs.job_id = results.job_id WHERE left(results.response, 15) != '[Worker Failed]' AND jobs.status = 'done'")
    if succ_jobs and succ_jobs[0]['first_dispatch']:
        start = succ_jobs[0]['first_dispatch']
        end = succ_jobs[0]['last_success']
        total_secs = (end - start).total_seconds()
        print(f'Time range (first dispatch to last success for done jobs): {total_secs:.2f}s')
        if total_secs > 0:
            print(f'Throughput (excluding DLQ delay): {succ_res[0]["num_jobs"]} / {total_secs:.2f} = {succ_res[0]["num_jobs"] / total_secs:.2f} jobs/sec')
            
    await conn.close()

asyncio.run(main())
