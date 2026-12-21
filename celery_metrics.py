# ==========================================================================================
# DESCRIPTION: Prometheus metrics for the Celery worker: task counts and durations by task NAME and
# outcome, plus the Redis queue length. Task arguments (MAC addresses, entry ids) are never used as
# labels. The listener runs in the worker's main process on METRICS_PORT (no Service or Ingress
# exposes it); the task signals fire in the pool's child process, so values are merged through
# prometheus_client's multiprocess mode (PROMETHEUS_MULTIPROC_DIR, set in the Dockerfile).
# DEPENDENCIES: prometheus_client, celery, redis
# ==========================================================================================
import os
import time

_DIR = os.environ.get('PROMETHEUS_MULTIPROC_DIR')
if _DIR:
    os.makedirs(_DIR, exist_ok=True)  # must exist before the first metric below creates its file

from prometheus_client import CollectorRegistry, Counter, Histogram, multiprocess, start_http_server  # noqa: E402
from prometheus_client.core import GaugeMetricFamily  # noqa: E402

REDIS_URL = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
QUEUE = 'celery'  # Celery's default queue name; this app does not define others

TASKS = Counter('picframes_tasks_total', 'Celery task outcomes', ['task', 'state'])
DURATION = Histogram('picframes_task_duration_seconds', 'Celery task run time in seconds', ['task'],
                     buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600))
_started = {}


def on_prerun(task_id=None, task=None, **_):
    _started[task_id] = time.perf_counter()


# task_postrun fires once per run with the final state (SUCCESS, FAILURE, RETRY), so it is the only counter.
def on_postrun(task_id=None, task=None, state=None, **_):
    started = _started.pop(task_id, None)
    TASKS.labels(task.name, str(state)).inc()
    if started is not None:
        DURATION.labels(task.name).observe(time.perf_counter() - started)


def _redis():
    import redis
    return redis.Redis.from_url(REDIS_URL, socket_timeout=2)


class QueueCollector:
    """Read at scrape time, so it is always current. Redis being down is a reading (up=0), not an error."""

    def collect(self):
        up = GaugeMetricFamily('picframes_celery_redis_up', '1 if the broker answered')
        try:
            length = _redis().llen(QUEUE)
        except Exception:  # noqa: BLE001  (any failure means "not reachable")
            up.add_metric([], 0)
            yield up
            return
        up.add_metric([], 1)
        yield up
        queue = GaugeMetricFamily('picframes_celery_queue_length', 'Tasks waiting in the broker queue')
        queue.add_metric([], length)
        yield queue


def connect(signals):
    """Hook everything up. Called from tasks.py once Celery is known to be importable."""
    signals.task_prerun.connect(on_prerun, weak=False)
    signals.task_postrun.connect(on_postrun, weak=False)

    @signals.celeryd_after_setup.connect(weak=False)
    def _start_listener(sender=None, instance=None, conf=None, **_):
        port = os.environ.get('METRICS_PORT')
        if not port:
            return
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        registry.register(QueueCollector())
        start_http_server(int(port), addr='0.0.0.0', registry=registry)  # in-cluster only

    @signals.worker_process_shutdown.connect(weak=False)
    def _child_gone(pid=None, **_):
        if _DIR:
            multiprocess.mark_process_dead(pid)
