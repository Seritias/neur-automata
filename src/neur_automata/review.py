"""Offline, bounded-memory review of local playthrough evidence."""

import json
import os
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .heal_review import HealReview

DETAIL_LIMIT = 500
IDENTITY_LIMIT = 50_000


def recording_path(path: Path) -> Path:
    return path / "recording" if (path / "recording").is_dir() else path


def add_marker(path: Path, note: str) -> Path:
    if not path.is_dir():
        raise ValueError(f"Session directory does not exist: {path}")
    note = note.strip()
    if not note or len(note) > 2000:
        raise ValueError("A note must contain 1–2000 characters")
    marker = {
        "schema": 1,
        "wall_time": datetime.now(UTC).isoformat(),
        "t": time.monotonic(),
        "session_directory": path.resolve().name,
        "kind": "marker",
        "data": {"note": note},
    }
    destination = path / "markers.jsonl"
    # One append per note: no shared recorder file or command server.
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (json.dumps(marker, ensure_ascii=False) + "\n").encode())
    finally:
        os.close(fd)
    return destination


def _load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _stamp(row: dict) -> dict:
    return {key: row[key] for key in ("wall_time", "t", "event_id") if key in row}


def review(path: Path) -> dict:
    directory = recording_path(path)
    files = sorted(directory.glob("events-*.jsonl"))
    if not files and (path / "bridge.jsonl").is_file():
        files = [path / "bridge.jsonl"]
    if not files:
        raise ValueError(f"No recording segments or bridge.jsonl found in {path}")
    counts: Counter = Counter()
    sources: Counter = Counter()
    modes: Counter = Counter()
    result = {
        "schema": 1,
        "session_directory": str(path.resolve()),
        "files": [p.name for p in files],
        "status": _load(directory / "status.json"),
        "auxiliary_status": _load(path / "auxiliary-status.json"),
        "metadata": _load(path / "session.json"),
        "counts": counts,
        "sources": sources,
        "modes": modes,
        "timeline": [],
        "warnings": [],
        "actions": [],
        "gaps": [],
        "unforwarded_dialogue": [],
        "ui_candidates": [],
        "unknown_creatures": [],
        "markers": [],
        "native_loss_max": {},
        "native_diagnostic_max": {},
        "coverage_warnings": [],
        "detail_limit": DETAIL_LIMIT,
        "details_omitted": Counter(),
    }

    def detail(category, item):
        if len(result[category]) < DETAIL_LIMIT:
            result[category].append(item)
        else:
            result["details_omitted"][category] += 1

    seen_dialogue = set()
    forwarded = set()
    pending = {}
    identities_capped = False
    last_snapshot = None
    last_state = None
    first_time = last_time = None
    last_event_id = None
    ui = {}
    unknown = set()
    action_by_revision = {}
    action_by_id = {}
    program_by_nonce = {}
    delivery_evidence = False
    healing = HealReview()
    for file in files:
        with file.open(encoding="utf-8", errors="replace") as stream:
            for number, line in enumerate(stream, 1):
                if not line.endswith("\n"):
                    counts["partial_lines"] += 1
                    continue
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict) or not isinstance(row.get("data"), dict):
                        raise ValueError("unexpected event shape")
                except ValueError:
                    counts["malformed_lines"] += 1
                    continue
                kind, data = row.get("kind", "unknown"), row["data"]
                counts[kind] += 1
                stamp = _stamp(row)
                stamp.update(file=file.name, line=number)
                t = row.get("t")
                if isinstance(t, (int, float)):
                    if first_time is None:
                        first_time = t
                    last_time = t
                event_id = row.get("event_id")
                if isinstance(event_id, int):
                    if last_event_id is not None and event_id > last_event_id + 1:
                        counts["event_id_gaps"] += event_id - last_event_id - 1
                    last_event_id = event_id
                if kind == "snapshot":
                    sources[data.get("source", "unknown")] += 1
                    if isinstance(t, (int, float)):
                        healing.snapshot(data, stamp, t)
                    modes[data.get("mode", "unknown")] += 1
                    identity = (data.get("session"), data.get("seq"))
                    if last_snapshot and identity != last_snapshot[0]:
                        same_session = identity[0] == last_snapshot[0][0]
                        gap = t - last_snapshot[1] if isinstance(t, (int, float)) else 0
                        skipped = (identity[1] - last_snapshot[0][1] - 1) if same_session else 0
                        if gap > 2 or skipped > 0:
                            detail(
                                "gaps",
                                {
                                    **stamp,
                                    "seconds": round(gap, 3),
                                    "skipped_sequences": max(0, skipped),
                                    "session_changed": not same_session,
                                },
                            )
                    if isinstance(t, (int, float)):
                        last_snapshot = (identity, t)
                    state = (
                        identity[0],
                        data.get("scene"),
                        data.get("mode"),
                        data.get("location"),
                        data.get("objective"),
                        data.get("capabilities"),
                    )
                    if state != last_state:
                        detail(
                            "timeline",
                            {
                                **stamp,
                                "kind": "game_state",
                                "session": identity[0],
                                **{
                                    k: data.get(k)
                                    for k in (
                                        "mode",
                                        "scene",
                                        "location",
                                        "objective",
                                        "player",
                                        "player_hp",
                                        "capabilities",
                                    )
                                },
                            },
                        )
                        last_state = state
                    for entry in data.get("dialogue", []):
                        key = (identity[0], entry.get("id"))
                        if key not in seen_dialogue:
                            if len(seen_dialogue) >= IDENTITY_LIMIT:
                                identities_capped = True
                                continue
                            seen_dialogue.add(key)
                            counts["dialogue_observed"] += 1
                            if key not in forwarded:
                                pending[key] = {**stamp, "session": key[0], **entry}
                    for enemy in data.get("enemies", []):
                        name = enemy.get("name", "")
                        if "(em" in name and name not in unknown and len(unknown) < DETAIL_LIMIT:
                            unknown.add(name)
                            detail(
                                "unknown_creatures", {**stamp, "name": name, "id": enemy.get("id")}
                            )
                    feedback = data.get("pod_feedback", {})
                    if isinstance(feedback, dict):
                        nonce = feedback.get("program_nonce")
                        linked = program_by_nonce.get((identity[0], nonce)) if nonce else None
                        if (
                            linked
                            and linked["program_feedback"] is None
                            and feedback.get("program_status") in {"activated", "rejected"}
                        ):
                            linked["program_feedback"] = {
                                **stamp,
                                "session": identity[0],
                                "seq": identity[1],
                                "status": feedback["program_status"],
                                "reason": feedback.get("program_reason", ""),
                            }
                elif kind in ("context_delivery", "speech_delivery"):
                    delivery_evidence = True
                    for key in data.get("dialogue_keys", []):
                        key = tuple(key)
                        if len(key) == 2 and key not in forwarded:
                            if len(forwarded) >= IDENTITY_LIMIT:
                                identities_capped = True
                                continue
                            forwarded.add(key)
                            pending.pop(key, None)
                    counts["creature_rows_sent"] += len(data.get("creature_ids", []))
                elif kind == "action_execute":
                    counts["actions_accepted" if data.get("success") else "actions_rejected"] += 1
                    if isinstance(t, (int, float)):
                        healing.action(data, stamp, t)
                    action = {
                        **stamp,
                        **data,
                        "result_sent": False,
                        "replays": 0,
                        "control_drained": None,
                        "program_feedback": None,
                    }
                    retained = len(result["actions"]) < DETAIL_LIMIT
                    detail("actions", action)
                    if retained:
                        action_by_id[data.get("id")] = action
                        if data.get("success") and data.get("session") is not None:
                            action_by_revision[(data["session"], data.get("revision_after"))] = (
                                action
                            )
                elif kind == "control":
                    linked = action_by_revision.get((data.get("session"), data.get("revision")))
                    if linked and linked["control_drained"] is None:
                        linked["control_drained"] = {
                            **stamp,
                            "based_on_seq": data.get("based_on_seq"),
                            "revision": data.get("revision"),
                            "program_nonce": data.get("program_nonce"),
                            "takeover": data.get("takeover"),
                            "fire": data.get("fire"),
                            "target": data.get("target"),
                        }
                        nonce = data.get("program_nonce")
                        if nonce and linked.get("name") == "pod_program":
                            program_by_nonce[(data.get("session"), nonce)] = linked
                elif kind == "action_replay":
                    linked = action_by_id.get(data.get("id"))
                    if linked:
                        linked["replays"] += 1
                elif kind == "out":
                    command = data.get("command")
                    if command == "context":
                        counts["context_sent"] += 1
                    elif command == "actions/register":
                        counts["registration_sent"] += 1
                    elif command == "actions/force":
                        counts["forced_actions_sent"] += 1
                    elif command == "action/result":
                        payload = data.get("data")
                        action_id = payload.get("id") if isinstance(payload, dict) else None
                        linked = action_by_id.get(action_id)
                        if linked:
                            linked["result_sent"] = True
                elif kind in {"adapter_rejected", "control_failed", "ws_failed", "action_rejected"}:
                    detail("warnings", {**stamp, "kind": kind, "data": data})
                elif kind in {"adapter_connection", "ws_connection"}:
                    detail("timeline", {**stamp, "kind": kind, "data": data})
                elif kind == "adapter_event":
                    counts["native_" + str(data.get("kind", "event"))] += 1
                    payload = data.get("data", {})
                    if not isinstance(payload, dict):
                        continue
                    if data.get("kind") == "ui_text" and payload.get("outcome") == "unknown_caller":
                        key = (str(payload.get("caller_rva")), str(payload.get("text", "")))
                        if key in ui:
                            ui[key]["observations"] += 1
                            ui[key]["last"] = stamp
                        elif len(ui) < DETAIL_LIMIT:
                            ui[key] = {**stamp, **payload, "observations": 1, "last": stamp}
                        else:
                            result["details_omitted"]["ui_candidates"] += 1
                    if data.get("kind") == "native_state":
                        for key, value in payload.get("loss", {}).items():
                            if isinstance(value, int):
                                destination = (
                                    result["native_loss_max"]
                                    if key in {"queue_dropped", "transport_dropped"}
                                    else result["native_diagnostic_max"]
                                )
                                destination[key] = max(value, destination.get(key, 0))
                        for missing in payload.get("missing_catalog", []):
                            if not isinstance(missing, dict):
                                continue
                            em_id = missing.get("em_id")
                            if em_id and em_id not in unknown and len(unknown) < DETAIL_LIMIT:
                                unknown.add(em_id)
                                detail(
                                    "unknown_creatures",
                                    {**stamp, **missing, "source": "native_state"},
                                )
    result["healing"] = healing.result()
    result["ui_candidates"] = list(ui.values())
    counts["dialogue_keys_sent"] = len(forwarded)
    result["dialogue_delivery_ids_available"] = delivery_evidence
    for item in pending.values():
        detail("unforwarded_dialogue", item)
    counts["dialogue_without_send_evidence"] = len(pending)
    result["identity_limit_reached"] = identities_capped
    result["duration_seconds"] = round(last_time - first_time, 3) if first_time is not None else 0
    status = result["status"]
    if status.get("state") != "closed":
        result["coverage_warnings"].append(
            f"Recorder state is {status.get('state', 'unknown')}; clean close is unconfirmed."
        )
    if any(status.get("dropped_by_kind", {}).values()):
        result["coverage_warnings"].append("Bridge recorder dropped events; see status.json.")
    if any(result["native_loss_max"].values()):
        result["coverage_warnings"].append(
            "Native observation queue or transport dropped events; see native_loss_max."
        )
    auxiliary = result["auxiliary_status"]
    for item in auxiliary.get("logs", []):
        if item.get("omitted_bytes") or item.get("error") or item.get("drain_incomplete"):
            result["coverage_warnings"].append(
                f"Auxiliary log {item.get('file', 'unknown')} has incomplete coverage."
            )
    native_log = auxiliary.get("native", {})
    if any(
        native_log.get(key) for key in ("omitted_bytes", "unread_bytes", "replacements", "error")
    ):
        result["coverage_warnings"].append("Native text log slice has incomplete coverage.")
    markers = path / "markers.jsonl"
    if markers.exists():
        with markers.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        detail("markers", item)
                except ValueError:
                    counts["malformed_markers"] += 1
    return result


def _healing_lines(healing: dict) -> list[str]:
    """The uses of `pod_heal` and the moments that say whether its cooldown fits."""
    refused, low, deaths = (
        healing[key] for key in ("refused_while_cooling", "under_25_percent", "deaths")
    )

    fought = [row for row in low if not row["self_destruct"]]

    def cooling(rows: list[dict]) -> int:
        return sum(row["cooldown_left"] > 0 for row in rows)

    lines = [
        "## Healing", "",
        f"`pod_heal` has a cooldown of {healing['cooldown_seconds']:.0f} s.", "",
        f"- Recovery items used by Neuro: {len(healing['uses'])}",
        f"- Recovery items gone from the stock without her: {healing['items_not_used_by_her']}",
        f"- Requests of hers refused because of the cooldown: {len(refused)}",
        f"- Times under 25% HP: {len(fought)}, of which began during the cooldown: "
        f"{cooling(fought)}",
        f"- Times under 25% HP because of a self-destruct or berserk mode: "
        f"{len(low) - len(fought)}",
        f"- Deaths: {len(deaths)}, of which during the cooldown: {cooling(deaths)}",
        "",
    ]
    rows = [(use["t"], use, f"used an item: {use['hp_before']} to {use['hp_after']} HP of "
             f"{use['max_hp']}") for use in healing["uses"]]
    rows += [(row["t"], row, f"asked at {row['hp']} of {row['max_hp']} HP and was refused")
             for row in refused]
    rows += [(row["t"], row, f"under 25%: down to {row['lowest_hp']} of {row['max_hp']} HP, "
              f"{row['seconds']:.1f} s of play, {row.get('ended', 'open at the end')}"
              + (" (after a self-destruct or in berserk mode)" if row["self_destruct"] else ""))
             for row in low]
    rows += [(row["t"], row, f"died with {row['items_in_stock']} items in stock")
             for row in deaths]
    if rows:
        lines += ["| Time (UTC) | What | Cooldown left |", "| --- | --- | --- |"]
        lines += [f"| {str(row.get('wall_time', t))[11:19]} | {what} | "
                  + (f"{row['cooldown_left']:.0f} s |" if row.get("cooldown_left") else "|")
                  for t, row, what in sorted(rows, key=lambda row: row[0])[:60]]
        lines += [""]
    return lines


def write_report(path: Path) -> dict:
    result = review(path)
    counts = result["counts"]
    status = result["status"]
    lines = [
        "# Playthrough recording review",
        "",
        f"Sources observed: {dict(result['sources']) or 'none'}. "
        f"Recorded span: {result['duration_seconds']:.1f} seconds.",
        f"Recorder state: **{status.get('state', 'unknown / legacy trace')}**. "
        f"Dropped events: {status.get('dropped_by_kind', {})}.",
        "",
        "`out` means the WebSocket send completed, not that the AI processed it. "
        "`control` means the TCP writer drained, not that the game applied it. "
        "Native feedback supplies separate evidence of firing/program activation. "
        "HP changes alone do not establish which actor caused damage.",
        "Action rows join the first drained control with the action's session and resulting "
        "controller revision. Program feedback joins by session and program nonce; a missing "
        "join means application was not observed in this recording.",
        "",
        f"- Snapshots: {counts['snapshot']}",
        f"- WebSocket sends: {counts['context_sent']} contexts, "
        f"{counts['registration_sent']} registrations, "
        f"{counts['forced_actions_sent']} forced-action requests",
        f"- Actions: {counts['actions_accepted']} accepted, {counts['actions_rejected']} rejected",
        f"- Dialogue: {counts['dialogue_observed']} observed IDs; "
        f"{counts['dialogue_keys_sent']} IDs with successful send evidence; "
        f"{counts['dialogue_without_send_evidence']} without such evidence",
        f"- Snapshot gaps: {len(result['gaps'])} listed; "
        f"event ID gaps: {counts['event_id_gaps']}; malformed/partial lines: "
        f"{counts['malformed_lines']}/{counts['partial_lines']}",
        f"- Raw UI candidates: {len(result['ui_candidates'])}; "
        f"unknown creature labels: {len(result['unknown_creatures'])}",
        f"- Native observation drops: {result['native_loss_max']}; "
        f"other native diagnostic counters: {result['native_diagnostic_max']}",
        "",
        "Coverage limits: UI candidates include menus/HUD text and require inspection; "
        "they are not automatically missing dialogue. Text outside the installed hooks, "
        "periods without the bridge, queue losses, and data after the recording cap are not "
        "fully captured. Native tick_ms and Python monotonic t use different clocks; join "
        "native state by session/snapshot_seq. Markers are human annotations ordered by UTC.",
        "",
    ]
    if status.get("state") != "closed":
        lines += [
            "**Recording has no clean-close evidence (or is still active). "
            "Its tail/coverage may be incomplete.**",
            "",
        ]
    if result["coverage_warnings"]:
        lines += ["## Coverage warnings", ""]
        lines += [f"- {warning}" for warning in result["coverage_warnings"]]
        lines += [""]
    if not result["dialogue_delivery_ids_available"]:
        lines += [
            "No dialogue-ID delivery records found. This may be a legacy trace; "
            "do not interpret the unmatched count as confirmed lost dialogue.",
            "",
        ]
    lines += _healing_lines(result["healing"])
    for title, key in (
        ("Markers", "markers"),
        ("Timeline", "timeline"),
        ("Warnings", "warnings"),
        ("Snapshot gaps", "gaps"),
        ("Actions", "actions"),
        ("Dialogue without send evidence", "unforwarded_dialogue"),
        ("Raw UI candidates for investigation", "ui_candidates"),
        ("Unknown creature labels", "unknown_creatures"),
    ):
        lines += [f"## {title}", ""]
        for item in result[key][:30]:
            # JSON fenced evidence prevents game text being treated as report markup.
            lines += ["```json", json.dumps(item, ensure_ascii=False), "```", ""]
        if not result[key]:
            lines += ["None recorded.", ""]
        if len(result[key]) > 30:
            lines += ["More entries are in report.json.", ""]
    lines += [
        f"Detail lists are capped at {DETAIL_LIMIT}; omissions: "
        f"{dict(result['details_omitted'])}. Identity tracking capped: "
        f"{result['identity_limit_reached']}. Raw segments remain the source evidence.",
        "",
    ]
    (path / "report.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (path / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return result
