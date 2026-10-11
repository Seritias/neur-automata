from dataclasses import dataclass

from .controller import Controller, targets
from .models import Enemy, Snapshot

RANGE_METERS = 80
MAX_ROWS = 7
STATE_LIMITS = {True: 5, False: 1, None: 1}


@dataclass(frozen=True)
class EncounterCounts:
    aggressive: int
    passive: int
    unknown: int


def _nearby(enemies: list[Enemy]) -> list[Enemy]:
    return [enemy for enemy in enemies if enemy.hp > 0 and enemy.distance <= RANGE_METERS]


def counts(snapshot: Snapshot) -> EncounterCounts:
    reported = getattr(snapshot, "nearby_counts", None)
    if reported is not None:
        return EncounterCounts(
            aggressive=reported.aggressive,
            passive=reported.passive,
            unknown=reported.unknown,
        )
    nearby = _nearby(snapshot.enemies)
    return EncounterCounts(
        aggressive=sum(enemy.hostile is True for enemy in nearby),
        passive=sum(enemy.hostile is False for enemy in nearby),
        unknown=sum(enemy.hostile is None for enemy in nearby),
    )


def shortlist(snapshot: Snapshot, controller: Controller) -> list[Enemy]:
    nearby = _nearby(snapshot.enemies)
    by_id = {enemy.id: enemy for enemy in nearby}
    selected: list[Enemy] = []
    state_counts = {True: 0, False: 0, None: 0}

    def add(enemy: Enemy | None, *, pinned: bool = False) -> None:
        if enemy is None or enemy.id in {row.id for row in selected}:
            return
        state = enemy.hostile
        if len(selected) >= MAX_ROWS:
            return
        if not pinned and state_counts[state] >= STATE_LIMITS[state]:
            return
        selected.append(enemy)
        state_counts[state] += 1

    add(by_id.get(controller.order.focus), pinned=True)
    add(by_id.get(controller.choose_target(snapshot)), pinned=True)
    add(by_id.get(snapshot.human_target), pinned=True)

    strategy = controller.order.strategy
    eligible = targets(snapshot)
    targetable_ids = {enemy.id for enemy in eligible}
    if eligible:
        add(
            min(
                eligible,
                key=lambda enemy: (
                    enemy.hp,
                    enemy.attacking_player is not True,
                    enemy.distance,
                    enemy.id,
                ),
            ),
            pinned=True,
        )
        add(min(eligible, key=lambda enemy: (enemy.distance, enemy.id)), pinned=True)

    def rank(enemy: Enemy):
        distance = enemy.distance, enemy.id
        unavailable = enemy.id not in targetable_ids
        if strategy == "protect":
            return unavailable, enemy.attacking_player is not True, *distance
        if strategy == "weakest":
            return unavailable, enemy.hp, enemy.attacking_player is not True, *distance
        return unavailable, *distance

    for enemy in sorted((row for row in nearby if row.hostile is True), key=rank):
        add(enemy)
    for state in (False, None):
        for enemy in sorted(
            (row for row in nearby if row.hostile is state),
            key=lambda row: (row.distance, row.id),
        ):
            add(enemy)
    return selected


def target_ids_in_rows(
    snapshot: Snapshot, rows: list[Enemy], *, provoke: bool = False
) -> list[str]:
    disclosed = {enemy.id for enemy in rows}
    return sorted(
        enemy.id
        for enemy in targets(snapshot, provoke=provoke)
        if enemy.id in disclosed
    )
