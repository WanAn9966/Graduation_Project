"""Run the same grading kernel on two local JSON inputs without a server."""

import argparse
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .domain.imports import ImportFault, parse_manifest, parse_packet, validate
from .domain.report import ScoreFault, summarize, verify_scores
from .domain.scoring import score


def _decimal_text(value: Decimal) -> str:
    if not isinstance(value, Decimal):
        raise TypeError(f"不能导出 {type(value).__name__}")
    return format(value, "f")


def main() -> None:
    parser = argparse.ArgumentParser(description="核对作业清单，计算初判和两级统计")
    parser.add_argument("--manifest", type=Path, required=True, help="清单 JSON")
    parser.add_argument("--answers", type=Path, required=True, help="作答 JSON")
    parser.add_argument("--independent", action="store_true", help="确认清单独立于作答包")
    args = parser.parse_args()
    try:
        manifest = parse_manifest(args.manifest.read_text(encoding="utf-8-sig"))
        packet = parse_packet(args.answers.read_text(encoding="utf-8-sig"))
        batch = validate(manifest, packet, independent=args.independent)
        marks = score(batch)
        report = summarize(batch, marks)
        verify_scores(batch, marks, report)
    except (OSError, UnicodeError, ImportFault, ScoreFault) as exc:
        parser.error(str(exc))

    output = {
        "work_id": batch.work_id,
        "manifest_id": batch.manifest_id,
        "rule_version": batch.rule_version,
        "check_level": batch.check_level,
        "unsubmitted": batch.unsubmitted,
        "students": dict(batch.students),
        "marks": [asdict(m) for m in marks],
        "report": asdict(report),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2, default=_decimal_text, allow_nan=False))


if __name__ == "__main__":
    main()
