"""A loopback status page for an OBS browser source: what Neuro's Pod is doing."""

import asyncio
import json
import logging
from collections import deque
from collections.abc import Callable

from .models import Snapshot
from .world import (
    Aliases,
    AreaChanged,
    Destroyed,
    EncounterEnded,
    EncounterStarted,
    Event,
    FastTravelled,
    GameStarted,
    ModeChanged,
    ObjectiveChanged,
    OverrideChanged,
    PlayerDied,
    PlayerHurt,
    PodSwitched,
    ProgramResult,
    display_name,
)

LOG = logging.getLogger(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Neuro's Pod</title>
<style>
  html, body { margin: 0; background: transparent; font-family: "Segoe UI", sans-serif; }
  #pod { display: inline-block; min-width: 300px; max-width: 420px; padding: 10px 14px;
         background: rgba(218, 212, 187, 0.92); color: #4e4b42;
         border-left: 6px solid #4e4b42; box-shadow: 4px 4px 0 rgba(78, 75, 66, 0.35); }
  #pod.offline { opacity: 0.55; }
  .title { font-size: 12px; letter-spacing: 3px; text-transform: uppercase; opacity: 0.8; }
  .order { font-size: 22px; font-weight: 600; margin: 2px 0 6px; text-transform: uppercase; }
  .target { font-size: 15px; }
  .bar { height: 6px; background: rgba(78, 75, 66, 0.25); margin: 4px 0 6px; }
  .bar > div { height: 100%; background: #4e4b42; transition: width 0.2s; }
  .note { font-size: 13px; margin-top: 4px; }
  .events { font-size: 13px; margin-top: 6px; border-top: 1px solid rgba(78, 75, 66, 0.4);
            padding-top: 4px; }
  .events div { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style></head>
<body><div id="pod" class="offline">
  <div class="title" id="title">Neuro &middot; Pod</div>
  <div class="order" id="order">offline</div>
  <div class="target" id="target"></div>
  <div class="bar" id="bar" hidden><div id="fill"></div></div>
  <div class="note" id="note"></div>
  <div class="events" id="events" hidden></div>
</div>
<script>
const $ = (id) => document.getElementById(id);
function render(s) {
    document.title = s.name + "'s Pod";
    $("title").textContent = s.name + " \\u00b7 Pod";
    $("pod").className = s.online ? "" : "offline";
    $("order").textContent = s.order;
    const hp = s.target && s.target.max_hp ? "  " + s.target.hp + "/" + s.target.max_hp : "";
    $("target").textContent = s.target ? "\\u25B6 " + s.target.name + hp : "";
    $("bar").hidden = !s.target || !s.target.max_hp;
    if (s.target && s.target.max_hp)
      $("fill").style.width = (100 * s.target.hp / s.target.max_hp) + "%";
    $("note").textContent = s.note || "";
    $("events").hidden = !s.events.length;
    $("events").replaceChildren(...s.events.map((t) => {
      const d = document.createElement("div"); d.textContent = t; return d;
    }));
}
async function poll() {
  try {
    render(await (await fetch("state.json", {cache: "no-store"})).json());
  } catch (e) {
    $("pod").className = "offline"; $("order").textContent = "offline";
  }
  setTimeout(poll, 250);
}
render(/*STATE*/);
setTimeout(poll, 250);
</script></body></html>
"""


class Overlay:
    """Serve PAGE and a JSON status on 127.0.0.1 only."""

    def __init__(self, state: Callable[[], dict], port: int = 8765):
        self.state = state
        self.port = port
        self.server: asyncio.Server | None = None

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]
        LOG.info("Pod overlay for OBS: http://127.0.0.1:%s/", self.port)

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request = await asyncio.wait_for(reader.readline(), timeout=2)
            while (header := await asyncio.wait_for(reader.readline(), timeout=2)) not in (
                b"\r\n",
                b"\n",
                b"",
            ):
                if len(header) > 8192:
                    return
            parts = request.decode("latin-1").split()
            path = parts[1].split("?")[0] if len(parts) >= 2 and parts[0] == "GET" else None
            if path == "/state.json":
                body, kind, status = json.dumps(self.state()).encode(), "application/json", 200
            elif path in ("/", "/index.html"):
                state = json.dumps(self.state()).replace("<", "\\u003c")
                body = PAGE.replace("/*STATE*/", state).encode()
                kind, status = "text/html; charset=utf-8", 200
            else:
                body, kind, status = b"not found", "text/plain", 404
            writer.write(
                f"HTTP/1.1 {status} {'OK' if status == 200 else 'Not Found'}\r\n"
                f"Content-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
                "Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except (TimeoutError, ConnectionError, UnicodeDecodeError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass


class EventLog:
    """The last few things worth showing on stream, as short headlines."""

    def __init__(self, size: int = 3):
        self.lines: deque[str] = deque(maxlen=size)

    def add(self, text: str):
        text = " ".join(text.split())
        if text:
            self.lines.append(text[:60])


def headline(event: Event, snapshot: Snapshot, human: str, character: str) -> str:
    player = snapshot.player or "The android"
    if isinstance(event, EncounterStarted):
        count = len(event.hostiles)
        return f"Combat! {count} hostile{'s' if count != 1 else ''}"
    if isinstance(event, Destroyed):
        name = display_name(event.enemy.name)
        return f"{name} destroyed" + (f" by {character}'s Pod" if event.neuro_target else "")
    if isinstance(event, EncounterEnded):
        return "Combat over"
    if isinstance(event, PlayerHurt):
        return f"{player} {'in danger' if event.critical else 'hurt'}: {event.hp}/{event.max_hp} HP"
    if isinstance(event, PlayerDied):
        return f"{player} has fallen"
    if isinstance(event, OverrideChanged):
        if not event.on:
            return f"Pod back to {character}"
        return f"{human[:1].upper() + human[1:]} took the Pod"
    if isinstance(event, ProgramResult):
        return event.message
    if isinstance(event, ObjectiveChanged):
        return f"Objective: {event.text}"
    if isinstance(event, AreaChanged):
        return f"Entered {event.location}"
    if isinstance(event, FastTravelled):
        return f"Fast travel: {event.destination}" if event.destination else "Fast travel"
    if isinstance(event, GameStarted):
        return "Game on"
    if isinstance(event, PodSwitched):
        return f"Switched to Pod {event.pod}"
    if isinstance(event, ModeChanged):
        what = "flight unit" if event.mode == "flight" else "hacking"
        return f"{what.capitalize()} {'started' if event.entered else 'over'}"
    return ""


def decision_headline(name: str, args: dict, aliases: Aliases, character: str) -> str:
    if name == "pod_order":
        return f"{character}: {args.get('order', '?')}"
    if name in ("pod_focus", "pod_engage"):
        target = aliases.by_native.get(str(args.get("target")), str(args.get("target")))
        verb = "focuses" if name == "pod_focus" else "provokes"
        return f"{character} {verb} {target}"
    if name == "pod_program":
        return f"{character} uses the Pod program"
    if name == "pod_light":
        return f"{character} turns the light {'on' if args.get('on') else 'off'}"
    return ""
