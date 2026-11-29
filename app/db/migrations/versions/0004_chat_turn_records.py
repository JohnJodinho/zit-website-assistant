"""Persist request categories and complete chat turn records."""

from alembic import op

revision = "0004_chat_turn_records"
down_revision = "0003_llm_output_finish_reason"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE assistant.turn_records (
            trace_id uuid PRIMARY KEY,
            session_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            raw_message text,
            rewritten_message text,
            answer_text text,
            completion_status text NOT NULL DEFAULT 'interrupted',
            path text,
            detected_intents jsonb NOT NULL DEFAULT '[]'::jsonb,
            intent_scores jsonb,
            search_degraded boolean,
            gate_scores jsonb,
            retrieved jsonb NOT NULL DEFAULT '[]'::jsonb,
            approved_links jsonb NOT NULL DEFAULT '[]'::jsonb,
            provider text,
            model text,
            tokens_in integer,
            tokens_out integer,
            latency_ms integer,
            feedback_rating integer,
            feedback_comment text,
            stages jsonb NOT NULL DEFAULT '{}'::jsonb,
            CONSTRAINT turn_records_completion_status_check
                CHECK (completion_status IN ('complete', 'truncated', 'degraded', 'interrupted')),
            CONSTRAINT turn_records_feedback_rating_check
                CHECK (feedback_rating IS NULL OR feedback_rating IN (-1, 0, 1))
        )
        """
    )
    op.execute(
        "CREATE INDEX turn_records_session_created_idx "
        "ON assistant.turn_records (session_id, created_at)"
    )
    op.execute("CREATE INDEX turn_records_created_at_idx ON assistant.turn_records (created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX assistant.turn_records_created_at_idx")
    op.execute("DROP INDEX assistant.turn_records_session_created_idx")
    op.execute("DROP TABLE assistant.turn_records")
