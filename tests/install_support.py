from dataclasses import dataclass, field
from typing import Any

from framevory.install.answers import InstallAnswers
from framevory.install.files import InstallDir
from framevory.install.render import Rendered, apply, render

BASE: dict[str, Any] = {"instance_name": "Studio", "public_url": "https://photos.example.com"}
OPENAI_AI: dict[str, Any] = {
    "provider": "openai",
    "api_key": "sk-test-key",
    "models": {"vision": "vision-model", "embedding": "embed-model", "embedding_dimensions": 8},
}
TWO_PROVIDERS: dict[str, Any] = {
    "provider": "anthropic",
    "api_key": "sk-main-key",
    "models": {"vision": "chat-model", "assistant": "chat-model"},
    "search": {
        "provider": "openai",
        "api_key": "sk-search-key",
        "model": "embed-model",
        "dimensions": 8,
    },
}


def answers(**changes: Any) -> InstallAnswers:
    """Return valid answers with some values changed."""
    return InstallAnswers.model_validate({**BASE, **changes})


def install(folder: InstallDir, **changes: Any) -> tuple[Rendered, list[str]]:
    """Render and write one installation."""
    rendered = render(answers(**changes), folder)
    return rendered, apply(rendered, folder)


@dataclass
class ScriptedConsole:
    """Answer prompts from a list and keep everything shown."""

    replies: list[str]
    prompts: list[str] = field(default_factory=list)
    output: list[str] = field(default_factory=list)

    def ask(self, prompt: str) -> str:
        """Return the next reply."""
        self.prompts.append(prompt)
        return self.replies.pop(0)

    def secret(self, prompt: str) -> str:
        """Return the next reply."""
        return self.ask(prompt)

    def say(self, text: str = "") -> None:
        """Keep a message."""
        self.output.append(text)
