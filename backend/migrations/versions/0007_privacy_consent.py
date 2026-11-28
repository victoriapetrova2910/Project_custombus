from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("consent_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("consent_version", sa.String(32), nullable=True))


def downgrade():
    op.drop_column("users", "consent_version")
    op.drop_column("users", "consent_at")
