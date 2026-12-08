import subprocess
import sys

CHECK = """
import framevory.db.engine
from framevory.db.base import Base
assert {"organizations", "audit_events", "users"} <= set(Base.metadata.tables)
"""


def test_engine_module_registers_every_model() -> None:
    """A process that only imports the engine module knows every table."""
    subprocess.run([sys.executable, "-c", CHECK], check=True)
