"""Hours of play in minutes: the bridge and the simulated game on a clock of their own.

The scenes follow each other at random, with loads, deaths, chapters, cutscenes, flight,
hacking and pauses between them. Neuro's connection and the adapter's drop now and then.
`Neuro` knows only what the bridge sends her, and notes what does not add up. The test plays
some minutes. This plays a whole stream and prints its numbers:

    PYTHONPATH=src python tests/test_stream.py --hours 8
"""

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import Counter, deque
from collections.abc import Iterator
from itertools import count

import pytest

from neur_automata import simulator
from neur_automata.gateway import Gateway
from neur_automata.models import (
    RULES,
    Capabilities,
    Dialogue,
    Notice,
    ObjectiveMarker,
    PodFeedback,
    RecoveryItems,
)
from neur_automata.neuro import NeuroSession
from neur_automata.scanner import SimulatedScan
from neur_automata.scenes import SCENES, TICK, Mob, Scene, machine
from neur_automata.speech import LONGEST_MS
from neur_automata.world import PLAY_MODES

PLACES = ("City Ruins", "Desert Zone", "Forest Zone", "Flooded City", "Amusement Park")
KINDS = ("Small Stubby", "Small Biped", "Small Flyer", "Medium Biped", "Small Sphere")
WORDS = ("the machines keep moving towards the old factory and nobody at the camp knows why "
         "they stopped talking to us after the last signal came in from the desert").split()
# A line that reaches her later than this after it was on screen is old news.
LATE_SECONDS = 15.0
# No collection in the bridge may grow past this.
MOST_ENTRIES = 600
# No request of hers may stay open longer. A cast line waits longest, for a bite.
LONGEST_REQUEST = 30.0
# How long a connection is away. Longer than ten seconds, and what she missed is left out.
AWAY_SECONDS = (1, 5, 40, 120)


class Still(Scene):
    """A stretch in one mode: a load, a cutscene, hacking or a menu."""

    def __init__(self, mode: str, seconds: float):
        super().__init__()
        self.seconds = seconds
        self.fields.update(mode=mode, capabilities=Capabilities(dialogue=True))
        if mode == "loading":
            self.fields.update(player_hp=None, player_max_hp=None, last_hit=None, location="",
                               recovery_items=None, recovery_by_size=None)

    def play(self):
        self.done = self.t >= self.seconds


class Flight(Scene):
    """A flight unit against flyers that come in three waves."""

    def __init__(self):
        super().__init__()
        self.fields.update(mode="flight", capabilities=Capabilities(
            fire=True, program=True, dialogue=True))

    def play(self):
        if self.at(4) or self.at(30) or self.at(60):
            self.enemies += [machine(f"flyer-{self.ticks}-{n}", "Medium Flyer", 900, 120.0, 20)
                             for n in range(3)]
        for enemy in self.enemies:
            enemy.hostile = enemy.attacking_player = True
        if self.enemies:
            self.attack(self.enemies[0], 12)
        self.done = self.t >= 90


class LostFight(Mob):
    """The android dies in it."""

    def play(self):
        if self.t < 15:
            return super().play()
        self.fields.update(player_hp=0, mode="dead", capabilities=Capabilities(dialogue=True))
        self.done = self.t >= 19


class Explore(Scene):
    """A few minutes on foot: animals, pickups, quests, a new place and a new objective."""

    def __init__(self, rng: random.Random):
        super().__init__()
        self.rng, self.seconds = rng, rng.uniform(60, 300)
        self.fields.update(pickups=[], quests=[])

    def play(self):
        roll = self.rng.random()
        if roll < 0.004:
            self.enemies[:] = [machine(f"animal-{self.ticks}", "Moose", 300, 25.0, 5)]
            self.enemies[0].kind = "wildlife"
        elif roll < 0.012:
            self.fields["pickups"] = [Notice(id="new", text="Iron Ore obtained.")]
        elif roll < 0.014:
            name = f"Request {self.rng.randrange(1000)}"
            self.fields["quests"] = [Notice(id="new", text=f'"{name}" accepted.')]
        elif roll < 0.016:
            self.fields["location"] = self.rng.choice(PLACES)
        elif roll < 0.018:
            self.fields["objective"] = f"Reach point {self.rng.randrange(1000)}."
        self.fields["objective_marker"] = ObjectiveMarker(
            distance=100.0, up=0.0, ahead=100.0, right=0.0)
        self.fields["player_action"] = "pat" if self.ticks % 1500 < 20 else ""
        self.done = self.t >= self.seconds


class Socket:
    """Neuro's side of one connection."""

    def __init__(self, neuro: "Neuro"):
        self.neuro, self.frames, self.broken = neuro, [], False

    async def send(self, raw: str) -> None:
        if self.broken:
            raise ConnectionError("simulated drop")
        self.neuro.hear(json.loads(raw))

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self.frames:
            raise StopAsyncIteration
        return self.frames.pop(0)


class Neuro:
    """What she knows from the messages alone, and what she does."""

    def __init__(self, rng: random.Random, clock):
        self.rng, self.clock = rng, clock
        self.ids = count(1)
        self.problems: list[str] = []
        self.log: list[tuple[str, int, bool]] = []  # type, size, in a fight
        self.awaited: dict[str, str] = {}  # the results to come, by action ID
        self.forces = Counter()
        self.unheard: dict[str, float] = {}  # what was said in the game, and when
        self.heard: deque[str] = deque(maxlen=100)
        self.fighting = False
        self.connected()

    def connected(self) -> None:
        self.actions: dict[str, dict] = {}
        self.speech: dict[str, float] = {}
        self.force: tuple[list[str], float] | None = None
        self.awaited.clear()
        self.heard.clear()
        self.next_act = self.clock() + 5

    def problem(self, text: str) -> None:
        self.problems.append(f"{self.clock():.1f} s: {text}")

    def hear(self, message: dict) -> None:
        now, command, data = self.clock(), message["command"], message.get("data") or {}
        text = ""
        if command == "context":
            text = data["message"]
        elif command == "speech/started":
            text = data["text"]
            self.speech[data["id"]] = now
        elif command == "speech/ended":
            if self.speech.pop(data["id"], None) is None:
                self.problem(f"{data['id']} ended without a start")
        elif command == "actions/register":
            for action in data["actions"]:
                if action["name"] in self.actions:
                    self.problem(f"{action['name']} registered twice")
                self.actions[action["name"]] = action
        elif command == "actions/unregister":
            for name in data["action_names"]:
                if self.actions.pop(name, None) is None:
                    self.problem(f"{name} unregistered without a registration")
        elif command == "actions/force":
            text = data["query"]
            self.forces["asked"] += 1
            if missing := set(data["action_names"]) - self.actions.keys():
                self.problem(f"asked for {missing}, which she does not have")
            if self.force and self.actions.keys() & set(self.force[0]) - {"pod_stand_by"}:
                self.forces["replaced"] += 1
            self.force = data["action_names"], now + self.rng.uniform(1.5, 5)
            if self.rng.random() < 0.03:
                self.force = data["action_names"], float("inf")
                self.forces["left open"] += 1
        elif command == "action/result":
            text = data["message"]
            if self.awaited.pop(data["id"], None) is None:
                self.problem(f"a result for {data['id']}, which she did not ask for")
        if command in ("context", "speech/started"):
            for line in [line for line in self.heard if line in text]:
                self.problem(f"told twice: {line!r}")
            for line in [line for line in self.unheard if line in text]:
                self.heard.append(line)
                if (late := now - self.unheard.pop(line)) > LATE_SECONDS:
                    self.problem(f"heard after {late:.0f} s: {line!r}")
        self.log.append((command, len(text), self.fighting))

    def act(self, targets: list[str]) -> dict | None:
        """Her next message, if it is time for one."""
        now = self.clock()
        if self.force and now >= self.force[1]:
            names = [name for name in self.force[0] if name in self.actions]
            self.force = None
            self.forces["answered" if names else "withdrawn"] += 1
            if names:
                return self.action(self.rng.choice(names), targets)
        if now < self.next_act or not self.actions:
            return None
        self.next_act = now + self.rng.expovariate(1 / (15 if self.fighting else 60))
        return self.action(self.rng.choice(sorted(self.actions)), targets)

    def action(self, name: str, targets: list[str]) -> dict:
        fields = self.actions[name].get("schema", {}).get("properties", {})
        args = {
            key: self.rng.choice(spec["enum"]) if "enum" in spec
            else self.rng.random() < 0.7 if spec["type"] == "boolean"
            else self.rng.choice([*RULES, *targets])
            for key, spec in fields.items()
        }
        identifier = f"act-{next(self.ids)}"
        data = {"id": identifier, "name": name, "data": json.dumps(args)}
        if self.rng.random() < 0.05:
            data.update(self.rng.choice([
                {"name": "pod_dance"}, {"data": "{"}, {"data": '{"target": 7}'}, {"data": "[]"},
                {"name": None}, {"data": '{"target": "the big one over there"}'},
            ]))
        self.awaited[identifier] = name
        return {"command": "action", "data": data}


class AdapterGateway(Gateway):
    """The gateway's state without a socket. Controls go straight to the simulated game."""

    def __init__(self, stream: "Stream"):
        super().__init__(clock=stream.clock)
        self.stream = stream

    async def send(self, control) -> None:
        self.stream.game.apply(control)


class Stream:
    def __init__(self, seed: int, drop_every: float):
        self.now = 1000.0
        self.rng = random.Random(seed)
        self.game = simulator.Simulator()
        self.gateway = AdapterGateway(self)
        self.drop_every = drop_every
        self.session = NeuroSession(
            self.gateway, "unused", human="Vedal", keep_save_data=True, clock=self.clock
        )
        self.neuro = Neuro(self.rng, self.clock)
        self.lines = count(1)
        self.dialogue: deque[Dialogue] = deque(maxlen=32)
        self.said: dict[str, float] = {}  # when each line was on screen first
        self.notices = {"pickups": deque(maxlen=16), "quests": deque(maxlen=8)}
        self.newest: dict[str, list[Notice]] = {}
        self.outages = self.fight_ticks = 0
        self.scenes = Counter()
        self.places = count(1)
        self.place = ""
        self.player = "2B"
        self.carried = {"location": "City Ruins", "objective": "Reach the camp."}
        self.stock = RecoveryItems(small=9, medium=5, large=2, full=0)
        self.menus = self.connections = 0
        self.following = self.play()
        self.neuro_back = self.adapter_back = self.joined = 0.0
        self.pending: dict[str, tuple[int, float]] = {}
        self.longest: Counter[str] = Counter()  # how long a request of each kind was open
        self.largest: dict[str, int] = {}
        self.step_ms: list[float] = []

    def clock(self) -> float:
        return self.now

    monotonic = clock  # it stands in for the module `time` in the simulator

    # The game --------------------------------------------------------------

    def play(self) -> Iterator[Scene]:
        """What the human plays, for as long as it is asked."""
        self.load()
        yield Still("loading", 8)
        while True:
            kind = self.rng.choices(
                ["mob", "explore", "pause", "cutscene", "boss", "choice", "taunt", "pods",
                 "fishing", "flight", "hacking", "death", "chapter"],
                [30, 30, 10, 6, 4, 6, 3, 5, 2, 2, 4, 3, 2],
            )[0]
            self.scenes[kind] += 1
            if kind == "explore":
                yield Explore(self.rng)
            elif kind == "pause":
                yield Still(self.rng.choice(["paused", "menu"]), self.rng.uniform(3, 90))
            elif kind in ("cutscene", "hacking"):
                yield Still(kind, self.rng.uniform(15, 90))
            elif kind == "flight":
                yield Flight()
            elif kind == "death":
                yield LostFight()
                self.load()
                yield Still("loading", 12)
            elif kind == "chapter":
                self.player = self.rng.choice(["2B", "9S", "A2"])
                self.carried["location"] = self.rng.choice(PLACES)
                self.load()
                yield Still("loading", 25)
            else:
                yield SCENES[kind]()

    def load(self) -> None:
        self.place = f"0x{next(self.places):x}00"
        self.stock = RecoveryItems(small=9, medium=5, large=2, full=0)

    def begin(self, scene: Scene) -> None:
        """Hand the next scene what the last one left, and names of its own."""
        game = self.game
        if scene.fields["mode"] != "loading":
            scene.fields.update(self.carried, recovery_by_size=self.stock,
                                recovery_items=sum(self.stock.model_dump().values()))
        if hasattr(scene, "menu"):
            scene.menu = self.menus
        if isinstance(scene, Mob):
            for enemy in scene.enemies:
                enemy.name = self.rng.choice(KINDS)
        for enemy in [*scene.enemies, *filter(None, [getattr(scene, "boss", None)])]:
            enemy.id = f"e-{self.rng.randrange(0x1000000, 0x2000000):x}"
        game.scene = scene
        game.enemies = scene.enemies
        game.damage_remainder.clear()
        game.taunted.clear()
        game.dialogue = []
        if scene.fields["mode"] in PLAY_MODES:
            game.equip(scene.loadout)
        self.heard = 0

    def connect(self) -> None:
        """As the simulator does for each connection of the adapter."""
        game, self.connections = self.game, self.connections + 1
        game.session = f"game-{self.connections}"
        game.seq = game.last_program = game.last_switch = game.last_revision = 0
        game.last_destruct = game.last_taunt = game.last_heal = game.last_screen = 0
        game.countdown = game.exploded = game.charging = game.flashing_since = None
        game.feedback, game.scan, game.command = PodFeedback(), SimulatedScan(), None
        while self.dialogue and self.now - self.said[self.dialogue[0].id] > 10:
            self.dialogue.popleft()
        self.gateway.writer = object()
        self.gateway.connected_at = self.joined = self.now
        self.neuro.heard.clear()  # the lines of the last ten seconds come again

    def say(self, window: str, line: Dialogue) -> None:
        line = line.model_copy(update={"id": f"{window}-{next(self.lines)}"})
        self.said[line.id] = self.now
        self.dialogue.append(line)
        if len(self.said) > 200:
            self.said.pop(next(iter(self.said)))

    def advance(self) -> None:
        """One tick of the game."""
        game, scene = self.game, self.game.scene
        if scene is None or scene.done:
            if scene is not None and scene.fields["mode"] in PLAY_MODES:
                self.carried = {key: scene.fields[key] for key in self.carried}
                self.stock = scene.fields["recovery_by_size"]
                self.menus = max(self.menus, getattr(scene, "menu", 0))
            self.begin(next(self.following))
            scene = game.scene
        game.step(TICK, self.now)
        scene.advance()
        game.mode = scene.fields["mode"]
        if game.mode in PLAY_MODES:
            game.equip(scene.loadout)
        for line in scene.dialogue[self.heard:]:
            self.say("cho" if line.choice else "npc", line)
        self.heard = len(scene.dialogue)
        chance = {"cutscene": 0.03, "loading": 0, "paused": 0, "menu": 0}.get(game.mode, 0.006)
        if self.rng.random() < chance:
            words = self.rng.choices(WORDS, k=self.rng.randint(2, 14))
            text = f"{' '.join(words)} {next(self.lines)}."
            self.neuro.unheard[text] = self.now
            self.say("sub" if game.mode == "cutscene" else "say", Dialogue(
                id="new", speaker=self.rng.choice(["2B", "9S", "Pod 042"]), text=text))
        for kind in ("pickups", "quests"):
            # A scene puts its newest notice there. The adapter holds each for ten seconds.
            newest = scene.fields.get(kind)
            if newest and newest is not self.newest.get(kind):
                self.newest[kind] = newest
                self.notices[kind].append((self.now, newest[0].model_copy(
                    update={"id": f"{kind}-{next(self.lines)}"})))
            while self.notices[kind] and self.now - self.notices[kind][0][0] > 10:
                self.notices[kind].popleft()

    def snapshot(self):
        loading = self.game.mode == "loading"
        self.game.dialogue = list(self.dialogue)
        return self.game.snapshot().model_copy(update={
            "player": "" if loading else self.player,
            "scene": "" if loading else self.place,
            **{kind: [n for _, n in held] for kind, held in self.notices.items()},
        })

    # The two connections ----------------------------------------------------

    async def tick(self) -> None:
        self.now += TICK
        self.advance()
        await self.adapter()
        neuro, session = self.neuro, self.session
        if not session.connected:
            if self.now < self.neuro_back:
                return
            neuro.connected()
            self.socket = Socket(neuro)
            await session.greet(self.socket)
            self.joined = self.now
        elif self.rng.random() < TICK / self.drop_every:
            self.socket.broken = True  # noticed at the next message, as with a real socket
            self.neuro_back = self.now + self.rng.choice(AWAY_SECONDS)
        neuro.fighting = session.tracker.in_combat
        self.fight_ticks += neuro.fighting
        start = time.perf_counter()
        try:
            targets = [session.tracker.aliases.alias(e) for e in self.game.enemies[:4]]
            if not self.socket.broken and (
                message := neuro.act(targets)
            ):
                self.socket.frames.append(json.dumps(message))
            await session.receive(self.socket)
            await session.step(self.socket)
        except ConnectionError:
            await session.release()
            self.outages += 1
            return
        self.step_ms.append((time.perf_counter() - start) * 1000)
        self.check()

    async def adapter(self) -> None:
        if self.gateway.writer is None:
            if self.now >= self.adapter_back:
                self.connect()
        elif self.rng.random() < TICK / self.drop_every:
            self.gateway.writer = self.gateway.snapshot = None
            self.adapter_back = self.now + self.rng.choice(AWAY_SECONDS)
        if self.gateway.writer is not None:
            self.gateway.snapshot, self.gateway.received_at = self.snapshot(), self.now

    # Checks ------------------------------------------------------------------

    def check(self) -> None:
        now, neuro, session = self.now, self.neuro, self.session
        for line, since in neuro.speech.items():
            if now - since > LONGEST_MS / 1000 + 1:
                neuro.problem(f"{line} is still open after {now - since:.0f} s")
        if {a["name"]: a for a in session.registered} != neuro.actions:
            neuro.problem("she has other actions than the bridge thinks")
        for line, at in list(neuro.unheard.items()):
            if self.gateway.writer and now - at > LATE_SECONDS:
                del neuro.unheard[line]
                if at > self.joined:
                    neuro.problem(f"never heard: {line!r}")
        controller = session.controller
        open_now = {
            "program": controller.program_requested and controller.program_nonce,
            "switch": controller.switch_requested and controller.switch_nonce,
            "taunt": controller.taunt.requested and controller.taunt.nonce,
            "heal": controller.healing.request and controller.healing.request.nonce,
            "reel": controller.fishing.requested and controller.fishing.nonce,
            "self-destruct": controller.self_destruct.pending and controller.self_destruct.nonce,
        }
        for kind, nonce in open_now.items():
            if not nonce:
                self.pending.pop(kind, None)
            elif self.pending.get(kind, (0, 0))[0] != nonce:
                self.pending[kind] = nonce, now
            else:
                self.longest[kind] = max(self.longest[kind], now - self.pending[kind][1])


def sizes(thing, path: str = "", seen: set[int] | None = None) -> dict[str, int]:
    """The length of every collection the bridge holds, by the attribute it is in."""
    seen = set() if seen is None else seen
    if id(thing) in seen:
        return {}
    seen.add(id(thing))
    found = {}
    if isinstance(thing, dict | list | tuple | set | frozenset | deque):
        return {path: len(thing)}
    if type(thing).__module__.startswith("neur_automata") and hasattr(thing, "__dict__"):
        for name, value in vars(thing).items():
            found |= sizes(value, f"{path}.{name}".lstrip("."), seen)
    return found


async def play(hours: float, seed: int = 0, drop_every: float = 2400) -> Stream:
    """Each of the two connections drops once in `drop_every` seconds on average."""
    stream = Stream(seed, drop_every)
    real, simulator.time = simulator.time, stream
    try:
        for tick in range(round(hours * 3600 / TICK)):
            await stream.tick()
            if tick % 600 == 0:
                for name, size in sizes(stream.session).items():
                    stream.largest[name] = max(size, stream.largest.get(name, 0))
    finally:
        simulator.time = real
    stream.neuro.problems += [f"{name} grew to {size} entries"
                              for name, size in stream.largest.items() if size > MOST_ENTRIES]
    stream.neuro.problems += [f"{kind} was open for {seconds:.0f} s"
                              for kind, seconds in stream.longest.items()
                              if seconds > LONGEST_REQUEST]
    return stream


@pytest.mark.parametrize("seed", [0, 1])
async def test_nothing_goes_wrong_over_many_scenes_and_reconnects(seed):
    stream = await play(hours=0.15, seed=seed, drop_every=60)
    assert stream.outages and stream.connections > 1
    assert stream.neuro.problems == []


def report(stream: Stream, hours: float) -> None:
    neuro, tenth = stream.neuro, len(stream.step_ms) // 10
    print("scenes", dict(stream.scenes))
    print("Neuro's connection dropped", stream.outages, "times, the adapter connected",
          stream.connections, "times")
    print("forced questions", dict(neuro.forces))
    print("longest open request in seconds", {k: round(v, 1) for k, v in stream.longest.items()})
    fight = stream.fight_ticks * TICK / 60
    for name, fighting, minutes in ("fights", True, fight), ("elsewhere", False,
                                                             hours * 60 - fight):
        told = [size for command, size, was in neuro.log
                if was == fighting and command in ("context", "speech/started")]
        print(f"{name}: {minutes:.0f} min, {len(told) / minutes:.1f} messages and "
              f"{sum(told) / minutes:.0f} characters a minute")
    print("step in ms: median", *(round(statistics.median(part), 2) for part in (
        stream.step_ms[:tenth], stream.step_ms[-tenth:])), "in the first and last tenth, longest",
        round(max(stream.step_ms)))
    print("largest collections", dict(Counter(stream.largest).most_common(8)))
    print("problems:", len(neuro.problems), *neuro.problems, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Play a stream on a clock of its own")
    parser.add_argument("--hours", type=float, default=8)
    parser.add_argument("--seed", type=int, default=0)
    options = parser.parse_args()
    report(asyncio.run(play(options.hours, options.seed)), options.hours)
