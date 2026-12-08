import os

from celery import Celery

QUEUES = ("sync", "media_cpu", "inference", "embeddings", "maintenance")


def create_celery(broker_url: str) -> Celery:
    """Build the Celery application with durable, fair defaults."""
    app = Celery("framevory", broker=broker_url)
    app.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_default_queue="maintenance",
        broker_connection_retry_on_startup=True,
        result_backend=None,
    )
    return app


app = create_celery(os.environ.get("FRAMEVORY_BROKER_URL", "redis://redis:6379/0"))


@app.task(name="framevory.ping")
def ping() -> str:
    """Return a constant to prove the worker consumes tasks."""
    return "pong"
