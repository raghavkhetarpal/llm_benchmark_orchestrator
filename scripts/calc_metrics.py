import asyncio, asyncpg, os
from dotenv import load_dotenv

load_dotenv()
async def main():
    conn = await asyncpg.connect(os.environ['POSTGRES_DSN'])
    
    # Wait for completion
    while True:
        res = await conn.fetch('SELECT status, count(*) FROM jobs GROUP BY status')
        counts = {r['status']: r['count'] for r in res}
        print('Current:', counts)
        if counts.get('queued', 0) == 0 and counts.get('running', 0) == 0:
            break
        await asyncio.sleep(5)
        
    print('\n--- Final Numbers ---')
    # Throughput
    res = await conn.fetchrow('SELECT min(created_at) as start FROM jobs')
    res2 = await conn.fetchrow('SELECT max(created_at) as end FROM results')
    start_time = res['start']
    end_time = res2['end']
    total_seconds = (end_time - start_time).total_seconds()
    
    job_count = sum(counts.values())
    print(f'Total Jobs Enqueued: {job_count}')
    print(f'Time to process all (wall clock): {total_seconds:.2f}s')
    print(f'Actual System Throughput: {job_count / total_seconds:.2f} jobs/sec')
    
    # Latency by model
    res = await conn.fetch('SELECT model, latency_ms FROM results WHERE latency_ms IS NOT NULL')
    latencies = {}
    for r in res:
        model = r['model']
        if model not in latencies: latencies[model] = []
        latencies[model].append(r['latency_ms'])
        
    print('\nLatency by model:')
    for model, lats in latencies.items():
        lats.sort()
        p50 = lats[int(len(lats)*0.5)]
        p99 = lats[int(len(lats)*0.99)]
        print(f'{model:25s}: count={len(lats)}, p50={p50}ms, p99={p99}ms')
        
    # DLQ Rate
    error_count = counts.get('completed_with_errors', 0)
    dlq_rate = (error_count / job_count) * 100 if job_count else 0
    print(f'\nDLQ Rate: {dlq_rate:.2f}% ({error_count}/{job_count} jobs hit DLQ)')
    
    # Token usage
    res = await conn.fetch('SELECT model, sum(tokens_used) as total_tokens FROM results GROUP BY model')
    print('\nToken Usage:')
    for r in res:
        print(f'{r["model"]:25s}: {r["total_tokens"]}')
        
    await conn.close()

asyncio.run(main())
