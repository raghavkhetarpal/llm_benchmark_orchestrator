"""
scheduler/heap_queue.py — HeapPriorityQueue: thread-safe min-heap priority queue.

Heap entries are (priority, timestamp_float, job_dict) tuples.
Lower priority number = higher urgency (min-heap gives correct ordering).
Timestamp as tiebreaker gives FIFO semantics for equal-priority jobs.

All heapq operations are wrapped in threading.Lock as required by the
architecture spec for thread-safe access from dispatcher + API threads.
"""

import heapq
import threading
import time
from typing import Any, Optional


class HeapPriorityQueue:
    """
    Thread-safe min-heap priority queue for benchmark jobs.

    Jobs are stored as (priority, timestamp_float, seq, job_dict) tuples.
    - priority: lower = higher urgency (min-heap natural ordering)
    - timestamp: FIFO tiebreaker for equal priorities
    - seq: monotonic counter to guarantee unique ordering and prevent
      dict comparison when priority + timestamp collide

    pop() blocks when the queue is empty using threading.Condition,
    waking up when a new item is pushed.
    """

    def __init__(self) -> None:
        self._heap: list[tuple[int, float, int, dict]] = []
        self._lock = threading.Lock()
        self._not_empty = threading.Condition(self._lock)
        self._seq = 0  # monotonic counter for unique tiebreaking

    def push(self, job: dict, priority: int) -> None:
        """
        Push a job onto the heap with the given priority.

        O(log n) insert. Lower priority number = extracted first.
        Timestamp + sequence counter tiebreaker ensures strict FIFO
        ordering for equal-priority jobs and prevents dict comparison.

        Args:
            job: Job dictionary (must contain at minimum 'job_id').
            priority: Integer priority (1 = highest urgency, 10 = lowest).
        """
        ts = time.time()
        with self._not_empty:
            seq = self._seq
            self._seq += 1
            heapq.heappush(self._heap, (priority, ts, seq, job))
            self._not_empty.notify()

    def pop(self, timeout: Optional[float] = None) -> dict:
        """
        Pop the highest-priority (lowest number) job from the heap.

        Blocks if the queue is empty until an item is pushed or timeout
        expires. If timeout is None, blocks indefinitely.

        O(log n) extract-min.

        Args:
            timeout: Maximum seconds to wait. None = wait forever.

        Returns:
            The job dict from the highest-priority entry.

        Raises:
            IndexError: If the queue is still empty after timeout.
        """
        with self._not_empty:
            while len(self._heap) == 0:
                signaled = self._not_empty.wait(timeout=timeout)
                if not signaled and len(self._heap) == 0:
                    raise IndexError("pop from an empty priority queue (timeout)")
            _priority, _ts, _seq, job = heapq.heappop(self._heap)
            return job

    def peek(self) -> Optional[dict]:
        """
        View the highest-priority job without removing it.

        O(1). Returns None if the queue is empty (non-blocking).
        """
        with self._lock:
            if len(self._heap) == 0:
                return None
            _priority, _ts, _seq, job = self._heap[0]
            return job

    def size(self) -> int:
        """Return the current number of jobs in the queue."""
        with self._lock:
            return len(self._heap)

    def priorities_snapshot(self) -> dict[int, int]:
        """
        Return a snapshot of job counts grouped by priority.

        Used by GET /metrics/queue → jobs_by_priority.
        """
        with self._lock:
            counts: dict[int, int] = {}
            for priority, _ts, _seq, _job in self._heap:
                counts[priority] = counts.get(priority, 0) + 1
            return counts
