import json
from pathlib import Path

import pytest


SAMPLES = Path(__file__).resolve().parents[2] / "docs/superpowers/specs/examples/descriptive-statistics"


@pytest.fixture
def manifest_data():
    return json.loads((SAMPLES / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture
def packet_data():
    return json.loads((SAMPLES / "answers.json").read_text(encoding="utf-8"))


@pytest.fixture
def expected():
    return json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def m01():
    from app.domain.imports import parse_manifest

    return parse_manifest((SAMPLES / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture
def packet():
    from app.domain.imports import parse_packet

    return parse_packet((SAMPLES / "answers.json").read_text(encoding="utf-8"))


@pytest.fixture
def batch(m01, packet):
    from app.domain.imports import validate

    return validate(m01, packet)
