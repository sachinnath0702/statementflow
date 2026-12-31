from alembic import op


revision = "0006_usage_user_fk"
down_revision = "0005_revoked_tokens"
branch_labels = None
depends_on = None


def upgrade():

    op.create_foreign_key(
        "fk_usage_user_id_users",
        "usage",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE"
    )


def downgrade():

    op.drop_constraint(
        "fk_usage_user_id_users",
        "usage",
        type_="foreignkey"
    )
