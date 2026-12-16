"""
scheduler/worker_runner.py — Standalone distributed worker process entrypoint.

Connects to PostgreSQL + Redis, starts a Dispatcher consuming from Redis
Streams consumer groups, and handles SIGINT/SIGTERM for graceful shutdown.
"""

import asyncio
import signal

from dotenv import load_dotenv
import structlog

from db import postgres, redis_client
from evaluator.judge import LLMJudge
from evaluator.regression import RegressionDetector
from scheduler.dispatcher import Dispatcher
from scheduler.fair_queue import WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from workers.pool import pool_registry

load_dotenv()
logger = structlog.get_logger(__name__)


async def main() -> None:
    await postgres.create_pool()
    await postgres.run_migrations()
    await redis_client.get_client()

    heap_q = HeapPriorityQueue()
    fair_q = WeightedFairQueue(
        model_weights={m: p.utilization()["capacity"] for m, p in pool_registry.items()},
        default_tokens=2,
    )
    dispatcher = Dispatcher(
        heap_queue=heap_q,
        fair_queue=fair_q,
        judge=LLMJudge(),
        regression_detector=RegressionDetector(),
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await dispatcher.start()
    logger.info("standalone_worker_started")
    await stop_event.wait()

    logger.info("standalone_worker_stopping")
    await dispatcher.stop(timeout=15.0)
    await postgres.close_pool()
    await redis_client.close_client()


if __name__ == "__main__":
    asyncio.run(main())
