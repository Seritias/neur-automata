"""What Neuro hears about a program after it has fired."""

import time

import pytest
from helpers import Bridge, enemy

from neur_automata.models import Control, Kill, PodFeedback, PodState
from neur_automata.simulator import Simulator

FIRED = PodFeedback(program_nonce=1, program_status="activated")


async def launched(*enemies, program="Laser", charge=0, reached=0, start=33, **fields):
    """A bridge `start` - 2 seconds into a fight, in which her program has just gone off."""
    bridge = Bridge(human="Vedal")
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


async def test_a_hit_is_told_once_with_the_hp_around_it():
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 0.5, hurt(BIPED, 4100, by=""), STUBBY)  # the sword
    await then(bridge, 0.1, hurt(BIPED, 1150), STUBBY)
    await then(bridge, 20, hurt(BIPED, 900, by=""), STUBBY)
    assert told(bridge) == [
        "Laser hit Medium Biped [medium-biped-1]: 4100 to 1150 HP. Ready again in 11 s."
    ]


async def test_an_old_hit_record_is_not_a_new_hit():
    marked = hurt(BIPED, 4200)
    bridge = await launched(marked)
    await then(bridge, 10, marked)
    assert told(bridge) == [
        "The Laser took no HP from Medium Biped [medium-biped-1]. Ready again in 11 s."
    ]


async def test_what_a_program_destroys_is_credited_to_it_everywhere():
    bridge = await launched(BIPED, STUBBY)
    kill = [Kill(id="b", by="neuro", program="Laser")]
    await then(bridge, 0.5, BIPED, STUBBY)
    await then(bridge, 5, hurt(BIPED, 1150), kills=kill)
    assert told(bridge) == [
        "Laser destroyed Small Stubby and hit Medium Biped [medium-biped-1]: 4200 to 1150 HP. "
        "Ready again in 11 s."
    ]
    status = (await bridge.act("pod_status"))["message"]
    assert "Recently: Your Laser destroyed Small Stubby." in status
    await then(bridge, 15, kills=[*kill, Kill(id="a", by="neuro")])
    end, silent = bridge.sent()[-1]
    assert "s. Your Laser destroyed Small Stubby. Your Pod destroyed Medium Biped. 2B" in end
    assert not silent  # the fight was a long one


async def test_without_a_hit_record_the_line_does_not_say_whose_hits_they_were():
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 5, hurt(BIPED, 3500, by=""), hurt(STUBBY, 100, by=""))
    assert told(bridge) == [
        "Medium Biped [medium-biped-1] lost 700 HP while the Laser fired: 4200 to 3500 HP. "
        "Ready again in 11 s."
    ]


async def test_a_laser_that_lands_late_is_told_when_the_gun_hit_first():
    bridge = await launched(BIPED)
    await then(bridge, 1.8, hurt(BIPED, 4100, by=""))
    await then(bridge, 5, hurt(BIPED, 1150))
    assert told(bridge) == [
        "Laser hit Medium Biped [medium-biped-1]: 4100 to 1150 HP. Ready again in 11 s."
    ]


async def test_only_the_hits_of_the_program_are_added_up():
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 0.3, hurt(BIPED, 4000), STUBBY)
    await then(bridge, 0.3, hurt(BIPED, 1200, by=""), STUBBY)  # the sword
    await then(bridge, 5, hurt(BIPED, 1000), STUBBY)
    assert told(bridge) == [
        "Laser hit Medium Biped [medium-biped-1] for 400 HP. Ready again in 11 s."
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
        "Ready again in 11 s."
    ]


@pytest.mark.parametrize("gap", [0, 0.2])
async def test_a_new_machine_with_the_handle_of_a_dead_one_is_not_the_one_she_hit(gap):
    """The game gives handles out again, also between two snapshots."""
    newcomer = enemy("a", name="Goliath Tank", hp=9000, max_hp=9000)
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 0.4, hurt(BIPED, 3500, by=""), STUBBY)
    if gap:
        await then(bridge, gap, STUBBY)
    await then(bridge, 5, newcomer, STUBBY)
    [line] = [text for text in told(bridge) if "Laser" in text]
    assert "Medium Biped lost 700 HP while the Laser fired: 4200 to 3500 HP." in line

    bridge = await launched(BIPED, STUBBY, program="Bomb")
    await then(bridge, 0.4, hurt(BIPED, 3500, by="Bomb"), STUBBY)
    if gap:
        await then(bridge, gap, STUBBY)
    await then(bridge, 0.4, newcomer, STUBBY)
    await then(bridge, 5, hurt(newcomer, 8800, by="Bomb"), STUBBY)
    [line] = [text for text in told(bridge) if "Bomb" in text]
    assert "Bomb hit Medium Biped: 4200 to 3500 HP, Goliath Tank [" in line
    assert "]: 9000 to 8800 HP." in line


MOOSE = enemy("m", name="Moose", kind="wildlife", hp=71, max_hp=2862)


@pytest.mark.parametrize("target, kills", [
    (BIPED, [Kill(id="a", by="human")]),
    (MOOSE, []),  # the game keeps no record of an animal, so it counts as destroyed later
])
async def test_a_target_destroyed_in_the_lasers_time_is_told_without_saying_who_did_it(
        target, kills):
    bridge = await launched(target, STUBBY)
    await then(bridge, 0.6, target, STUBBY)
    await then(bridge, 5, STUBBY, kills=kills)
    [line] = [text for text in told(bridge) if "Laser" in text]
    assert line.startswith(f"{target.name}") and (
        "was destroyed while the Laser fired. Ready again in 11 s.") in line


async def test_a_target_destroyed_after_the_lasers_time_is_not_told_as_its_work():
    bridge = await launched(BIPED, STUBBY)
    await then(bridge, 2, BIPED, STUBBY)
    await then(bridge, 5, STUBBY, kills=[Kill(id="a", by="human")])
    assert not any("destroyed while" in text for text in told(bridge))


async def losing(target, *losses):
    """The lines when a target loses these HP, one each snapshot, without a hit on record."""
    bridge = await launched(target)
    await then(bridge, 0.5, target)
    hp = target.hp
    for loss in losses:
        hp -= loss
        await then(bridge, 0.1, hurt(target, hp, by=""))
    await then(bridge, 8, hurt(target, hp, by=""))
    return [text for text in told(bridge) if "Laser" in text]


@pytest.mark.parametrize("losses", [(), (15, 15, 23)])  # the second are the gun's
async def test_a_laser_that_missed_is_told_as_a_miss(losses):
    assert await losing(BIPED, *losses) == [
        "The Laser did not hit Medium Biped [medium-biped-1]. Ready again in 11 s."
    ]


@pytest.mark.parametrize("losses", [
    (396,), (15, 396, 23),  # another hit replaced the record of the Laser's
    (118, 396, 118),  # the same among sword hits
])
async def test_a_loss_that_can_be_the_lasers_is_not_told_as_a_miss(losses):
    [line] = await losing(BIPED, *losses)
    assert f"lost {sum(losses)} HP while the Laser fired" in line


async def test_nothing_is_said_about_a_miss_on_an_animal():
    moose = MOOSE.model_copy(update={"hp": 2862})
    assert await losing(moose) == [
        "The Laser took no HP from Moose [moose-1]. Ready again in 11 s."]
    [line] = await losing(moose, 15, 15)
    assert "lost 30 HP while the Laser fired" in line


@pytest.mark.parametrize("program", ["Laser", "Bomb"])
async def test_a_hit_without_damage_is_told_beside_the_others(program):
    bridge = await launched(BIPED, STUBBY, program=program)
    await then(bridge, 5, hurt(BIPED, 4200, by=program), hurt(STUBBY, 100, by=program))
    assert told(bridge) == [
        f"{program} hit Small Stubby [small-stubby-1]: 400 to 100 HP, "
        "Medium Biped [medium-biped-1] for no damage. Ready again in 11 s."
    ]


async def test_a_pause_does_not_make_the_laser_a_miss():
    bridge = await launched(BIPED)
    await then(bridge, 10, BIPED, mode="paused")
    await then(bridge, 0.5, BIPED)
    await then(bridge, 5, hurt(BIPED, 1150))
    assert [text for text in told(bridge) if "Laser" in text] == [
        "Laser hit Medium Biped [medium-biped-1]: 4200 to 1150 HP. Ready again in 11 s."
    ]


async def test_other_programs_say_only_what_the_snapshots_show():
    crowd = [enemy(f"e{i}", name=f"Kind {i}", hp=900, max_hp=900) for i in range(5)]
    bridge = await launched(*crowd, program="Bomb")
    await then(bridge, 0.5, *(hurt(row, 600, by="Bomb") for row in crowd))
    await then(bridge, 5, *(hurt(row, 300, by="Bomb") for row in crowd))
    assert told(bridge) == [
        "Bomb hit Kind 0 [kind-0-1]: 900 to 300 HP, Kind 1 [kind-1-1]: 900 to 300 HP, "
        "Kind 2 [kind-2-1]: 900 to 300 HP, 2 more. Ready again in 11 s."
    ]
    # The hostile lost HP, and nothing says that the shield or the bombs did it.
    for program in ("P Shield", "Slow", "Bomb"):
        bridge = await launched(BIPED, program=program)
        await then(bridge, 10, hurt(BIPED, 3000, by=""), player_hp=900)
        assert told(bridge) == []


async def test_repair_tells_the_hp_it_gave_back():
    bridge = await launched(BIPED, program="Repair", player_hp=600, recovery_items=3)
    bridge.fields["player_hp"] = 800
    await then(bridge, 5, BIPED)
    assert told(bridge) == [
        "2B got 200 HP back while Repair ran and has 800/1000 HP. Ready again in 11 s."
    ]
    bridge = await launched(BIPED, program="Repair", player_hp=600, recovery_items=3)
    bridge.fields.update(player_hp=1000, recovery_items=2)  # the human used an item
    await then(bridge, 0.5, BIPED)
    bridge.fields.update(recovery_items=3)  # and picked one up
    await then(bridge, 5, BIPED)
    assert told(bridge) == []


@pytest.mark.parametrize("program, reached, line", [
    ("P Shield", 1, "P Shield (charge level 1) fired."),
    ("Laser", 2, "Laser (charge level 2) hit Medium Biped [medium-biped-1]: 4200 to 1150 HP."),
])
async def test_a_charge_she_asked_for_is_told_with_the_level_it_reached(program, reached, line):
    bridge = await launched(BIPED, program=program, charge=2, reached=reached)
    await then(bridge, 5, hurt(BIPED, 1150, by="Laser"))
    assert told(bridge) == [f"{line} Ready again in 11 s."]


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
        "Laser hit Medium Biped [medium-biped-1]: 4200 to 1150 HP. Ready again in 11 s.",
        "More hostiles: Small Biped.",
    ]
    assert len(texts) == 3 and texts[2].startswith("Fight over")


async def test_a_hit_that_took_nothing_is_not_credited_with_what_someone_else_did():
    bridge = await launched(BIPED)
    await then(bridge, 0.5, hurt(BIPED, 4200))
    await then(bridge, 12, hurt(BIPED, 4170, by=""))
    [line] = told(bridge)
    assert line.startswith("Laser hit Medium Biped [medium-biped-1] for no damage.")


@pytest.mark.parametrize("rows", [
    # The game names the Laser one snapshot after the HP is gone.
    [hurt(BIPED, 1150, by=""), hurt(BIPED, 1150)],
    # The record is from a Laser before this one.
    [hurt(BIPED, 4200), hurt(BIPED, 1150, by="")],
])
async def test_only_a_new_hit_record_shows_that_the_laser_took_no_hp(rows):
    bridge = await launched(rows[0] if rows[0].hp == 4200 else BIPED)
    await then(bridge, 0.1, rows[0])
    await then(bridge, 12, rows[1])
    [line] = told(bridge)
    assert "4200 to 1150 HP" in line


@pytest.mark.parametrize("change", [dict(scene="player-2"), dict(player_hp=0, mode="dead")])
async def test_a_load_or_a_death_drops_the_outcome(change):
    bridge = await launched(BIPED)
    await then(bridge, 1, hurt(BIPED, 1150))
    bridge.fields.update(change)
    await then(bridge, 10, hurt(BIPED, 1150))
    assert not any("Laser hit" in text for text, _ in bridge.sent())


def test_the_simulator_marks_what_a_program_hit_and_destroyed():
    simulator = Simulator(scene="mob")
    simulator.start_scene()
    simulator.enemies[1].hp = 100
    seen = []
    for tick in range(4):
        snapshot = simulator.snapshot()
        target = "mob-1" if tick < 2 else "mob-2"
        simulator.ready_at["A"] = 0.0
        simulator.apply(Control(
            session=snapshot.session, based_on_seq=snapshot.seq, revision=1, takeover=True,
            target=target, program_nonce=1 if tick < 2 else 2, program_pod="A", program="Laser",
        ))
        simulator.step(0.1, time.monotonic())
        simulator.advance_scene()
        seen.append({e.id: e.program_hit for e in simulator.snapshot().enemies if e.program_hit})
    # The second request comes from the same Pod, with its cooldown over.
    assert seen == [{"mob-1": "Laser"}, {}, {}, {}]
    assert [(k.id, k.by, k.program) for k in simulator.snapshot().kills] == [
        ("mob-2", "neuro", "Laser")]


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
