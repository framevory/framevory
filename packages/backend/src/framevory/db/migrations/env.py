from alembic import context

from framevory.db.models import Base


def run_migrations() -> None:
    """Run migrations on the connection supplied by the caller."""
    connection = context.config.attributes["connection"]
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
