"""Apply the pinned database migration and opt in to a synthetic classroom."""

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

from backend.app.bootstrap import provision
from backend.app.db.base import configured_engine


MIGRATIONS = Path(__file__).resolve().parents[1] / "backend" / "alembic.ini"


def initialize(engine: Engine, accounts: Path | None, *, password_file: Path | None = None,
               evaluation_reviewer: bool = False) -> None:
    if accounts is not None:
        if accounts.exists():
            raise FileExistsError("凭据文件已存在，拒绝覆盖")
        if not accounts.parent.is_dir():
            raise ValueError("请先创建私有凭据目录")
    if password_file is not None:
        password = password_file.read_text(encoding="utf-8-sig").rstrip("\r\n")
        if not password.strip() or "\n" in password or "\r" in password:
            raise ValueError("试验口令文件须是单行非空文本")

    cfg = Config(str(MIGRATIONS))
    cfg.attributes["engine"] = engine
    command.upgrade(cfg, "head")
    if accounts is not None:
        if password_file is None:
            provision(engine, accounts, evaluation_reviewer=evaluation_reviewer)
        else:
            provision(engine, accounts, password_prompt=lambda _: password,
                      evaluation_reviewer=evaluation_reviewer)


def main():
    parser = argparse.ArgumentParser(description="迁移数据库并按需初始化合成班级")
    parser.add_argument("--accounts", type=Path, help="首次使用时生成演示账号哈希文件")
    parser.add_argument("--password-file", type=Path, help="独立验收专用的单行模拟班口令文件")
    parser.add_argument("--evaluation-reviewer", action="store_true", help="为空模拟库增设独立评阅教师 T03")
    args = parser.parse_args()
    if args.password_file is not None and args.accounts is None:
        parser.error("--password-file 仅可配合 --accounts")
    if args.evaluation_reviewer and args.accounts is None:
        parser.error("--evaluation-reviewer 仅可配合 --accounts")
    engine = configured_engine()
    try:
        initialize(engine, args.accounts, password_file=args.password_file,
                   evaluation_reviewer=args.evaluation_reviewer)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
