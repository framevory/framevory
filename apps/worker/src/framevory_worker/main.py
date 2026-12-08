from framevory.config.loader import config_path_from_env, load_config
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory_worker.celery_app import create_celery

app = create_celery(redis_url(load_config(config_path_from_env()).redis, SecretResolver()))
