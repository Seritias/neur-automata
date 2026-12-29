"""The combat style of the partner android while Neuro sets it."""

from .models import STANCES, Snapshot
from .neuro_text import phrase, phrases
from .world import PLAY_MODES, StanceEnded, partner_of, scope_of

# How long the partner can be out of the snapshot in play before it counts as gone.
GONE_SECONDS = 2.0
# Where hers applies. The partner fights on while 9S steers a machine.
STANCE_MODES = ("world", "controlling")


class PartnerStance:
    """Neuro's combat style for the partner, on top of the one in the game's settings.

    The adapter gives hers to the partner's AI and leaves the setting alone, so the
    setting is always the human's. Hers lasts through pauses and loads. It ends when
    the human chooses one in the game and when the partner leaves.
    """

    def __init__(self, human: str):
        self.human = human
        # The partner whose style can be set, or None without one.
        self.partner: str | None = None
        self.player = ""  # the android at whose side that partner was
        self.stance: str | None = None
        # The setting in play, and the last one seen outside play since then.
        self.setting: str | None = None
        self.outside: str | None = None
        self.scope: tuple[str, str] | None = None
        self.missing_since: float | None = None
        # The styles the human picked when talking to the partner, by session and line. The
        # snapshots go on listing a line for a while.
        self.picks: set[tuple[str, str]] = set()

    def observe(self, snapshot: Snapshot, now: float) -> list[StanceEnded]:
        scope = scope_of(snapshot)
        ended = []
        mate = partner_of(snapshot)
        if snapshot.player == "A2":  # a story change, no news about the partner of before
            self.partner = self.stance = None
        picked = {(snapshot.session, line.id): line.text for line in snapshot.dialogue
                  if line.choice and line.text in STANCES}
        new = [stance for pick, stance in picked.items() if pick not in self.picks]
        self.picks.update(picked)
        if new:
            # Known from here on, so that play does not end one that she sets after the pick.
            self.setting = new[-1]
            if self.stance is not None:
                # A pick of what the setting is already changes nothing there, and still
                # replaces hers.
                self.stance = None
                ended.append(StanceEnded(self.partner, new[-1]))
        if scope != self.scope or snapshot.mode == "loading":
            # A change made before the load counts. After it, another save can hold
            # another setting, which nobody changed just now.
            ended += self._setting(self.outside)
            self.scope = scope
            self.setting = self.outside = None
        elif snapshot.mode not in PLAY_MODES and mate and mate.stance_setting:
            self.outside = mate.stance_setting
        if snapshot.mode not in PLAY_MODES:
            # A menu shows settings that can still change, a cutscene can hide the partner.
            self.missing_since = None
            return ended
        if mate is None or mate.stance_setting is None:
            if self.missing_since is None:
                self.missing_since = now
            if self.partner is None or now - self.missing_since < GONE_SECONDS:
                return ended
            return ended + self._partner(None, snapshot)
        self.missing_since = None
        if mate.name != self.partner:
            ended += self._partner(mate.name, snapshot)
        self.player = snapshot.player
        ended += self._setting(mate.stance_setting)
        self.setting, self.outside = mate.stance_setting, None
        return ended

    def _setting(self, new: str | None) -> list[StanceEnded]:
        """The setting as last seen: when it was changed, that choice replaces hers."""
        if None in (new, self.setting, self.stance) or new == self.setting:
            return []
        self.stance = None
        return [StanceEnded(self.partner, new)]

    def _partner(self, name: str | None, snapshot: Snapshot) -> list[StanceEnded]:
        """Another partner, or none: a style she set was for the one before."""
        left, self.partner = self.partner, name
        if left is None or self.stance is None:
            return []
        self.stance = None
        mate = partner_of(snapshot)
        gone = snapshot.player == self.player and (mate is None or mate.name != left)
        return [StanceEnded(left, left=gone)]

    def set(self, args: dict, snapshot: Snapshot, suspended: str | None) -> tuple[bool, str]:
        """Carry out partner_stance. `suspended` is why nothing of hers acts right now."""
        if self.partner is None:
            return False, phrase(
                "results.partner_stance.no_partner",
                player=snapshot.player or phrase("names.player"),
            )
        wanted = args.get("stance")
        named = {stance.lower(): stance for stance in STANCES}
        stance = named.get(wanted.strip().lower()) if isinstance(wanted, str) else None
        if set(args) != {"stance"} or stance is None:
            choices = phrase("results.partner_stance.separator").join(STANCES)
            return False, phrase("results.partner_stance.invalid", stances=choices)
        mate = partner_of(snapshot)
        setting = mate and mate.stance_setting
        current = self.stance or setting or self.outside or self.setting
        self.stance = stance
        if stance == current:
            return True, phrase("results.partner_stance.already", partner=self.partner,
                                stance=stance)
        if suspended is None and snapshot.mode == "flight":
            suspended = phrase("results.partner_stance.in_flight",
                               player=snapshot.player or phrase("names.player"))
        if suspended:
            return True, phrase("results.partner_stance.later", partner=self.partner,
                                stance=stance, reason=suspended)
        return True, phrases("results.partner_stance.effect", partner=self.partner)[stance]

    def action(self) -> dict | None:
        """partner_stance, while there is a partner."""
        if self.partner is None:
            return None
        return {
            "name": "partner_stance",
            "description": phrase(
                "actions.partner_stance", partner=self.partner, human=self.human
            ),
            "schema": {
                "type": "object",
                "properties": {"stance": {"type": "string", "enum": list(STANCES)}},
                "required": ["stance"],
            },
        }

    def shown(self, snapshot: Snapshot) -> str:
        """The style in the partner's line of the status. Nothing when it is unknown, and in a
        flight unit, where hers does not apply."""
        if snapshot.mode == "flight":
            return ""
        mate = partner_of(snapshot)
        stance = self.stance or (mate and mate.stance_setting)
        return phrase("status.partner_stance", stance=stance) if stance else ""
