from decimal import Decimal

from framevory.system.metrics import format_samples


def test_samples_follow_the_prometheus_text_format() -> None:
    """Each metric has HELP and TYPE once; labels are escaped; integers have no decimals."""
    text = format_samples(
        [
            ("jobs", {"kind": "asset.index", "state": "pending"}, 3),
            ("jobs", {"kind": 'odd"kind\\x\n', "state": "failed"}, Decimal(2)),
            ("ai_cost_today", {"currency": "EUR"}, Decimal("1.2500")),
            ("unknown", {}, 1),
        ]
    )
    lines = text.splitlines()
    assert lines.count("# TYPE framevory_jobs gauge") == 1
    assert 'framevory_jobs{kind="asset.index",state="pending"} 3' in lines
    assert 'framevory_jobs{kind="odd\\"kind\\\\x\\n",state="failed"} 2' in lines
    assert 'framevory_ai_cost_today{currency="EUR"} 1.25' in lines
    assert "unknown" not in text
    assert text.endswith("\n")
