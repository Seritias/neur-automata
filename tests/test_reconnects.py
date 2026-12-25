"""Lines, fights and both connections at random. `Bridge` has the clock, so minutes take no time."""

import random
from collections import deque

import pytest
from helpers import Bridge, enemy, line

# In seconds. The adapter brings along lines of 10 s, and a gap under 10 s keeps them.
LATE = 21


async def play(seed, minutes=9):
    """What does not add up in the lines she hears."""
    rng, bridge, problems = random.Random(seed), Bridge(human="Vedal"), []
    lines, said, told = deque(maxlen=32), {}, set()
    session, fight, joined, read = 1, False, 0.0, 0
    game_back = neuro_back = None  # when the connection that is gone returns
    for tick in range(1, minutes * 120):
        now = tick / 2
        if rng.random() < 0.08:
            text = f"Line {tick}."
            lines.append(line(f"say-{tick}", text))
            said[text] = now
        fight ^= rng.random() < 0.025
        if game_back is None and rng.random() < 1 / 120:
            game_back = now + rng.choice((1, 5, 40, 120))
        elif game_back is not None and now >= game_back:
            game_back, session, joined = None, session + 1, now
            bridge.gateway.connected_at = now
            lines = deque((x for x in lines if now - said[x.text] <= 10), maxlen=32)
            told.clear()
        if neuro_back is None and rng.random() < 1 / 120:
            neuro_back = now + rng.choice((1, 5, 40, 120))
            await bridge.session.release()
        if neuro_back is not None:
            if now < neuro_back:
                continue
            bridge.now, neuro_back, joined, read = now, None, now, 0
            await bridge.reconnect()
            told.clear()
        await bridge.step(now, *lines, gone=game_back is not None, session=f"game-{session}",
                          enemies=[enemy("a")] if fight else [])
        for m in bridge.socket.messages[read:]:
            if m["command"] not in ("context", "speech/started"):
                continue
            heard = m["data"].get("message") or m["data"]["text"]
            for text in [t for t in said if t in heard]:
                if text in told:
                    problems.append(f"{now}: twice {text}")
                if now - said[text] > LATE:
                    problems.append(f"{now}: {text} after {now - said[text]} s")
                told.add(text)
        read = len(bridge.socket.messages)
        if game_back is None:
            problems += [f"{now}: never {t}" for t, at in said.items()
                         if at > joined and now - at == LATE and t not in told]
    return problems


@pytest.mark.parametrize("seed", range(20))
async def test_lines_reach_her_once_and_in_time_over_many_reconnects(seed):
    assert await play(seed) == []
