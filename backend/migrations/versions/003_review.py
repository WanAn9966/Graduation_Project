"""Create revisioned drafts, teacher review history and personal reports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table(
        "draft",
        sa.Column("draft_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("work_id", sa.Text, nullable=False),
        sa.Column("snap_id", sa.BigInteger, nullable=False),
        sa.Column("run_id", sa.BigInteger, nullable=False),
        sa.Column("base_draft_id", sa.BigInteger),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
        sa.Column("confirmed_rev", sa.Integer),
        sa.Column("release_no", sa.Integer),
        sa.Column("class_report", JSONB),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["work_id", "snap_id", "run_id"],
                                ["analysis_run.work_id", "analysis_run.snap_id", "analysis_run.run_id"]),
        sa.ForeignKeyConstraint(["base_draft_id", "run_id"], ["draft.draft_id", "draft.run_id"]),
        sa.UniqueConstraint("work_id", "draft_id"),
        sa.UniqueConstraint("draft_id", "run_id"),
        sa.UniqueConstraint("draft_id", "snap_id"),
        sa.UniqueConstraint("work_id", "release_no"),
        sa.CheckConstraint("rev > 0 AND base_draft_id IS DISTINCT FROM draft_id"),
        sa.CheckConstraint("""
            (state IN ('reviewing', 'archived') AND confirmed_rev IS NULL)
            OR (state IN ('confirmed', 'published') AND confirmed_rev IS NOT NULL AND confirmed_rev = rev)
        """),
        sa.CheckConstraint("""
            (state = 'published' AND release_no IS NOT NULL AND release_no > 0
                AND class_report IS NOT NULL AND class_report <> 'null' AND published_at IS NOT NULL)
            OR (state <> 'published' AND release_no IS NULL AND class_report IS NULL AND published_at IS NULL)
        """),
    )
    for pointer in ("active_draft_id", "current_release_id"):
        op.create_foreign_key(f"fk_assignment_{pointer}", "assignment", "draft",
                              ["work_id", pointer], ["work_id", "draft_id"])
    op.create_table(
        "draft_item",
        sa.Column("draft_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("run_id", sa.BigInteger, nullable=False),
        sa.Column("score", sa.Numeric, nullable=False),
        sa.Column("public_basis", sa.Text, nullable=False),
        sa.Column("diagnosis", JSONB),
        sa.Column("advice", sa.Text),
        sa.Column("ever_adjusted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("item_rev", sa.Integer, nullable=False, server_default="1"),
        sa.Column("ok_rev", sa.Integer),
        sa.ForeignKeyConstraint(["draft_id", "run_id"], ["draft.draft_id", "draft.run_id"]),
        sa.ForeignKeyConstraint(["run_id", "sub_id", "point_id"],
                                ["mark.run_id", "mark.sub_id", "mark.point_id"]),
        sa.CheckConstraint("score >= 0 AND score < 'Infinity'"),
        sa.CheckConstraint(r"public_basis ~ '\S' AND (advice IS NULL OR advice ~ '\S')"),
        sa.CheckConstraint("diagnosis <> 'null'"),
        sa.CheckConstraint("item_rev > 0 AND (ok_rev IS NULL OR ok_rev = item_rev)"),
    )
    op.create_table(
        "review_event",
        sa.Column("event_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("draft_id", sa.BigInteger, sa.ForeignKey("draft.draft_id"), nullable=False),
        sa.Column("actor_id", sa.Text, sa.ForeignKey("member.user_id"), nullable=False),
        sa.Column("request_id", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("before_data", JSONB),
        sa.Column("after_data", JSONB),
        sa.Column("reason", sa.Text),
        sa.Column("rev", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.clock_timestamp()),
        sa.Column("related_draft_id", sa.BigInteger, sa.ForeignKey("draft.draft_id")),
        sa.UniqueConstraint("actor_id", "request_id"),
        sa.CheckConstraint(r"rev > 0 AND request_id ~ '\S' AND action ~ '\S' AND params <> 'null'"),
        sa.CheckConstraint(r"action <> 'edit' OR (reason IS NOT NULL AND reason ~ '\S')"),
        sa.CheckConstraint("""
            (action = 'replace' AND related_draft_id IS NOT NULL AND related_draft_id <> draft_id)
            OR (action <> 'replace' AND related_draft_id IS NULL)
        """),
    )
    op.create_index("ix_review_event_draft_event", "review_event", ["draft_id", "event_id"])
    op.create_table(
        "personal_report",
        sa.Column("draft_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("snap_id", sa.BigInteger, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.ForeignKeyConstraint(["draft_id", "snap_id"], ["draft.draft_id", "draft.snap_id"]),
        sa.ForeignKeyConstraint(["snap_id", "sub_id"], ["submission.snap_id", "submission.sub_id"]),
        sa.CheckConstraint("payload <> 'null'"),
    )


def downgrade():
    for pointer in ("active_draft_id", "current_release_id"):
        op.drop_constraint(f"fk_assignment_{pointer}", "assignment", type_="foreignkey")
    op.execute("""
        UPDATE assignment SET active_draft_id = NULL, current_release_id = NULL
        WHERE active_draft_id IS NOT NULL OR current_release_id IS NOT NULL
    """)
    op.execute("""
        DELETE FROM command_receipt AS c USING review_event AS e
        WHERE c.actor_id = e.actor_id AND c.request_id = e.request_id AND c.action = e.action
          AND c.result->>'draft_id' = e.draft_id::text
    """)
    # Unchanged edits and repeat publications have receipts without another event.
    op.execute("""
        DELETE FROM command_receipt AS c USING draft AS d
        WHERE c.action IN ('edit', 'publish') AND c.params_digest LIKE 'review-v1:%'
          AND c.result->>'draft_id'=d.draft_id::text
    """)
    op.drop_table("personal_report")
    op.drop_table("review_event")
    op.drop_table("draft_item")
    op.drop_table("draft")
