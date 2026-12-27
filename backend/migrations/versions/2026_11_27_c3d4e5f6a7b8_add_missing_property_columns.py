"""add missing property and image columns

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-27 21:40:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_context().as_sql:
        # Offline SQL compilation mode (--sql / verify_pg_compatibility): MockConnection has no Inspector.
        op.execute("ALTER TABLE properties ADD COLUMN IF NOT EXISTS bedrooms INTEGER;")
        op.execute("ALTER TABLE properties ADD COLUMN IF NOT EXISTS bathrooms INTEGER;")
        op.execute(
            "ALTER TABLE property_images ADD COLUMN IF NOT EXISTS media_type VARCHAR(20) NOT NULL DEFAULT 'photo';"
        )
        op.execute("ALTER TABLE property_images ADD COLUMN IF NOT EXISTS mime_type VARCHAR(100);")
        return

    conn = op.get_bind()
    inspector = sa.inspect(conn)

    prop_cols = {c["name"] for c in inspector.get_columns("properties")}
    with op.batch_alter_table("properties") as batch_op:
        if "bedrooms" not in prop_cols:
            batch_op.add_column(sa.Column("bedrooms", sa.Integer(), nullable=True))
        if "bathrooms" not in prop_cols:
            batch_op.add_column(sa.Column("bathrooms", sa.Integer(), nullable=True))

    img_cols = {c["name"] for c in inspector.get_columns("property_images")}
    with op.batch_alter_table("property_images") as batch_op:
        if "media_type" not in img_cols:
            batch_op.add_column(sa.Column("media_type", sa.String(length=20), nullable=False, server_default="photo"))
        if "mime_type" not in img_cols:
            batch_op.add_column(sa.Column("mime_type", sa.String(length=100), nullable=True))


def downgrade() -> None:
    # Forward-only schema repair migration:
    # Dropping bedrooms, bathrooms, media_type, or mime_type on downgrade would cause irreversible
    # data loss for any properties and media created or updated while this migration is active,
    # or for columns that may have pre-existed in the target database.
    # Therefore, no destructive column drops are performed on downgrade.
    pass
