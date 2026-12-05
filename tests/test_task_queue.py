import threading
import time

import pytest

from agent.task_queue import TaskPriority, TaskQueue, TaskStatus


class FakeExecutor:
    """Stands in for AgentExecutor so the queue can be tested without any AI calls."""

    def __init__(self, behaviour=None):
        self.behaviour = behaviour or (lambda goal, cancel_flag: f"done: {goal}")
        self.ran = []

    def execute(self, goal, speak=None, cancel_flag=None):
        self.ran.append(goal)
        return self.behaviour(goal, cancel_flag)


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def make_queue():
    queues = []

    def factory(executor=None, max_concurrent=1):
        queue = TaskQueue(max_concurrent=max_concurrent)
        queue._executor = executor or FakeExecutor()
        queues.append(queue)
        return queue

    yield factory
    for queue in queues:
        queue.stop()


def status_of(queue, task_id):
    return queue.get_status(task_id)["status"]


def test_submit_returns_id_and_task_starts_pending(make_queue):
    queue = make_queue()
    task_id = queue.submit("open notepad")
    assert len(task_id) == 8
    assert status_of(queue, task_id) == TaskStatus.PENDING.value
    assert queue.pending_count() == 1


def test_unknown_task_id(make_queue):
    queue = make_queue()
    assert queue.get_status("nope") is None
    assert queue.cancel("nope") is False


def test_task_runs_to_completion_and_stores_result(make_queue):
    queue = make_queue()
    queue.start()
    task_id = queue.submit("write report")
    assert wait_for(lambda: status_of(queue, task_id) == "completed")
    assert queue.get_status(task_id)["result"] == "done: write report"


def test_failed_task_records_the_error(make_queue):
    def boom(goal, cancel_flag):
        raise RuntimeError("model unavailable")

    queue = make_queue(FakeExecutor(boom))
    queue.start()
    task_id = queue.submit("anything")
    assert wait_for(lambda: status_of(queue, task_id) == "failed")
    assert "model unavailable" in queue.get_status(task_id)["error"]


def test_on_complete_receives_task_id_and_result(make_queue):
    received = []
    queue = make_queue()
    queue.start()
    task_id = queue.submit("sum", on_complete=lambda tid, result: received.append((tid, result)))
    assert wait_for(lambda: received)
    assert received == [(task_id, "done: sum")]


def test_failing_on_complete_callback_does_not_break_the_queue(make_queue):
    def bad_callback(task_id, result):
        raise ValueError("callback bug")

    queue = make_queue()
    queue.start()
    first = queue.submit("first", on_complete=bad_callback)
    second = queue.submit("second")
    assert wait_for(lambda: status_of(queue, second) == "completed")
    assert status_of(queue, first) == "completed"


def test_higher_priority_runs_first_when_waiting(make_queue):
    release = threading.Event()

    def behaviour(goal, cancel_flag):
        if goal == "blocker":
            release.wait(5)
        return goal

    executor = FakeExecutor(behaviour)
    queue = make_queue(executor)
    queue.start()

    blocker = queue.submit("blocker")
    assert wait_for(lambda: status_of(queue, blocker) == "running")

    queue.submit("low", priority=TaskPriority.LOW)
    queue.submit("normal", priority=TaskPriority.NORMAL)
    queue.submit("high", priority=TaskPriority.HIGH)
    release.set()

    assert wait_for(lambda: len(executor.ran) == 4 and queue.pending_count() == 0)
    assert wait_for(lambda: all(s["status"] == "completed" for s in queue.get_all_statuses()))
    assert executor.ran == ["blocker", "high", "normal", "low"]


def test_cancel_pending_task_prevents_it_from_running(make_queue):
    executor = FakeExecutor()
    queue = make_queue(executor)
    task_id = queue.submit("never runs")

    assert queue.cancel(task_id) is True
    assert status_of(queue, task_id) == "cancelled"
    assert queue.pending_count() == 0

    queue.start()
    time.sleep(0.2)
    assert executor.ran == []


def test_cancel_twice_returns_false_the_second_time(make_queue):
    queue = make_queue()
    task_id = queue.submit("x")
    assert queue.cancel(task_id) is True
    assert queue.cancel(task_id) is False


def test_cancel_running_task_sets_flag_and_skips_on_complete(make_queue):
    started = threading.Event()
    completed = []

    def behaviour(goal, cancel_flag):
        started.set()
        cancel_flag.wait(5)
        return "stopped"

    queue = make_queue(FakeExecutor(behaviour))
    queue.start()
    task_id = queue.submit("long job", on_complete=lambda tid, r: completed.append(tid))
    assert started.wait(5)

    assert queue.cancel(task_id) is True
    assert wait_for(lambda: queue._active_count == 0)
    assert status_of(queue, task_id) == "cancelled"
    assert completed == []


def test_completed_task_cannot_be_cancelled(make_queue):
    queue = make_queue()
    queue.start()
    task_id = queue.submit("quick")
    assert wait_for(lambda: status_of(queue, task_id) == "completed")
    assert queue.cancel(task_id) is False
    assert status_of(queue, task_id) == "completed"


def test_get_all_statuses_truncates_long_goals(make_queue):
    queue = make_queue()
    queue.submit("g" * 200)
    (entry,) = queue.get_all_statuses()
    assert len(entry["goal"]) == 50


def test_max_concurrent_limits_running_tasks(make_queue):
    release = threading.Event()
    running_now = []
    peak = []
    lock = threading.Lock()

    def behaviour(goal, cancel_flag):
        with lock:
            running_now.append(goal)
            peak.append(len(running_now))
        release.wait(5)
        with lock:
            running_now.remove(goal)
        return goal

    queue = make_queue(FakeExecutor(behaviour), max_concurrent=2)
    queue.start()
    ids = [queue.submit(f"job{i}") for i in range(4)]

    assert wait_for(lambda: len(running_now) == 2)
    time.sleep(0.2)
    assert len(running_now) == 2
    release.set()
    assert wait_for(lambda: all(status_of(queue, i) == "completed" for i in ids))
    assert max(peak) == 2
