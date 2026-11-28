from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("trips", sa.Column("generated_from_requests", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("preorders", sa.Column("arrival_time", sa.DateTime(), nullable=True))
    op.add_column("preorders", sa.Column("booking_key", sa.String(36), nullable=True))
    op.create_unique_constraint("uq_preorders_booking_key", "preorders", ["booking_key"])


def downgrade():
    op.drop_column("trips", "generated_from_requests")
    op.drop_constraint("uq_preorders_booking_key", "preorders", type_="unique")
    op.drop_column("preorders", "booking_key")
    op.drop_column("preorders", "arrival_time")
