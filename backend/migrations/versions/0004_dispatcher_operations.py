from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trips", sa.Column("booking_groups", JSONB(), nullable=False, server_default="[]"))
    op.add_column("trips", sa.Column("actual_departure_time", sa.DateTime(), nullable=True))
    op.add_column("trips", sa.Column("actual_arrival_time", sa.DateTime(), nullable=True))
    op.add_column("preorders", sa.Column("boarded_at", sa.DateTime(), nullable=True))
    op.add_column("preorders", sa.Column("no_show_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    for table, columns in (
        ("preorders", ("no_show_at", "boarded_at")),
        ("trips", ("actual_arrival_time", "actual_departure_time", "booking_groups")),
    ):
        for column in columns:
            op.drop_column(table, column)
