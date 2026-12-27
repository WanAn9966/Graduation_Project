"""Create members, assignment inputs and command receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "001"
down_revision = None


def upgrade():
    op.create_table(
        "member",
        sa.Column("user_id", sa.Text, primary_key=True),
        sa.Column("class_id", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("student_code", sa.Text),
        sa.Column("can_adjust", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("session_version", sa.Integer, nullable=False, server_default="1"),
        sa.UniqueConstraint("class_id", "student_code"),
        sa.UniqueConstraint("user_id", "class_id"),
        sa.CheckConstraint("session_version > 0"),
        sa.CheckConstraint(r"""
            (role = 'teacher' AND student_code IS NULL)
            OR (role = 'student' AND student_code IS NOT NULL AND student_code ~ '\S'
                AND NOT can_adjust)
        """),
    )
    op.execute("""
        CREATE FUNCTION bump_member_session_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (OLD.enabled, OLD.role, OLD.class_id, OLD.student_code, OLD.can_adjust)
                IS DISTINCT FROM
               (NEW.enabled, NEW.role, NEW.class_id, NEW.student_code, NEW.can_adjust) THEN
                NEW.session_version := OLD.session_version + 1;
            ELSIF NEW.session_version < OLD.session_version THEN
                RAISE EXCEPTION 'session_version cannot decrease' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER member_session_change BEFORE UPDATE ON member
        FOR EACH ROW EXECUTE FUNCTION bump_member_session_version()
    """)
    op.create_table(
        "assignment",
        sa.Column("work_id", sa.Text, primary_key=True),
        sa.Column("class_id", sa.Text, nullable=False),
        sa.Column("course_code", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("teacher_id", sa.Text, nullable=False),
        # Revision 003 adds the composite draft references.
        sa.Column("active_draft_id", sa.BigInteger),
        sa.Column("current_release_id", sa.BigInteger),
        sa.ForeignKeyConstraint(["teacher_id", "class_id"], ["member.user_id", "member.class_id"]),
    )
    op.create_table(
        "snapshot",
        sa.Column("snap_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("work_id", sa.Text, sa.ForeignKey("assignment.work_id"), nullable=False),
        sa.Column("manifest_id", sa.Text, nullable=False),
        sa.Column("rule_version", sa.Text, nullable=False),
        sa.Column("check_level", sa.Text, nullable=False),
        sa.Column("dataset", sa.Text, nullable=False),
        sa.Column("manifest", JSONB, nullable=False),
        sa.Column("source", JSONB, nullable=False),
        sa.Column("created_by", sa.Text, sa.ForeignKey("member.user_id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("work_id", "snap_id"),
        sa.CheckConstraint("check_level IN ('independent', 'internal')"),
        sa.CheckConstraint("dataset IN ('demo', 'dev', 'eval')"),
    )
    op.create_index("ix_snapshot_work_created", "snapshot", ["work_id", "created_at"])
    op.create_table(
        "point",
        sa.Column("snap_id", sa.BigInteger, sa.ForeignKey("snapshot.snap_id"), primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("question_id", sa.Text, nullable=False),
        sa.Column("concept_id", sa.Text, nullable=False),
        sa.Column("standard", sa.Numeric, nullable=False),
        sa.Column("max_score", sa.Numeric, nullable=False),
        sa.Column("methods", JSONB),
        sa.CheckConstraint("standard NOT IN ('NaN', 'Infinity', '-Infinity')"),
        sa.CheckConstraint("max_score > 0 AND max_score < 'Infinity'"),
    )
    op.create_table(
        "submission",
        sa.Column("snap_id", sa.BigInteger, sa.ForeignKey("snapshot.snap_id"), primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("student_code", sa.Text, nullable=False),
        sa.Column("student_user_id", sa.Text, sa.ForeignKey("member.user_id"), nullable=False),
        sa.UniqueConstraint("snap_id", "student_code"),
        sa.UniqueConstraint("snap_id", "student_user_id"),
    )
    op.create_table(
        "answer",
        sa.Column("snap_id", sa.BigInteger, primary_key=True),
        sa.Column("sub_id", sa.Text, primary_key=True),
        sa.Column("point_id", sa.Text, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("raw_value", sa.Text),
        sa.Column("value_num", sa.Numeric),
        sa.Column("process", sa.Text),
        sa.ForeignKeyConstraint(["snap_id", "sub_id"], ["submission.snap_id", "submission.sub_id"]),
        sa.ForeignKeyConstraint(["snap_id", "point_id"], ["point.snap_id", "point.point_id"]),
        sa.CheckConstraint(r"""
            (status = 'blank' AND raw_value IS NULL AND value_num IS NULL AND process IS NULL)
            OR (status = 'answered' AND raw_value IS NOT NULL AND raw_value ~ '\S'
                AND value_num IS NOT NULL AND value_num NOT IN ('NaN', 'Infinity', '-Infinity')
                AND (process IS NULL OR process ~ '\S'))
        """),
    )
    op.create_table(
        "command_receipt",
        sa.Column("actor_id", sa.Text, sa.ForeignKey("member.user_id"), primary_key=True),
        sa.Column("request_id", sa.Text, primary_key=True),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("target", sa.Text, nullable=False),
        sa.Column("params_digest", sa.Text, nullable=False),
        sa.Column("http_status", sa.Integer, nullable=False),
        sa.Column("result", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("command_receipt")
    op.drop_table("answer")
    op.drop_table("submission")
    op.drop_table("point")
    op.drop_table("snapshot")
    op.drop_table("assignment")
    op.drop_table("member")
    op.execute("DROP FUNCTION bump_member_session_version()")
