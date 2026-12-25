"""What a recording says about the cooldown of `pod_heal`."""

from .healing import COOLDOWN_SECONDS
from .world import PLAY_MODES

LOW = 0.25  # of the android's maximum HP


class HealReview:
    """Follows the snapshots and actions of a recording in their order.

    It answers one question: when the android was in danger, was `pod_heal` cooling
    down? So it lists her uses, the requests refused during the cooldown, the times
    under 25% HP and the deaths, each with the seconds that were left of the cooldown.
    """

    def __init__(self) -> None:
        self.uses: list[dict] = []
        self.refused: list[dict] = []
        self.low: list[dict] = []
        self.deaths: list[dict] = []
        # Recovery items that left the stock without a use of hers.
        self.other_items = 0
        self._answered: tuple | None = None
        self._stock: tuple | None = None
        self._stretch: dict | None = None
        self._dead = False
        self._hp: tuple = (None, None)

    def _left(self, t: float) -> float:
        """Seconds left of the cooldown."""
        last = self.uses[-1]["t"] if self.uses else None
        return 0.0 if last is None else round(max(0.0, last + COOLDOWN_SECONDS - t), 1)

    def action(self, data: dict, stamp: dict, t: float) -> None:
        if data.get("name") == "pod_heal" and not data.get("success") and self._left(t):
            hp, most = self._hp
            self.refused.append({**stamp, "hp": hp, "max_hp": most, "cooldown_left": self._left(t)})

    def snapshot(self, data: dict, stamp: dict, t: float) -> None:
        used = self._used(data, stamp, t)
        self._items(data, used)
        hp, most = data.get("player_hp"), data.get("player_max_hp")
        dead = data.get("mode") == "dead" or hp == 0
        if dead and not self._dead:
            self.deaths.append({**stamp, "cooldown_left": self._left(t),
                                "items_in_stock": self._total(data)})
        if dead or data.get("mode") in PLAY_MODES:
            self._danger(hp, most, dead, used, stamp, t)
            self._dead, self._hp = dead, (hp, most)

    def _used(self, data: dict, stamp: dict, t: float) -> bool:
        feedback = data.get("pod_feedback") or {}
        answer = (data.get("session"), feedback.get("heal_nonce"))
        if feedback.get("heal_status") != "activated" or answer == self._answered:
            return False
        self._answered = answer
        self.uses.append({
            **stamp, "t": t,
            "hp_before": feedback.get("heal_hp_before"), "hp_after": feedback.get("heal_hp_after"),
            "max_hp": data.get("player_max_hp"), "left_of_that_size": feedback.get("heal_left"),
            "seconds_since_last": round(t - self.uses[-1]["t"], 1) if self.uses else None,
        })
        return True

    @staticmethod
    def _total(data: dict) -> int | None:
        stock = data.get("recovery_by_size")
        return sum(stock.values()) if stock else None

    def _items(self, data: dict, used: bool) -> None:
        total = self._total(data)
        if total is None:
            return
        scene = (data.get("session"), data.get("scene"))
        if self._stock and self._stock[0] == scene:
            self.other_items += max(0, self._stock[1] - total - used)
        self._stock = scene, total

    def _danger(self, hp, most, dead: bool, used: bool, stamp: dict, t: float) -> None:
        low = bool(most) and hp is not None and hp < LOW * most
        if self._stretch is None:
            if low and not dead:
                self._stretch = {**stamp, "t": t, "max_hp": most, "lowest_hp": hp,
                                 "cooldown_left": self._left(t), "her_items": int(used)}
                self.low.append(self._stretch)
            return
        self._stretch["seconds"] = round(t - self._stretch["t"], 1)
        self._stretch["her_items"] += used
        if low and not dead:
            self._stretch["lowest_hp"] = min(self._stretch["lowest_hp"], hp)
            return
        self._stretch["ended"] = "death" if dead else "her item" if used else "recovered"
        self._stretch = None

    def result(self) -> dict:
        return {
            "cooldown_seconds": COOLDOWN_SECONDS, "uses": self.uses,
            "refused_while_cooling": self.refused, "under_25_percent": self.low,
            "deaths": self.deaths, "items_not_used_by_her": self.other_items,
        }
