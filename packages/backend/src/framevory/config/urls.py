from urllib.parse import quote

from framevory.config.schema import RedisConfig
from framevory.config.secrets import SecretResolver


def redis_url(config: RedisConfig, secrets: SecretResolver) -> str:
    """Build the Redis connection URL with the resolved password."""
    auth = ""
    if config.password_ref is not None:
        password = secrets.resolve(config.password_ref).get_secret_value()
        auth = f":{quote(password, safe='')}@"
    return f"redis://{auth}{config.host}:{config.port}/{config.db}"
