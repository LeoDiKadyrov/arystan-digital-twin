import sys
import json
from pathlib import Path

SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def test_load_weights_missing_file_returns_uniform(tmp_path, monkeypatch):
    import briefing

    monkeypatch.setattr(briefing, "WEIGHTS_FILE", tmp_path / "missing.json")
    w = briefing.load_weights()
    assert w["cold_start"] is True
    assert w["sections"] == {}


def test_load_weights_normal(tmp_path, monkeypatch):
    import briefing

    f = tmp_path / "w.json"
    payload = {
        "computed_at": "2026-05-09T07:01:00",
        "window_days": 7,
        "total_samples": 87,
        "sections": {"tasks": 0.65, "chats": 0.40},
        "item_types": {"yougile_task": 0.70},
        "cold_start": False,
    }
    f.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(briefing, "WEIGHTS_FILE", f)
    w = briefing.load_weights()
    assert w["sections"]["tasks"] == 0.65
    assert w["cold_start"] is False


def test_load_weights_stale_treated_as_cold(tmp_path, monkeypatch):
    import briefing
    import os
    import time

    f = tmp_path / "w.json"
    payload = {
        "computed_at": "x",
        "window_days": 7,
        "total_samples": 100,
        "sections": {"tasks": 0.9},
        "item_types": {},
        "cold_start": False,
    }
    f.write_text(json.dumps(payload), encoding="utf-8")
    past = time.time() - 86400 * 3
    os.utime(f, (past, past))
    monkeypatch.setattr(briefing, "WEIGHTS_FILE", f)
    w = briefing.load_weights()
    assert w["cold_start"] is True


def test_section_render_decision():
    import briefing

    assert briefing._section_render_decision(0.20) == "collapsed"
    assert briefing._section_render_decision(0.45) == "normal"
    assert briefing._section_render_decision(0.75) == "expanded"
    assert briefing._section_render_decision(0.5) == "normal"
