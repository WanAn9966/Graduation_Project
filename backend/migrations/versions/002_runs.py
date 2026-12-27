"""Create analysis runs and their per-answer marks."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "002"
down_revision = "001"


def upgrade():
    op.create_table(
        "analysis_run",
        sa.Column("run_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("work_id", sa.Text, nullable=False),
        sa.Column("snap_id", sa.BigInteger, nullable=False),
        sa.Column("actor_id", sa.Text, sa.ForeignKey("member.user_id"), nullable=False),
        sa.Column("request_id", sa.Text, nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("purpose", sa.Text, nullable=False),
        sa.Column("strategy", sa.Text, nullable=False),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("pair_id", sa.Text),
        sa.Column("reviewer_id", sa.Text, sa.ForeignKey("member.user_id")),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("step", sa.Text, nullable=False),
        sa.Column("done", sa.Integer, nullable=False),
        sa.Column("total", sa.Integer, nullable=False),
        sa.Column("progress_log", JSONB, nullable=False),
        sa.Column("plan", JSONB, nullable=False),
        sa.Column("versions", JSONB, nullable=False),
        sa.Column("error", JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.clock_timestamp()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["work_id", "snap_id"], ["snapshot.work_id", "snapshot.snap_id"]),
        sa.UniqueConstraint("work_id", "snap_id", "run_id"),
        sa.UniqueConstraint("run_id", "snap_id"),
        sa.UniqueConstraint("actor_id", "request_id"),
        sa.UniqueConstraint("snap_id", "pair_id", "strategy"),
        sa.CheckConstraint(r"""
            (purpose = 'official' AND pair_id IS NULL AND reviewer_id IS NULL)
            OR (purpose = 'experiment' AND pair_id IS NOT NULL AND pair_id ~ '\S'
                AND reviewer_id IS NOT NULL)
        """),
        sa.CheckConstraint("""
            (strategy = 'rule_only' AND mode = 'off')
            OR (strategy = 'assisted' AND mode IN ('replay', 'live'))
        """),
        sa.CheckConstraint(r"step ~ '\S' AND total > 0 AND done BETWEEN 0 AND total"),
        sa.CheckConstraint("""
            params <> 'null' AND progress_log <> 'null' AND plan <> 'null' AND versions <> 'null'
        """),
        sa.CheckConstraint("started_at >= created_at AND ended_at >= started_at"),
        sa.CheckConstraint("""
            (state = 'queued' AND started_at IS NULL AND ended_at IS NULL
                AND done = 0 AND error IS NULL)
            OR (state = 'running' AND started_at IS NOT NULL AND ended_at IS NULL
                AND error IS NULL)
            OR (state = 'succeeded' AND started_at IS NOT NULL AND ended_at IS NOT NULL
                AND done = total AND error IS NULL)
            OR (state = 'failed' AND started_at IS NOT NULL AND ended_at IS NOT NULL
                AND error IS NOT NULL AND jsonb_typeof(error) = 'object')
        """),
    )
    op.create_index("ix_analysis_run_queue", "analysis_run", ["created_at", "run_id"],
                    postgresql_where=sa.text("state = 'queued'"))
    op.create_index("ix_analysis_run_snap_created", "analysis_run", ["snap_id", "created_at"])
    op.create_table(
        "mark",
        sa.Column("run_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("snap_id", sa.BigInteger, nullable=False),
        sa.Column("score", sa.Numeric, nullable=False),
        sa.Column("basis", sa.Text, nullable=False),
        sa.Column("outcome", sa.Text, nullable=False),
        sa.Column("candidate", JSONB),
        sa.Column("trace", JSONB, nullable=False),
        sa.ForeignKeyConstraint(["run_id", "snap_id"], ["analysis_run.run_id", "analysis_run.snap_id"]),
        sa.ForeignKeyConstraint(["snap_id", "sub_id", "point_id"],
                                ["answer.snap_id", "answer.sub_id", "answer.point_id"]),
        sa.CheckConstraint("score >= 0 AND score < 'Infinity'"),
        sa.CheckConstraint(r"basis ~ '\S' AND trace <> 'null'"),
        sa.CheckConstraint("""
            (outcome IN ('skip', 'manual') AND candidate IS NULL)
            OR (outcome IN ('rule', 'model') AND candidate IS NOT NULL
                AND jsonb_typeof(candidate) = 'object')
        """),
    )


def downgrade():
    # Recreating the identity sequence can give an old run ID to an unrelated request.
    op.execute("""
        DELETE FROM command_receipt AS c USING analysis_run AS r
        WHERE c.action = 'start' AND c.actor_id = r.actor_id AND c.request_id = r.request_id
          AND c.result->>'run_id' = r.run_id::text
    """)
    op.drop_table("mark")
    op.drop_table("analysis_run")
