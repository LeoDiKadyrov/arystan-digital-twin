import sys
from pathlib import Path

SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def test_action_diff_imports():
    import action_diff

    assert hasattr(action_diff, "main")
    assert hasattr(action_diff, "diff_snapshot")
    assert hasattr(action_diff, "ALREADY_PROCESSED_KEY")


def test_idempotency_check(tmp_path):
    import action_diff

    jsonl = tmp_path / "precision.jsonl"
    jsonl.write_text(
        '{"date":"2026-05-10","briefing_date":"2026-05-09","item_id":"yougile:abc","section":"tasks","type":"yougile_task","acted":true,"evidence":"x"}\n',
        encoding="utf-8",
    )
    assert action_diff._already_processed(jsonl, "2026-05-09", "yougile:abc") is True
    assert action_diff._already_processed(jsonl, "2026-05-09", "yougile:zzz") is False


def test_handler_inbox_note_acted(tmp_path, monkeypatch):
    import action_diff

    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    note = tmp_path / "00_Inbox" / "test.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("hello", encoding="utf-8")

    item = {
        "id": "note:00_Inbox/test.md",
        "type": "inbox_note",
        "path": "00_Inbox/test.md",
    }
    snapshot_ts = "2026-05-08T07:00:00"

    # File mtime now is "after" snapshot_ts → acted
    acted, evidence = action_diff._dispatch_handler(item, snapshot_ts)
    assert acted is True
    assert "mtime" in evidence


def test_handler_inbox_note_not_acted(tmp_path, monkeypatch):
    import action_diff
    import os
    import time

    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    note = tmp_path / "00_Inbox" / "old.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("hello", encoding="utf-8")
    past = time.time() - 86400 * 7
    os.utime(note, (past, past))

    item = {
        "id": "note:00_Inbox/old.md",
        "type": "inbox_note",
        "path": "00_Inbox/old.md",
    }
    snapshot_ts = "2026-05-08T07:00:00"

    acted, evidence = action_diff._dispatch_handler(item, snapshot_ts)
    assert acted is False


def test_handler_inbox_note_deleted(tmp_path, monkeypatch):
    import action_diff

    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    item = {
        "id": "note:00_Inbox/missing.md",
        "type": "inbox_note",
        "path": "00_Inbox/missing.md",
    }
    acted, evidence = action_diff._dispatch_handler(item, "2026-05-08T07:00:00")
    assert acted is None
    assert "deleted" in evidence.lower() or "missing" in evidence.lower()


def test_handler_cross_signal_always_null():
    import action_diff

    item = {"id": "xsig:abc", "type": "cross_signal"}
    acted, evidence = action_diff._dispatch_handler(item, "2026-05-08T07:00:00")
    assert acted is None
    assert evidence == "cross_signal_qualitative"
