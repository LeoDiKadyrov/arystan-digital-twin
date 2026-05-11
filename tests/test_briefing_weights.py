import sys
import json
from pathlib import Path

SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def _seed_jsonl(path: Path, entries: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def test_compute_weights_basic(tmp_path, monkeypatch):
    import briefing_weights

    jsonl = tmp_path / "p.jsonl"
    today = "2026-05-09"
    entries = []
    for i in range(10):
        entries.append(
            {
                "date": today,
                "briefing_date": today,
                "item_id": f"y{i}",
                "section": "tasks",
                "type": "yougile_task",
                "acted": True,
                "evidence": "",
            }
        )
    for i in range(5):
        entries.append(
            {
                "date": today,
                "briefing_date": today,
                "item_id": f"yn{i}",
                "section": "tasks",
                "type": "yougile_task",
                "acted": False,
                "evidence": "",
            }
        )
    for i in range(2):
        entries.append(
            {
                "date": today,
                "briefing_date": today,
                "item_id": f"yx{i}",
                "section": "tasks",
                "type": "yougile_task",
                "acted": None,
                "evidence": "",
            }
        )
    _seed_jsonl(jsonl, entries)

    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)

    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    assert abs(payload["sections"]["tasks"] - 10 / 15) < 0.001
    assert payload["total_samples"] == 15
    # 15 < 50 → cold_start True
    assert payload["cold_start"] is True


def test_cold_start_flag(tmp_path, monkeypatch):
    import briefing_weights

    jsonl = tmp_path / "p.jsonl"
    _seed_jsonl(jsonl, [])
    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)
    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    assert payload["cold_start"] is True
    assert payload["total_samples"] == 0


def test_min_sample_threshold(tmp_path, monkeypatch):
    import briefing_weights

    jsonl = tmp_path / "p.jsonl"
    today = "2026-05-09"
    entries = [
        {
            "date": today,
            "briefing_date": today,
            "item_id": f"r{i}",
            "section": "rare",
            "type": "rare_type",
            "acted": True,
            "evidence": "",
        }
        for i in range(4)
    ]
    _seed_jsonl(jsonl, entries)
    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)
    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    assert payload["sections"].get("rare", 0.5) == 0.5
