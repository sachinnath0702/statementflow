
from alembic import op


revision = "0004_usage_unique"
down_revision = "0003_create_usage"
branch_labels = None
depends_on = None


def upgrade():

    op.create_unique_constraint(
        "uq_usage_user_month",
        "usage",
        ["user_id", "month"]
    )


def downgrade():

    op.drop_constraint(
        "uq_usage_user_month",
        "usage",
        type_="unique"
    )
  
