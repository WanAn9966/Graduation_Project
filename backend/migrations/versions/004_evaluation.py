"""Create independent reference labels, blind ratings and batch state."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "004"
down_revision = "003"


def upgrade():
    op.create_table(
        "teacher_ref",
        sa.Column("snap_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("reviewer_id", sa.Text, sa.ForeignKey("member.user_id"), primary_key=True),
        sa.Column("reference_score", sa.Numeric, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["snap_id", "sub_id", "point_id"],
                                ["answer.snap_id", "answer.sub_id", "answer.point_id"]),
        sa.CheckConstraint("reference_score >= 0 AND reference_score < 'Infinity'"),
        sa.CheckConstraint(r"""
            (evidence = '{"status":"undetermined"}'
             OR (evidence->>'status' = 'supported' AND jsonb_typeof(evidence->'basis') = 'string'
                 AND evidence->>'basis' ~ '\S' AND evidence - 'status' - 'basis' = '{}')) IS TRUE
        """),
    )
    op.create_table(
        "candidate_review",
        sa.Column("run_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("reviewer_id", sa.Text, sa.ForeignKey("member.user_id"), primary_key=True),
        sa.Column("evidence_ok", sa.Boolean, nullable=False),
        sa.Column("cause_ok", sa.Boolean, nullable=False),
        sa.Column("advice_ok", sa.Boolean, nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["run_id", "sub_id", "point_id"],
                                ["mark.run_id", "mark.sub_id", "mark.point_id"]),
    )
    op.create_table(
        "blind_batch",
        sa.Column("batch_id", sa.Text, primary_key=True),
        sa.Column("snap_id", sa.BigInteger, sa.ForeignKey("snapshot.snap_id"), nullable=False),
        sa.Column("reviewer_id", sa.Text, sa.ForeignKey("member.user_id"), nullable=False),
        sa.Column("pair_ids", JSONB, nullable=False),
        sa.Column("mapping", JSONB, nullable=False),
        sa.Column("phase", sa.Text, nullable=False, server_default="rating"),
        sa.Column("sealed_at", sa.DateTime(timezone=True)),
        sa.Column("edit_version", sa.Integer, nullable=False, server_default="1"),
        sa.CheckConstraint("jsonb_typeof(pair_ids) = 'array' AND jsonb_typeof(mapping) = 'array'"),
        sa.CheckConstraint("phase IN ('rating', 'editing', 'sealed')"),
        sa.CheckConstraint("(sealed_at IS NOT NULL) = (phase = 'sealed') AND edit_version > 0"),
    )
    op.create_index("ix_blind_batch_snap", "blind_batch", ["snap_id"])
    op.execute("""
        CREATE FUNCTION deny_evaluation_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Frozen evaluation rows cannot be updated' USING ERRCODE = '23514';
        END;
        $$
    """)
    for table in ("teacher_ref", "candidate_review"):
        op.execute(f"""
            CREATE TRIGGER frozen_evaluation_row BEFORE UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION deny_evaluation_update()
        """)
    op.execute("""
        CREATE FUNCTION protect_blind_batch() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (OLD.batch_id, OLD.snap_id, OLD.reviewer_id, OLD.pair_ids, OLD.mapping)
                IS DISTINCT FROM
               (NEW.batch_id, NEW.snap_id, NEW.reviewer_id, NEW.pair_ids, NEW.mapping)
               OR OLD.phase = 'sealed'
               OR (OLD.phase = 'editing' AND NEW.phase = 'rating')
               OR (OLD.phase = 'rating' AND NEW.phase = 'sealed')
               OR NEW.edit_version < OLD.edit_version THEN
                RAISE EXCEPTION 'Invalid change to a blind batch' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER protect_blind_batch_change BEFORE UPDATE ON blind_batch
        FOR EACH ROW EXECUTE FUNCTION protect_blind_batch()
    """)


def downgrade():
    # Keep consumed edit request IDs with their 003 audit events. Their old batches no longer exist.
    op.execute("""
        UPDATE command_receipt AS c
        SET action='edit', result=jsonb_build_object('draft_id', e.draft_id::text)
        FROM review_event AS e
        WHERE c.action='eval-edit' AND e.action='edit'
          AND (c.actor_id, c.request_id) = (e.actor_id, e.request_id)
    """)
    op.execute("DELETE FROM command_receipt WHERE action LIKE 'eval-%'")
    op.drop_table("blind_batch")
    op.drop_table("candidate_review")
    op.drop_table("teacher_ref")
    op.execute("DROP FUNCTION protect_blind_batch()")
    op.execute("DROP FUNCTION deny_evaluation_update()")
