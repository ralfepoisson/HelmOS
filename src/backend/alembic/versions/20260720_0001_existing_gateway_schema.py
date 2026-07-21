"""Baseline the restored gateway schema without recreating existing tables.

This revision is intentionally metadata-only. The restored production database
predates Alembic, so operators must validate the table inventory before running
``alembic stamp 20260720_0001``. Future revisions own all gateway DDL.
"""

from typing import Sequence, Union


revision: str = "20260720_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Record the already-restored schema baseline without issuing DDL."""


def downgrade() -> None:
    """A metadata baseline has no application-schema downgrade."""
