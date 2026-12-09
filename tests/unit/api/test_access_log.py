import logging

from framevory_api.access_log import QueryRedactor, redact_query
from framevory_api.app import create_app


def test_query_values_are_dropped() -> None:
    """Parameter names stay and values go."""
    assert redact_query("/api/v1/x?code=abc&state=def&empty=") == "/api/v1/x?code&state&empty"
    assert redact_query("/api/v1/health") == "/api/v1/health"


def test_access_records_lose_oauth_codes() -> None:
    """A uvicorn access record keeps its shape without the code and state values."""
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.1:1", "GET", "/api/v1/connectors/oauth/callback?code=c1&state=s1", "1.1", 302),
        None,
    )
    assert QueryRedactor().filter(record)
    assert "c1" not in record.getMessage()
    assert "s1" not in record.getMessage()
    assert "/callback?code&state" in record.getMessage()


def test_the_application_installs_the_redactor_once() -> None:
    """Building the application twice adds one filter."""
    create_app()
    create_app()
    filters = logging.getLogger("uvicorn.access").filters
    assert sum(isinstance(item, QueryRedactor) for item in filters) == 1
