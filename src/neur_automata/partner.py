"""The combat style of the partner android while Neuro sets it."""

from .models import STANCES, Snapshot
from .neuro_text import phrase, phrases
from .world import PLAY_MODES, StanceEnded, scope_of

# How long the partner can be out of the snapshot in play before it counts as gone.
GONE_SECONDS = 2.0


class PartnerStance:
    """Neuro's combat style for the partner, on top of the one in the game's settings.

    The adapter gives hers to the partner's AI and leaves the setting alone, so the
    setting is always the human's. Hers lasts through pauses and loads. It ends when
    the setting changes in play and when the partner leaves.
    """

    def __init__(self, human: str):
        self.human = human
        # The partner whose style can be set, or None without one.
        self.partner: str | None = None
        self.stance: str | None = None
        self.setting: str | None = None
        self.scope: tuple[str, str] | None = None
        self.missing_since: float | None = None

    def observe(self, snapshot: Snapshot, now: float) -> list[StanceEnded]:
        scope = scope_of(snapshot)
        if scope != self.scope or snapshot.mode == "loading":
            # Another save can hold another setting, which nobody changed just now.
            self.scope = scope
            self.setting = None
        if snapshot.mode not in PLAY_MODES:
            # A menu shows settings that can still change, a cutscene can hide the partner.
            self.missing_since = None
            return []
        mate = snapshot.partner
        if mate is None or mate.stance_setting is None:
            if self.missing_since is None:
                self.missing_since = now
            if self.partner is None or now - self.missing_since < GONE_SECONDS:
                return []
            return self._partner(None)
        self.missing_since = None
        ended = self._partner(mate.name) if mate.name != self.partner else []
        changed = self.setting is not None and mate.stance_setting != self.setting
        self.setting = mate.stance_setting
        if changed and self.stance is not None:
            self.stance = None
            ended.append(StanceEnded(mate.name, self.setting))
        return ended

    def _partner(self, name: str | None) -> list[StanceEnded]:
        """Another partner, or none: a style she set was for the one before."""
        left, self.partner = self.partner, name
        if left is None or self.stance is None:
            return []
        self.stance = None
        return [StanceEnded(left)]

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
        self.stance = stance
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
                "additionalProperties": False,
            },
        }

    def shown(self, snapshot: Snapshot) -> str:
        """The style in the partner's line of the status, or nothing when it is unknown."""
        stance = self.stance or (snapshot.partner and snapshot.partner.stance_setting)
        return phrase("status.partner_stance", stance=stance) if stance else ""
