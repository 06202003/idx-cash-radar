"""Tests for CLI commands and skill/workflow manifest integrity."""

import json
from pathlib import Path

from idx_os.cli import main


def test_cli_regime_and_digest_json(capsys):
    rc = main(["regime", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["regime"] in ("RISK_ON", "CAUTIOUS", "DEFENSIVE")
    assert out["universe_count"] > 0

    rc2 = main(["digest", "--days", "7", "--json"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert "closed_count" in out2

    rc3 = main(["portfolio", "--json"])
    assert rc3 == 0
    out3 = json.loads(capsys.readouterr().out)
    assert "current_equity_idr" in out3


def test_skills_and_workflows_files_exist():
    root = Path(__file__).resolve().parent.parent
    expected = [
        "skills-index.yaml",
        "skills/idx-market-regime/SKILL.md",
        "skills/idx-position-sizer/SKILL.md",
        "skills/idx-pre-trade-gate/SKILL.md",
        "skills/idx-trade-memory/SKILL.md",
        "skills/idx-fundamental-audit/SKILL.md",
        "workflows/market-regime-daily.md",
        "workflows/pre-trade-discipline.md",
        "workflows/weekly-postmortem.md",
    ]
    for rel in expected:
        assert (root / rel).exists(), f"Missing {rel}"
