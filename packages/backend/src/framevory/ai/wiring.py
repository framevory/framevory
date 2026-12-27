from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.adapters import build_adapters
from framevory.ai.adapters.catalog import ModelCatalog
from framevory.ai.editor import InstanceAiEditor
from framevory.ai.gateway import AiGateway
from framevory.ai.http import ProviderClient
from framevory.ai.instance import InstanceAiLoader
from framevory.ai.limits import RedisRateLimiter
from framevory.ai.settings import AiSettingsService
from framevory.ai.usage import UsageLog
from framevory.audit.service import AuditLog
from framevory.common.crypto import SecretBox
from framevory.config.schema import AiConfig
from framevory.config.secrets import SecretResolver
from framevory.quotas.service import QuotaBudget, QuotaService


@dataclass(frozen=True)
class AiServices:
    """The AI settings, the gateway and the usage log of one process."""

    instance: InstanceAiLoader
    editor: InstanceAiEditor
    settings: AiSettingsService
    gateway: AiGateway
    usage: UsageLog


def build_ai_services(
    config: AiConfig,
    secrets: SecretResolver,
    box: SecretBox,
    session_factory: async_sessionmaker[AsyncSession],
    audit: AuditLog,
    redis: Redis,
    http: httpx.AsyncClient,
    quotas: QuotaService,
) -> AiServices:
    """Wire the gateway to the provider adapters, Redis limits and the usage table."""
    instance = InstanceAiLoader(config, secrets, box, session_factory)
    catalog = ModelCatalog(ProviderClient(http))
    settings = AiSettingsService(instance, catalog, box, session_factory, audit)
    usage = UsageLog(session_factory)
    budget = QuotaBudget(session_factory, quotas)
    gateway = AiGateway(
        settings, build_adapters(http), RedisRateLimiter(redis), usage, budget=budget
    )
    editor = InstanceAiEditor(instance, gateway, catalog, box, audit)
    return AiServices(instance, editor, settings, gateway, usage)
