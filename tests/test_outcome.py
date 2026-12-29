"""What Neuro hears about a program after it has fired."""

import pytest
from helpers import Bridge, enemy

from neur_automata.models import Kill, PodFeedback, PodState

FIRED = PodFeedback(program_nonce=1, program_status="activated")


async def launched(*enemies, program="Laser", charge=0, reached=0, start=33, kit=True,
                   **fields):
    """A bridge `start` - 2 seconds into a fight, in which her program has just gone off."""
    bridge = Bridge(human="Vedal", program_kit=kit)
    pods = [
        PodState(pod=name, program=carried, cooldown_left=0.0, ready=True)
        for name, carried in (("A", program), ("B", "Scanner"), ("C", "Decoy"))
    ]
    bridge.fields = {"pod": "A", "pods": pods, "program_name": program,
                     "program_aimed": program == "Laser", **fields}
    await bridge.step(0, **bridge.fields)
    for tick in range(2, start):
        await bridge.step(tick, enemies=list(enemies), **bridge.fields)
    result = await bridge.act("pod_program", {"program": program, "charge": charge})
    assert result["success"]
    bridge.fields["pods"] = [pods[0].model_copy(update={"cooldown_left": 10.5, "ready": False}),
                             *pods[1:]]
    bridge.fields["pod_feedback"] = FIRED.model_copy(update={"program_charge": reached})
    bridge.now, bridge.start = start, len(bridge.sent())
    await bridge.step(start, enemies=list(enemies), **bridge.fields)
    return bridge


async def then(bridge, seconds, *enemies, **fields):
    """These enemies for so long, in snapshots a tenth of a second apart."""
    first = bridge.now
    for tick in range(1, round(seconds * 10) + 1):
        await bridge.step(first + tick / 10, enemies=list(enemies), **{**bridge.fields, **fields})


def told(bridge) -> list[str]:
    return [text for text, _ in bridge.sent(bridge.start)]


def invited(bridge) -> list[str]:
    """What she may react to."""
    return [text for text, silent in bridge.sent(bridge.start) if not silent]


def hurt(row, hp, by="Laser"):
    return row.model_copy(update={"hp": hp, "program_hit": by})


BIPED = enemy("a", name="Medium Biped", hp=4200, max_hp=4900)
STUBBY = enemy("b", distance=12.0)


async def test_an_old_hit_record_is_not_a_new_hit():
    marked = hurt(BIPED, 4200)
    bridge = await launched(marked)
    await then(bridge, 10, marked)
    assert told(bridge) == [
        "The Laser took no HP from Medium Biped [medium-biped-1]. Ready again now."
    ]


async def test_a_record_that_the_launch_brings_back_is_not_a_new_hit():
    # The adapter stops giving the record of a Blade after some seconds, until the next Blade.
    bridge = await launched(BIPED, program="Blade")
    await then(bridge, 5, hurt(BIPED, 4200, by="Blade"))
    assert told(bridge) == []


async def test_what_a_hammer_did_is_told_as_soon_as_it_is_over():
    bridge = await launched(BIPED, STUBBY, program="Hammer")
    await then(bridge, 0.8, BIPED, STUBBY)
    await then(bridge, 0.9, hurt(BIPED, 3500, by="Hammer"), STUBBY)
    assert told(bridge) == [
        "Hammer hit Medium Biped [medium-biped-1]: 4200 to 3500 HP. Ready again now."
    ]


@pytest.mark.parametrize("others, hit, later", [
    (True, True, []),
    (True, False, ["Ready again: Pod A."]),  # no result has said when
    (False, True, ["Ready again: Pod A."]),  # for a moment no Pod could fire
])
async def test_ready_again_is_left_out_when_she_knew_and_had_another_pod(others, hit, later):
    bridge = await launched(BIPED, program="Laser" if hit else "Blade")
    foe = hurt(BIPED, 1150) if hit else BIPED
    await then(bridge, 5, foe)
    seen = told(bridge)
    assert [text.endswith("Ready again now.") for text in seen] == [True] * hit
    a, b, c = bridge.fields["pods"]
    if not others:
        busy = {"cooldown_left": 2.0, "ready": False}
        await then(bridge, 1, foe, pods=[a, *(row.model_copy(update=busy) for row in (b, c))])
    await then(bridge, 5, foe)
    back = [a.model_copy(update={"cooldown_left": 0.0, "ready": True}), b, c]
    await then(bridge, 10, foe, pods=back)
    assert [text for text in told(bridge)[len(seen):] if "Pod A" in text] == later


@pytest.mark.parametrize("program, charge, last", [("Bomb", 0, 6.3), ("Laser", 2, 2.0)])
async def test_every_hit_of_a_program_that_goes_on_is_in_its_line(program, charge, last):
    bridge = await launched(BIPED, STUBBY, program=program, charge=charge, reached=charge)
    await then(bridge, 0.8, hurt(BIPED, 4200, by=program), STUBBY)
    await then(bridge, last - 0.9, hurt(BIPED, 3500, by=program), STUBBY)
    await then(bridge, 3, hurt(BIPED, 3300, by=program), STUBBY)
    [line] = [text for text in told(bridge) if program in text]
    assert "hit Medium Biped [medium-biped-1]: 4200 to 3300 HP." in line


async def test_a_bomb_is_told_though_the_game_goes_on_with_another_android():
    bridge = await launched(BIPED, program="Bomb")
    await then(bridge, 4, hurt(BIPED, 3500, by="Bomb"))
    await then(bridge, 5, hurt(BIPED, 3500, by="Bomb"), player="A2")
    [line] = [text for text in told(bridge) if "Bomb" in text]
    assert "Bomb hit Medium Biped [medium-biped-1]: 4200 to 3500 HP." in line


async def test_mirage_is_told_by_the_hp_it_took_and_not_by_a_record_alone():
    bridge = await launched(BIPED, STUBBY, program="Mirage")
    await then(bridge, 0.3, BIPED, hurt(STUBBY, STUBBY.hp, by="Mirage"))  # hit just before it
    await then(bridge, 0.3, hurt(BIPED, 3900, by="Mirage"), hurt(STUBBY, STUBBY.hp, by="Mirage"))
    await then(bridge, 5, hurt(BIPED, 3600, by="Mirage"), STUBBY)
    assert told(bridge) == [
        "Mirage hit Medium Biped [medium-biped-1]: 4200 to 3600 HP. Ready again now."
    ]


@pytest.mark.parametrize("record", [[Kill(id="u", by="neuro", program="Mirage")], []])
async def test_a_first_strike_on_a_machine_that_noticed_nobody_is_told(record):
    unaware = enemy("u", name="Medium Biped", hp=2328, max_hp=2328, distance=2.0, hostile=None)
    bridge = await launched(unaware, program="Mirage")
    await then(bridge, 5, kills=record)
    # Without a record it may have walked off.
    assert told(bridge) == (
        ["Mirage destroyed Medium Biped. Ready again now."] if record else [])


async def test_a_boss_that_she_just_heard_of_is_not_told_again_with_the_end_of_the_fight():
    boss = BIPED.model_copy(update={"boss": True})
    bridge = await launched(boss, STUBBY)
    kills = [Kill(id=row.id, by="neuro", program="Laser") for row in (boss, STUBBY)]
    await then(bridge, 0.5, hurt(boss, 100), hurt(STUBBY, 1))
    await then(bridge, 15, kills=kills)
    [first, *_, last] = told(bridge)
    assert "destroyed" in first and "Medium Biped" in first
    assert last == (
        "Fight over after 32 s. Your Laser destroyed Small Stubby. 2B took no damage.")


async def test_without_a_hit_record_the_line_does_not_say_whose_hits_they_were():
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 5, hurt(BIPED, 3500, by=""), hurt(STUBBY, 100, by=""))
    assert told(bridge) == [
        "Medium Biped [medium-biped-1] lost 700 HP while the Laser fired: 4200 to 3500 HP. "
        "Ready again now."
    ]


async def test_a_loss_after_the_laser_is_not_told_as_its_time():
    bridge = await launched(BIPED)
    await then(bridge, 1.8, BIPED)
    await then(bridge, 5, hurt(BIPED, 1400, by=""))  # the sword
    assert not any("Laser" in text for text in told(bridge))
    bridge = await launched(BIPED)
    await then(bridge, 0.5, BIPED)
    await then(bridge, 1.3, hurt(BIPED, 3500, by=""))
    await then(bridge, 5, hurt(BIPED, 700, by=""))
    assert told(bridge) == [
        "Medium Biped [medium-biped-1] lost 700 HP while the Laser fired: 4200 to 3500 HP. "
        "Ready again now."
    ]


async def test_a_new_machine_with_the_handle_of_a_dead_one_is_not_the_one_she_hit():
    """The game gives handles out again, also between two snapshots."""
    newcomer = enemy("a", name="Goliath Tank", hp=9000, max_hp=9000)
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 0.4, hurt(BIPED, 3500, by=""), STUBBY)
    await then(bridge, 5, newcomer, STUBBY)
    [line] = [text for text in told(bridge) if "Laser" in text]
    assert "Medium Biped lost 700 HP while the Laser fired: 4200 to 3500 HP." in line

    bridge = await launched(BIPED, STUBBY, program="Bomb")
    await then(bridge, 0.4, hurt(BIPED, 3500, by="Bomb"), STUBBY)
    await then(bridge, 0.4, newcomer, STUBBY)
    await then(bridge, 7, hurt(newcomer, 8800, by="Bomb"), STUBBY)
    [line] = [text for text in told(bridge) if "Bomb" in text]
    assert "Bomb hit Medium Biped: 4200 to 3500 HP, Goliath Tank [" in line
    assert "]: 9000 to 8800 HP." in line


async def test_a_hit_without_damage_is_told_beside_the_others():
    program = "Laser"
    bridge = await launched(BIPED, STUBBY, program=program)
    await then(bridge, 0.4, BIPED, STUBBY)
    await then(bridge, 5, hurt(BIPED, 4200, by=program), hurt(STUBBY, 100, by=program))
    assert told(bridge) == [
        f"{program} hit Small Stubby [small-stubby-1]: 400 to 100 HP, "
        "Medium Biped [medium-biped-1] for no damage. Ready again now."
    ]


async def test_repair_tells_the_hp_it_gave_back():
    bridge = await launched(BIPED, program="Repair", player_hp=600, recovery_items=3)
    bridge.fields["player_hp"] = 800
    await then(bridge, 5, BIPED)
    assert told(bridge) == [
        "2B got 200 HP back while Repair ran and has 800/1000 HP. Ready again now."
    ]
    bridge = await launched(BIPED, program="Repair", player_hp=600, recovery_items=3)
    bridge.fields.update(player_hp=1000, recovery_items=2)  # the human used an item
    await then(bridge, 0.5, BIPED)
    bridge.fields.update(recovery_items=3)  # and picked one up
    await then(bridge, 5, BIPED)
    assert told(bridge) == []


async def test_a_charge_she_asked_for_is_told_with_the_level_it_reached():
    program = "Laser"
    reached = 2
    line = "Laser (charge level 2) hit Medium Biped [medium-biped-1]: 4200 to 1150 HP."
    bridge = await launched(BIPED, program=program, charge=2, reached=reached)
    await then(bridge, 5, hurt(BIPED, 1150, by="Laser"))
    assert told(bridge) == [f"{line} Ready again now."]


async def test_in_a_short_fight_the_outcome_is_told_at_once_and_alone():
    third = enemy("c", name="Small Biped")
    bridge = await launched(BIPED, STUBBY, start=4)
    await then(bridge, 0.5, BIPED, STUBBY, third)
    await then(bridge, 5, hurt(BIPED, 1150), STUBBY, third)
    dead = [Kill(id=name, by="human") for name in "abc"]
    await then(bridge, 15, kills=dead)
    texts = told(bridge)
    # The start went out before the launch.
    assert texts[:2] == [
        "Laser hit Medium Biped [medium-biped-1]: 4200 to 1150 HP. Ready again now.",
        "More hostiles: Small Biped.",
    ]
    assert len(texts) == 3 and texts[2].startswith("Fight over")


@pytest.mark.parametrize("kit, others, ready", [
    (True, 0.0, "Ready again now."),
    (True, 5.0, "Ready again in 5 s."),
    (False, 0.0, "Ready again in 11 s."),
])
async def test_the_result_says_when_a_pod_can_fire_that_program_again(kit, others, ready):
    bridge = await launched(BIPED, kit=kit)
    bridge.fields["pods"] = [bridge.fields["pods"][0], *(
        pod.model_copy(update={"cooldown_left": others, "ready": not others})
        for pod in bridge.fields["pods"][1:])]
    await then(bridge, 5, hurt(BIPED, 1150))
    assert told(bridge) == [f"Laser hit Medium Biped [medium-biped-1]: 4200 to 1150 HP. {ready}"]


async def test_what_a_program_destroys_or_does_not_touch_invites_a_reaction():
    usual = await launched(BIPED)
    await then(usual, 5, hurt(BIPED, 1150))
    assert told(usual) and invited(usual) == []
    unhurt = await launched(BIPED)
    await then(unhurt, 0.5, BIPED)
    await then(unhurt, 5, hurt(BIPED, 4200))
    assert len(invited(unhurt)) == 1 and "no damage" in invited(unhurt)[0]
    killed = await launched(BIPED, STUBBY)
    await then(killed, 5, BIPED, kills=[Kill(id="b", by="neuro", program="Laser")])
    assert len(invited(killed)) == 1 and "destroyed Small Stubby" in invited(killed)[0]
    shield = await launched(BIPED, program="P Shield", charge=1, reached=1)
    await then(shield, 5, BIPED)
    assert told(shield) and invited(shield) == []


@pytest.mark.parametrize("wire", ["pulled", "missed"])
async def test_a_wire_that_pulled_nobody_is_told(wire):
    bridge = await launched(BIPED, program="Wire", player="2B")
    feedback = bridge.fields["pod_feedback"].model_copy(update={"program_wire": wire})
    await then(bridge, 5, BIPED)  # the throw into the open lasts this long
    await then(bridge, 0.3, BIPED, pod_feedback=feedback)
    line = "The Wire did not pull 2B anywhere. Ready again now."
    assert told(bridge) == ([line] if wire == "missed" else [])


async def test_a_second_wire_says_nothing_about_the_first():
    bridge = await launched(BIPED, program="Wire", player="2B")
    first = bridge.fields["pod_feedback"]
    await then(bridge, 1, BIPED, pod_feedback=first.model_copy(update={"program_wire": "missed"}))
    bridge.fields["pods"][1] = PodState(pod="B", program="Wire", cooldown_left=0.0, ready=True)
    await then(bridge, 0.1, BIPED, pod_feedback=first.model_copy(update={"program_wire": "missed"}))
    assert (await bridge.act("pod_program", {"program": "Wire", "charge": 0}))["success"]
    second = first.model_copy(update={"program_nonce": 2})
    await then(bridge, 1, BIPED, pod_feedback=second)
    await then(bridge, 5, BIPED, pod_feedback=second.model_copy(update={"program_wire": "pulled"}))
    assert [text for text in told(bridge) if "Wire" in text] == [
        "The Wire did not pull 2B anywhere. Ready again now."]
