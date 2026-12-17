import logging
from urllib.parse import parse_qsl

ACCESS_LOGGER = "uvicorn.access"
ACCESS_ARGS = 5


def redact_query(path: str) -> str:
    """Keep the parameter names of a query and drop their values."""
    base, separator, query = path.partition("?")
    if not separator:
        return path
    names = [name for name, _ in parse_qsl(query, keep_blank_values=True)]
    return f"{base}?{'&'.join(names)}"


class QueryRedactor(logging.Filter):
    """Remove query values from access log lines; they can hold OAuth codes or search text."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the path argument of a uvicorn access record."""
        args = record.args
        if isinstance(args, tuple) and len(args) == ACCESS_ARGS and isinstance(args[2], str):
            record.args = (*args[:2], redact_query(args[2]), *args[3:])
        return True


def install_query_redactor() -> None:
    """Add the redactor to the uvicorn access logger once."""
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(item, QueryRedactor) for item in logger.filters):
        logger.addFilter(QueryRedactor())
