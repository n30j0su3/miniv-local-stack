"""Technical result exports omit private operator review records."""
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[2]

def test_public_results_do_not_export_operator_review_state():
    data=json.loads((ROOT/'data/gsq-uncensored-certification-20261217.json').read_text())
    forbidden={'human_'+'qa','human_'+'approval','owner_waiver'}
    def visit(value):
        if isinstance(value,dict):
            assert not (set(value)&forbidden)
            for child in value.values():visit(child)
        elif isinstance(value,list):
            for child in value:visit(child)
    visit(data)
    assert len(data['lanes'])==6
    assert sum(row['result'].startswith('CERTIFIED') for row in data['lanes'])==2


def test_public_identity_and_copy_are_project_scoped():
    assert 'Copyright (c) 2026 N30j0su3/Freakingjson' in (ROOT/'LICENSE').read_text()
    for rel in ['README.md','recipes/low-vram-weights-lanes.md','docs/lessons-2026-12-17.md']:
        assert not re.search(r'QA humana aprobada por|aprobados por|aprobó su QA|publicación autorizada', (ROOT/rel).read_text(), re.I), rel
