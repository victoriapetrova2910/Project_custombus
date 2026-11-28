from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in ("from_stop_id", "to_stop_id"):
        op.add_column("preorders", sa.Column(column, sa.BigInteger(), nullable=True))
        op.create_foreign_key(f"fk_preorders_{column}", "preorders", "stops", [column], ["id"])
    op.add_column("preorders", sa.Column("price_per_seat", sa.Numeric(10, 2), server_default="83", nullable=False))
    op.add_column("preorders", sa.Column("paid_at", sa.DateTime(), nullable=True))
    op.add_column("preorders", sa.Column("cancelled_at", sa.DateTime(), nullable=True))
    op.add_column("preorders", sa.Column("refund_amount", sa.Numeric(10, 2), nullable=True))
    op.execute("""
        UPDATE preorders AS o
        SET price_per_seat = round(p.amount / o.seats_count, 2)
        FROM (
            SELECT DISTINCT ON (preorder_id) preorder_id, amount
            FROM payments WHERE status = 'paid' ORDER BY preorder_id, id DESC
        ) AS p
        WHERE p.preorder_id = o.id AND o.seats_count > 0
    """)


def downgrade() -> None:
    for column in ("refund_amount", "cancelled_at", "paid_at", "price_per_seat"):
        op.drop_column("preorders", column)
    for column in ("to_stop_id", "from_stop_id"):
        op.drop_constraint(f"fk_preorders_{column}", "preorders", type_="foreignkey")
        op.drop_column("preorders", column)
