# gunicorn runs 2 workers, so metrics are collected per worker and merged by prometheus_client's
# multiprocess mode (PROMETHEUS_MULTIPROC_DIR, set in the Dockerfile). The listener lives in the master.
import os
import shutil

_DIR = os.environ.get('PROMETHEUS_MULTIPROC_DIR')
if _DIR:
    # Must exist before metrics.py is imported (it creates its files there), and must start empty:
    # leftovers from a previous run would be counted again.
    shutil.rmtree(_DIR, ignore_errors=True)
    os.makedirs(_DIR, exist_ok=True)

from prometheus_client import CollectorRegistry, multiprocess  # noqa: E402

from metrics import start_metrics_server  # noqa: E402


def when_ready(server):
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
    start_metrics_server(registry=registry)


def child_exit(server, worker):
    multiprocess.mark_process_dead(worker.pid)
