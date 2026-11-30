"""Track shared Cohere intent usage and recent request timestamps."""

from alembic import op

revision = "0005_cohere_usage_monthly"
down_revision = "0004_chat_turn_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE assistant.cohere_usage_monthly (
            month_start date PRIMARY KEY,
            calls_used integer NOT NULL DEFAULT 0,
            recent_calls timestamptz[] NOT NULL DEFAULT '{}'::timestamptz[],
            CONSTRAINT cohere_usage_monthly_calls_check
                CHECK (calls_used BETWEEN 0 AND 1000),
            CONSTRAINT cohere_usage_monthly_recent_calls_check
                CHECK (cardinality(recent_calls) <= 10)
        )
        """
    )
    op.execute(
        """
        INSERT INTO assistant.cohere_usage_monthly
            (month_start, calls_used, recent_calls)
        VALUES (
            date_trunc('month', CURRENT_DATE)::date,
            20,
            '{}'::timestamptz[]
        )
        ON CONFLICT (month_start) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE assistant.cohere_usage_monthly")
