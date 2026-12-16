"""users.language and translations (i18n.md, owner decision 2026-12-16)

Revision ID: 0004_languages
Revises: 0003_plant_sizes
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_languages"
down_revision: str | None = "0003_plant_sizes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN with a default: every existing member reads English, as before.
    op.add_column(
        "users", sa.Column("language", sa.Text(), server_default=sa.text("'en'"), nullable=False)
    )
    op.create_table(
        "translations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.Text(), nullable=False),
        sa.Column("glossary_version", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("translated_at", sa.String(length=27), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_translations")),
        sa.UniqueConstraint(
            "language",
            "source_hash",
            "glossary_version",
            name=op.f("uq_translations_language_source_hash_glossary_version"),
        ),
    )


def downgrade() -> None:
    op.drop_table("translations")
    # Native DROP COLUMN, not batch mode: a batch rebuild of "users" would cascade through its
    # foreign keys.
    op.drop_column("users", "language")
