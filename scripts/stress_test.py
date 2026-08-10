"""
scripts/stress_test.py

A simple load-testing utility to hammer the /benchmark API endpoint.
Submits a burst of jobs using the 'fake-model' to test dispatcher throughput,
queue depth limits, and connection stability without burning API credits.
"""

import asyncio
import time
import argparse
from typing import List, Tuple

import httpx


async def submit_job(client: httpx.AsyncClient, api_url: str, job_id: int) -> Tuple[int, int]:
    """
    Submit a single benchmark job and return (status_code, latency_ms).
    """
    import random
    model_choices = [
        ["llama-3.1-8b-instant"],
        ["llama-3.3-70b-versatile"],
        ["gemini-3.5-flash"],
        ["llama-3.1-8b-instant", "llama-3.3-70b-versatile"],
        ["llama-3.1-8b-instant", "gemini-3.5-flash", "llama-3.3-70b-versatile"]
    ]
    models = random.choice(model_choices)
    
    payload = {
        "prompt": f"Stress test prompt #{job_id}. What is the capital of France?",
        "models": models,
        "temperature": 0.5,
        "priority": 5
    }
    
    start_time = time.perf_counter()
    try:
        response = await client.post(
            f"{api_url}/benchmark/run",
            json=payload,
            timeout=10.0
        )
        status_code = response.status_code
    except httpx.RequestError:
        status_code = 0
        
    latency_ms = int((time.perf_counter() - start_time) * 1000)
    return status_code, latency_ms


async def worker(client: httpx.AsyncClient, api_url: str, requests_queue: asyncio.Queue, results: List[Tuple[int, int]]):
    """Worker task that consumes from the queue and submits jobs."""
    while True:
        try:
            job_id = requests_queue.get_nowait()
        except asyncio.QueueEmpty:
            break
            
        result = await submit_job(client, api_url, job_id)
        results.append(result)
        requests_queue.task_done()


async def run_stress_test(api_url: str, num_requests: int, concurrency: int):
    print(f"Starting stress test: {num_requests} requests with concurrency {concurrency} to {api_url}")
    
    requests_queue = asyncio.Queue()
    for i in range(num_requests):
        requests_queue.put_nowait(i)
        
    results: List[Tuple[int, int]] = []
    
    start_time = time.perf_counter()
    
    async with httpx.AsyncClient(limits=httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)) as client:
        tasks = []
        for _ in range(concurrency):
            task = asyncio.create_task(worker(client, api_url, requests_queue, results))
            tasks.append(task)
            
        await asyncio.gather(*tasks)
        
    total_time = time.perf_counter() - start_time
    
    # Calculate metrics
    successes = sum(1 for status, _ in results if status in (200, 202))
    failures = sum(1 for status, _ in results if status not in (200, 202))
    latencies = [lat for _, lat in results]
    
    avg_latency = sum(latencies) / len(latencies) if latencies else 0
    max_latency = max(latencies) if latencies else 0
    throughput = len(results) / total_time if total_time > 0 else 0
    
    print("\n--- Stress Test Results ---")
    print(f"Total Requests: {len(results)}")
    print(f"Successes:      {successes}")
    print(f"Failures:       {failures}")
    print(f"Time Elapsed:   {total_time:.2f}s")
    print(f"Throughput:     {throughput:.2f} req/s")
    print(f"Avg Latency:    {avg_latency:.2f}ms")
    print(f"Max Latency:    {max_latency}ms")

    if failures > 0:
        print("\nWARNING: There were failed requests! Check API logs for dropped connections or queue capacity issues.")
    else:
        print("\nSUCCESS: All requests accepted cleanly.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stress test the Benchmark API")
    parser.add_argument("--url", type=str, default="http://localhost:8000", help="API base URL")
    parser.add_argument("-n", "--requests", type=int, default=100, help="Total number of requests to send")
    parser.add_argument("-c", "--concurrency", type=int, default=20, help="Number of concurrent requests")
    
    args = parser.parse_args()
    
    asyncio.run(run_stress_test(args.url, args.requests, args.concurrency))
