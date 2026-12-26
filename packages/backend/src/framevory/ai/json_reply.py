import json
import re

from pydantic import BaseModel

from framevory.ai.errors import AiProviderError

JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_json_reply[T: BaseModel](text: str, schema: type[T], subject: str) -> T:
    """Validate the JSON object of a model reply; a code fence or text around it is ignored."""
    found = JSON_OBJECT.search(text)
    try:
        return schema.model_validate(json.loads(found.group() if found else text))
    except ValueError as exc:
        raise AiProviderError(
            f"The {subject} does not match the expected JSON schema", code="ai_invalid_output"
        ) from exc
