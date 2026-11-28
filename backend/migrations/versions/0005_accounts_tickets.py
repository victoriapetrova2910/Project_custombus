from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("role", sa.String(20), nullable=False, server_default="passenger"))
    op.create_table("auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False))
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_table("auth_challenges",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("phone", sa.String(32), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_auth_challenges_phone", "auth_challenges", ["phone"])
    op.add_column("preorders", sa.Column("ticket_code", sa.String(64), nullable=True))
    op.create_index("ix_preorders_ticket_code", "preorders", ["ticket_code"], unique=True)
    op.add_column("preorders", sa.Column("cancellation_reason", sa.String(255), nullable=True))


def downgrade():
    op.drop_column("preorders", "cancellation_reason")
    op.drop_index("ix_preorders_ticket_code", table_name="preorders")
    op.drop_column("preorders", "ticket_code")
    op.drop_table("auth_challenges")
    op.drop_table("auth_sessions")
    op.drop_column("users", "role")
