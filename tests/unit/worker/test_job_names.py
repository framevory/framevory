import json
from pathlib import Path
from unittest.mock import MagicMock

from framevory.config.loader import load_config
from framevory.jobs.handlers import HandlerContext, build_handlers


def test_each_job_kind_has_a_name_on_the_pages(repo_root: Path) -> None:
    """The Activity pages name each job kind that the worker runs, and no other."""
    context = HandlerContext(
        session_factory=MagicMock(),
        config=load_config(repo_root / "deploy/config/framevory.example.yaml"),
        managed=MagicMock(),
        stores=MagicMock(),
        sources=MagicMock(),
        jobs=MagicMock(),
        audit=MagicMock(),
        ai=MagicMock(),
        connectors=MagicMock(),
        quotas=MagicMock(),
        http=MagicMock(),
    )
    texts = json.loads((repo_root / "apps/web/src/i18n/locales/en.json").read_text("utf-8"))
    assert set(texts["jobs"]["kinds"]) == set(build_handlers(context))
