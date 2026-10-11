"""A virtual Xbox 360 pad for NieR testing, driven through a FIFO (needs `pip install evdev`).

NieR's gamepad layout reaches inputs whose keyboard binding is unknown, such as
lock-on (LT = ABS_Z 255) and 9S's hack (Y). Start it before the game so Proton sees it.

Commands (one per line written to /tmp/pad.fifo):
  press BTN_Y 1.5        hold a button for N seconds
  down BTN_A / up BTN_A  press or release a button
  set ABS_Z 255          set an axis and leave it there (LT held)
  axis ABS_RX 30000 0.2  hold an axis value for N seconds, then centre it
  quit
"""

import os
import time

from evdev import AbsInfo, UInput
from evdev import ecodes as e

FIFO = "/tmp/pad.fifo"
STICK = AbsInfo(0, -32768, 32767, 16, 128, 0)
TRIGGER = AbsInfo(0, 0, 255, 0, 0, 0)
HAT = AbsInfo(0, -1, 1, 0, 0, 0)
caps = {
    e.EV_KEY: [e.BTN_A, e.BTN_B, e.BTN_X, e.BTN_Y, e.BTN_TL, e.BTN_TR, e.BTN_SELECT,
               e.BTN_START, e.BTN_MODE, e.BTN_THUMBL, e.BTN_THUMBR],
    e.EV_ABS: [(e.ABS_X, STICK), (e.ABS_Y, STICK), (e.ABS_RX, STICK), (e.ABS_RY, STICK),
               (e.ABS_Z, TRIGGER), (e.ABS_RZ, TRIGGER), (e.ABS_HAT0X, HAT), (e.ABS_HAT0Y, HAT)],
}
pad = UInput(caps, name="Microsoft X-Box 360 pad", vendor=0x045E, product=0x028E,
             version=0x110, bustype=e.BUS_USB)


def send(kind: int, code: int, value: int) -> None:
    pad.write(kind, code, value)
    pad.syn()


if not os.path.exists(FIFO):
    os.mkfifo(FIFO)
print("pad ready", pad.device, flush=True)
try:
    while True:
        with open(FIFO, encoding="utf-8") as commands:
            for line in commands:
                parts = line.split()
                if not parts:
                    continue
                if parts[0] == "quit":
                    raise SystemExit
                code = getattr(e, parts[1]) if len(parts) > 1 else None
                if parts[0] == "press":
                    send(e.EV_KEY, code, 1)
                    time.sleep(min(float(parts[2]), 10))
                    send(e.EV_KEY, code, 0)
                elif parts[0] in ("down", "up"):
                    send(e.EV_KEY, code, int(parts[0] == "down"))
                elif parts[0] == "set":
                    send(e.EV_ABS, code, int(parts[2]))
                elif parts[0] == "axis":
                    send(e.EV_ABS, code, int(parts[2]))
                    time.sleep(min(float(parts[3]), 10))
                    send(e.EV_ABS, code, 0)
                print("done", line.strip(), flush=True)
finally:
    pad.close()
