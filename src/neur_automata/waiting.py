"""When a program or a recovery item that Neuro asks for waits instead of being refused."""

# A request with no more than this left of its cooldown is accepted, and carried out once
# the cooldown is over.
WAIT_SECONDS = 10.0
# How long that may then take, for example because the android lies on the ground.
WAIT_GRACE_SECONDS = 5.0
# What she asks for in one of these is carried out when play goes on.
HELD_MODES = ("paused", "menu", "cutscene", "hacking")
