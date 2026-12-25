import json
from pathlib import Path

from neur_automata.review import write_report


def write(path: Path, rows: list[dict]) -> dict:
    (path / "bridge.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    return write_report(path)["healing"]


def at(t: float, hp: int, *, used: int = 0, stock: int = 5, mode: str = "world") -> dict:
    feedback = {"heal_nonce": used, "heal_status": "activated", "heal_hp_before": 100,
                "heal_hp_after": hp, "heal_left": stock} if used else {}
    return {"t": t, "wall_time": "2026-12-25T10:00:00+00:00", "kind": "snapshot", "data": {
        "session": "s", "seq": int(t * 10), "source": "native", "mode": mode, "scene": "a",
        "player_hp": hp, "player_max_hp": 1000, "pod_feedback": feedback,
        "recovery_by_size": {"small": stock, "medium": 0, "large": 0, "full": 0}}}


def asked(t: float, success: bool) -> dict:
    return {"t": t, "kind": "action_execute", "data": {
        "id": f"a{t}", "name": "pod_heal", "success": success, "session": "s"}}


def test_the_review_says_what_the_healing_cooldown_was_doing_in_danger(tmp_path: Path):
    healing = write(tmp_path, [
        at(0, 900), at(1, 100), asked(1.5, True), at(2, 350, used=1, stock=4),
        at(3, 350, used=1, stock=4),  # the same answer, repeated in every snapshot
        at(20, 200, used=1, stock=4), asked(21, False),
        at(30, 0, used=1, stock=4, mode="dead"), at(31, 0, used=1, stock=4, mode="dead"),
        at(70, 900, stock=3),  # one the human used
        at(71, 200, stock=3), at(72, 200, stock=3, mode="paused"), at(90, 200, stock=3),
        at(94, 600, stock=3),
    ])
    assert [(use["hp_before"], use["hp_after"]) for use in healing["uses"]] == [(100, 350)]
    assert [(row["hp"], row["cooldown_left"]) for row in healing["refused_while_cooling"]] == [
        (200, 41.0)]
    assert [(row["cooldown_left"], row["lowest_hp"], row["ended"])
            for row in healing["under_25_percent"]] == [
        (0.0, 100, "her item"), (42.0, 200, "death"), (0.0, 200, "recovered")]
    assert healing["under_25_percent"][-1]["seconds"] == 4  # the pause does not count
    assert [(row["cooldown_left"], row["items_in_stock"]) for row in healing["deaths"]] == [
        (32.0, 4)]
    assert healing["items_not_used_by_her"] == 1
    assert "Deaths: 1, of which during the cooldown: 1" in (tmp_path / "report.md").read_text()


def test_the_review_leaves_out_what_the_cooldown_did_not_cause(tmp_path: Path):
    def with_action(row: dict, action: str) -> dict:
        row["data"]["player_action"] = action
        return row

    healing = write(tmp_path, [
        at(0, 100), at(1, 350, used=1, stock=5),  # the stock follows a snapshot later
        at(2, 350, used=1, stock=4),
        at(3, 350, used=1, stock=4, mode="paused"), asked(3.5, False),
        at(4, 350, used=1, stock=0), asked(4.5, False),
        with_action(at(5, 1, used=1, stock=0), "self_destruct_final"),
        at(6, 1, used=1, stock=0), at(7, 0, used=1, stock=0, mode="loading"),
        at(8, 900, stock=2),  # an earlier save
    ])
    assert healing["refused_while_cooling"] == [] == healing["deaths"]
    assert [(row["self_destruct"], row["ended"]) for row in healing["under_25_percent"]] == [
        (False, "her item"), (True, "loading")]
    assert healing["items_not_used_by_her"] == 4
    assert "- Times under 25% HP: 1, of which" in (tmp_path / "report.md").read_text()
