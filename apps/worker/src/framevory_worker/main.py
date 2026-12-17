from celery.signals import worker_init

from framevory.config.loader import config_path_from_env, load_config
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.media.scratch import remove_stale_work
from framevory_worker.celery_app import create_celery

config = load_config(config_path_from_env())
app = create_celery(redis_url(config.redis, SecretResolver()))


def remove_old_work(**_: object) -> None:
    """Delete media work folders that a stopped worker left behind."""
    remove_stale_work(config.media.temp_dir)


worker_init.connect(remove_old_work, weak=False)
