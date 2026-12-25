"""What a recording says about the use of `pod_heal`."""

from .world import PLAY_MODES, SELF_DESTRUCT_ACTIONS

LOW = 0.25  # of the android's maximum HP


class HealReview:
    """Follows the snapshots of a recording in their order.

    It lists her uses, the times under 25% HP and the deaths with the items in stock.
    A self-destruct leaves the android on 1 HP and berserk mode drains A2's; those times
    are marked, because no enemy caused them.
    """

    def __init__(self) -> None:
        self.uses: list[dict] = []
        self.low: list[dict] = []
        self.deaths: list[dict] = []
        # Recovery items that left the stock without a use of hers.
        self.other_items = 0
        self._answered: tuple | None = None
        self._stock: tuple | None = None  # (scene, items) of the last snapshot
        self._unseen_uses = 0  # hers that the stock does not show yet
        self._stretch: dict | None = None
        self._dead = False
        self._self_destruct = False  # whether that is what took the HP
        self._playing = False
        self._last_t = 0.0

    def snapshot(self, data: dict, stamp: dict, t: float) -> None:
        used = self._used(data, stamp, t)
        mode, hp, most = (data.get(key) for key in ("mode", "player_hp", "player_max_hp"))
        playing = mode in PLAY_MODES
        # A pause or a cutscene is no time in danger.
        played = t - self._last_t if playing and self._playing else 0.0
        self._playing, self._last_t = playing, t
        if mode == "loading":
            # Another save can follow, with other items and HP.
            self._stock = None
            self._end_stretch("loading")
            return
        self._items(data, used)
        dead = mode == "dead" or (self._playing and hp == 0)
        if dead and not self._dead:
            self.deaths.append({**stamp, "t": t, "items_in_stock": self._total(data)})
            self._end_stretch("death")
        if dead or self._playing:
            self._dead = dead
        if self._playing and not dead and hp is not None and most:
            self._danger(data, hp, most, used, played, stamp, t)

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
        if self._stock is None or self._stock[0] != scene:
            self._unseen_uses = 0
        else:
            # A snapshot can carry the answer to her use and still the stock before it.
            self._unseen_uses += used
            gone = max(0, self._stock[1] - total)
            hers = min(gone, self._unseen_uses)
            self._unseen_uses -= hers
            self.other_items += gone - hers
        self._stock = scene, total

    def _danger(
        self, data: dict, hp, most, used: bool, played: float, stamp: dict, t: float
    ) -> None:
        low = hp < LOW * most
        if data.get("player_action") in SELF_DESTRUCT_ACTIONS or data.get("berserk"):
            self._self_destruct = True
        elif not low:
            self._self_destruct = False
        if self._stretch is None:
            if low:
                self._stretch = {**stamp, "t": t, "max_hp": most, "lowest_hp": hp, "seconds": 0.0,
                                 "her_items": int(used),
                                 "self_destruct": self._self_destruct}
                self.low.append(self._stretch)
            return
        self._stretch["seconds"] = round(self._stretch["seconds"] + played, 2)
        self._stretch["her_items"] += used
        if low:
            self._stretch["lowest_hp"] = min(self._stretch["lowest_hp"], hp)
        else:
            self._end_stretch("her item" if used else "recovered")

    def _end_stretch(self, how: str) -> None:
        if self._stretch is not None:
            self._stretch["ended"] = how
            self._stretch = None

    def result(self) -> dict:
        return {
            "uses": self.uses, "under_25_percent": self.low, "deaths": self.deaths,
            "items_not_used_by_her": self.other_items,
        }
