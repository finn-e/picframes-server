# ==========================================================================================
# DESCRIPTION: Celery task metrics: counts and durations per task name and outcome, the Redis
# queue length, and that nothing from task arguments (MAC addresses, entry ids) reaches a label.
# ==========================================================================================
from types import SimpleNamespace

from prometheus_client import CollectorRegistry, generate_latest

import celery_metrics as cm


def _task(name='tasks.dither_entry'):
    return SimpleNamespace(name=name)


def test_success_is_counted_with_a_duration():
    cm.on_prerun(task_id='t1', task=_task(), args=(7, 800, 480), kwargs={})
    cm.on_postrun(task_id='t1', task=_task(), args=(7, 800, 480), kwargs={}, state='SUCCESS')
    text = generate_latest().decode()
    assert 'picframes_tasks_total{state="SUCCESS",task="tasks.dither_entry"}' in text
    assert 'picframes_task_duration_seconds_bucket' in text


def test_failure_and_retry_are_counted_once_each():
    for state in ('RETRY', 'FAILURE'):
        cm.on_prerun(task_id='t2' + state, task=_task('tasks.build_device_zip'), args=(), kwargs={})
        cm.on_postrun(task_id='t2' + state, task=_task('tasks.build_device_zip'), args=(), kwargs={}, state=state)
    text = generate_latest().decode()
    assert 'picframes_tasks_total{state="RETRY",task="tasks.build_device_zip"} 1.0' in text
    assert 'picframes_tasks_total{state="FAILURE",task="tasks.build_device_zip"} 1.0' in text


def test_task_arguments_never_reach_labels():
    cm.on_prerun(task_id='t3', task=_task('tasks.build_device_zip'), args=('AA:BB:CC:DD:EE:FF',), kwargs={})
    cm.on_postrun(task_id='t3', task=_task('tasks.build_device_zip'), args=('AA:BB:CC:DD:EE:FF',), kwargs={}, state='SUCCESS')
    assert 'AA:BB' not in generate_latest().decode()


def test_queue_length_is_reported(monkeypatch):
    fake = SimpleNamespace(llen=lambda key: 5)
    monkeypatch.setattr(cm, '_redis', lambda: fake)
    registry = CollectorRegistry()
    registry.register(cm.QueueCollector())
    text = generate_latest(registry).decode()
    assert 'picframes_celery_queue_length 5.0' in text
    assert 'picframes_celery_redis_up 1.0' in text


def test_redis_down_is_reported_not_raised(monkeypatch):
    def boom(key):
        raise ConnectionError('refused')
    monkeypatch.setattr(cm, '_redis', lambda: SimpleNamespace(llen=boom))
    registry = CollectorRegistry()
    registry.register(cm.QueueCollector())
    text = generate_latest(registry).decode()
    assert 'picframes_celery_redis_up 0.0' in text
    assert 'picframes_celery_queue_length' not in text
