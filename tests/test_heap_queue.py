"""
tests/test_heap_queue.py — Unit tests for HeapPriorityQueue.

T11: Push 100 jobs with random priorities 1–10, assert every pop()
returns non-decreasing priority.
"""

import random
import threading
import time
import uuid

import pytest

from scheduler.heap_queue import HeapPriorityQueue


class TestHeapPriorityQueue:
    """Tests for HeapPriorityQueue."""

    def test_pop_order_is_non_decreasing(self):
        """
        T11 core test: push 100 jobs with random priorities 1–10,
        verify that pop order is always non-decreasing.
        """
        q = HeapPriorityQueue()
        n = 100

        # Push 100 jobs with random priorities
        for i in range(n):
            priority = random.randint(1, 10)
            job = {"job_id": str(uuid.uuid4()), "index": i, "priority": priority}
            q.push(job, priority)

        assert q.size() == n

        # Pop all and verify non-decreasing priority order
        prev_priority = 0
        for i in range(n):
            job = q.pop(timeout=1.0)
            current_priority = job["priority"]
            assert current_priority >= prev_priority, (
                f"Pop #{i}: priority {current_priority} < previous {prev_priority} "
                f"— heap order violated"
            )
            prev_priority = current_priority

        assert q.size() == 0

    def test_fifo_within_same_priority(self):
        """Jobs with equal priority should pop in FIFO (insertion) order."""
        q = HeapPriorityQueue()

        for i in range(10):
            q.push({"job_id": f"job-{i}", "seq": i}, priority=5)
            time.sleep(0.001)  # Ensure distinct timestamps

        for i in range(10):
            job = q.pop(timeout=1.0)
            assert job["seq"] == i, (
                f"Expected seq={i} but got seq={job['seq']} — FIFO violated"
            )

    def test_push_pop_single(self):
        """Basic push/pop of a single item."""
        q = HeapPriorityQueue()
        job = {"job_id": "test-1"}
        q.push(job, priority=3)
        assert q.size() == 1
        result = q.pop(timeout=1.0)
        assert result["job_id"] == "test-1"
        assert q.size() == 0

    def test_peek_returns_min_without_removing(self):
        """peek() should return the min-priority job without removing it."""
        q = HeapPriorityQueue()
        q.push({"job_id": "low"}, priority=10)
        q.push({"job_id": "high"}, priority=1)

        peeked = q.peek()
        assert peeked["job_id"] == "high"
        assert q.size() == 2  # Not removed

    def test_peek_empty_returns_none(self):
        """peek() on an empty queue returns None."""
        q = HeapPriorityQueue()
        assert q.peek() is None

    def test_pop_empty_with_timeout_raises(self):
        """pop() on empty queue with timeout should raise IndexError."""
        q = HeapPriorityQueue()
        with pytest.raises(IndexError, match="empty"):
            q.pop(timeout=0.05)

    def test_pop_blocks_until_push(self):
        """pop() should block until another thread pushes an item."""
        q = HeapPriorityQueue()
        result = {}

        def pusher():
            time.sleep(0.1)
            q.push({"job_id": "delayed"}, priority=1)

        t = threading.Thread(target=pusher)
        t.start()

        # This should block until the pusher thread pushes
        job = q.pop(timeout=2.0)
        assert job["job_id"] == "delayed"
        t.join()

    def test_size(self):
        """size() reflects the current number of items."""
        q = HeapPriorityQueue()
        assert q.size() == 0
        q.push({"job_id": "1"}, 1)
        q.push({"job_id": "2"}, 2)
        assert q.size() == 2
        q.pop(timeout=1.0)
        assert q.size() == 1

    def test_priorities_snapshot(self):
        """priorities_snapshot() returns correct counts by priority."""
        q = HeapPriorityQueue()
        q.push({"job_id": "a"}, priority=1)
        q.push({"job_id": "b"}, priority=1)
        q.push({"job_id": "c"}, priority=5)
        q.push({"job_id": "d"}, priority=10)

        snapshot = q.priorities_snapshot()
        assert snapshot == {1: 2, 5: 1, 10: 1}

    def test_thread_safety(self):
        """
        Concurrent pushes and pops from multiple threads should not
        corrupt the heap.
        """
        q = HeapPriorityQueue()
        n_per_thread = 50
        n_threads = 4
        popped = []
        errors = []

        def pusher(thread_id):
            for i in range(n_per_thread):
                priority = random.randint(1, 10)
                q.push({"job_id": f"t{thread_id}-{i}", "priority": priority}, priority)

        def popper(count):
            for _ in range(count):
                try:
                    job = q.pop(timeout=5.0)
                    popped.append(job)
                except IndexError:
                    errors.append("timeout")

        # Push from multiple threads
        push_threads = [threading.Thread(target=pusher, args=(i,)) for i in range(n_threads)]
        for t in push_threads:
            t.start()
        for t in push_threads:
            t.join()

        total = n_per_thread * n_threads
        assert q.size() == total

        # Pop from multiple threads
        pop_threads = [
            threading.Thread(target=popper, args=(n_per_thread,))
            for _ in range(n_threads)
        ]
        for t in pop_threads:
            t.start()
        for t in pop_threads:
            t.join()

        assert len(errors) == 0
        assert len(popped) == total
        assert q.size() == 0
