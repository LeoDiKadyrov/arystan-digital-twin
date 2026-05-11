import sys
from pathlib import Path

SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))

from briefing import _briefing_id


def test_id_yougile_task():
    assert _briefing_id("yougile_task", task_id="abc123") == "yougile:abc123"


def test_id_chat():
    assert _briefing_id("chat", task_id="abc123") == "chat:abc123"


def test_id_inbox_note():
    assert (
        _briefing_id("inbox_note", path="00_Inbox/2026-05-09.md")
        == "note:00_Inbox/2026-05-09.md"
    )


def test_id_evergreen_note():
    assert (
        _briefing_id("evergreen_note", path="20_Evergreen/foo.md")
        == "evergreen:20_Evergreen/foo.md"
    )


def test_id_aitask():
    assert (
        _briefing_id("aitask", task_id="abc123", subtag="reply")
        == "aitask:abc123:reply"
    )


def test_id_cross_signal_deterministic():
    content = "Cross signal between project A and B"
    id1 = _briefing_id("cross_signal", content=content)
    id2 = _briefing_id("cross_signal", content=content)
    assert id1 == id2
    assert id1.startswith("xsig:")
    assert len(id1) == len("xsig:") + 12  # 12-char sha prefix


def test_id_project():
    assert _briefing_id("project", slug="second_brain") == "project:second_brain"


def test_id_unknown_type_raises():
    import pytest

    with pytest.raises(ValueError):
        _briefing_id("nonsense_type")


def test_write_snapshot(tmp_path, monkeypatch):
    import briefing

    monkeypatch.setattr(briefing, "SNAPSHOTS_DIR", tmp_path / "snaps")
    items = [
        {
            "id": "yougile:abc",
            "section": "tasks",
            "type": "yougile_task",
            "title": "Test",
        },
        {"id": "chat:def", "section": "chats", "type": "chat"},
    ]
    out = briefing.write_snapshot(items, "2026-05-09")
    assert out.exists()
    import json

    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["snapshot_date"] == "2026-05-09"
    assert len(payload["items"]) == 2
    assert payload["items"][0]["id"] == "yougile:abc"


def test_enumerate_tasks_items():
    import briefing

    items = briefing.enumerate_tasks_items(
        {
            "proj_a": ["task one", "task two"],
            "proj_b": ["task three"],
        }
    )
    assert len(items) == 3
    assert all(i["section"] == "tasks" for i in items)
    assert all(i["id"].startswith("yougile:") for i in items)
    items2 = briefing.enumerate_tasks_items(
        {
            "proj_a": ["task one", "task two"],
            "proj_b": ["task three"],
        }
    )
    assert [i["id"] for i in items] == [i["id"] for i in items2]
