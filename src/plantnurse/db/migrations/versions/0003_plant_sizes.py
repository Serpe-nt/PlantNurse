"""plants: pot_height_cm and plant_height_cm (domain.md section 7, owner decision 2026-12-12)

Revision ID: 0003_plant_sizes
Revises: 0002_schema
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_plant_sizes"
down_revision: str | None = "0002_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN: existing plants keep their rows and get NULL (unknown is an answer).
    op.add_column("plants", sa.Column("pot_height_cm", sa.Double(), nullable=True))
    op.add_column("plants", sa.Column("plant_height_cm", sa.Double(), nullable=True))


def downgrade() -> None:
    # Native DROP COLUMN, not batch mode: a batch rebuild would drop and recreate "plants" and, with
    # foreign keys on, cascade-delete every row that names a plant.
    op.drop_column("plants", "plant_height_cm")
    op.drop_column("plants", "pot_height_cm")
