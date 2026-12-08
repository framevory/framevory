from framevory_worker.celery_app import QUEUES, create_celery


def test_ping_task_runs_eagerly() -> None:
    """The registered ping task returns pong."""
    app = create_celery("memory://")
    app.conf.task_always_eager = True
    assert app.tasks["framevory.ping"].delay().get() == "pong"


def test_reliability_defaults() -> None:
    """Tasks are acknowledged late and prefetch one message at a time."""
    app = create_celery("memory://")
    assert app.conf.task_acks_late is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.task_default_queue in QUEUES
