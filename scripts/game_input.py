"""Send a bounded held key to the focused NieR XWayland window for authorized testing."""

import argparse
import ctypes as c
import ctypes.util
import json
import os
import shutil
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "keys",
        nargs="*",
        choices=[
            "w",
            "a",
            "s",
            "d",
            "e",
            "q",
            "r",
            "f",
            "space",
            "Shift_L",
            "Alt_L",
            "Return",
            "Escape",
            "Left",
            "Right",
            "Up",
            "Down",
            "F8",
            "Tab",
            "1",
        ],
    )
    parser.add_argument("--seconds", type=float, default=0.15)
    parser.add_argument("--backend", choices=["physical", "xtest"], default="physical")
    parser.add_argument("--look", nargs=2, type=int, metavar=("DX", "DY"))
    parser.add_argument("--click", choices=["left", "right", "middle"])
    args = parser.parse_args()
    if args.look and any(abs(v) > 2000 for v in args.look):
        parser.error("Mouse deltas must be within 2000 pixels")
    if not 0.05 <= args.seconds <= 10:
        parser.error("Duration must be between 0.05 and 10 seconds")
    # XWayland can retain its last X11 focus while a Wayland app is active.
    # Check the compositor, and activate only the already-running game.
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        windows = json.loads(subprocess.check_output(["hyprctl", "clients", "-j"]))
        matches = [
            w
            for w in windows
            if w.get("title") == "NieR:Automata" and w.get("class") == "steam_app_524220"
        ]
        if len(matches) != 1:
            parser.error("Expected exactly one existing NieR game window")
        target = matches[0]
        active = json.loads(subprocess.check_output(["hyprctl", "activewindow", "-j"]))
        if active.get("address") != target["address"]:
            focus_result = subprocess.run(
                ["hyprctl", "dispatch", "focuswindow", "address:" + target["address"]],
                capture_output=True,
            )
            if focus_result.returncode:
                # Hyprland's Lua configuration uses dispatcher expressions.
                address = hex(int(target["address"], 16))
                subprocess.run(
                    ["hyprctl", "dispatch", f'hl.dsp.focus({{window="address:{address}"}})'],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
            time.sleep(0.1)
        active = json.loads(subprocess.check_output(["hyprctl", "activewindow", "-j"]))
        if active.get("address") != target["address"]:
            parser.error("NieR did not receive compositor focus")
    x = c.CDLL(ctypes.util.find_library("X11"))

    x.XOpenDisplay.argtypes = [c.c_char_p]
    x.XOpenDisplay.restype = c.c_void_p
    x.XGetInputFocus.argtypes = [c.c_void_p, c.POINTER(c.c_ulong), c.POINTER(c.c_int)]
    x.XFetchName.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(c.c_char_p)]
    x.XFree.argtypes = [c.c_void_p]
    x.XCloseDisplay.argtypes = [c.c_void_p]
    display = x.XOpenDisplay(None)
    if not display:
        parser.error("Cannot open XWayland display")
    xt = None
    if args.backend == "xtest":
        xt = c.CDLL(ctypes.util.find_library("Xtst"))
        x.XStringToKeysym.argtypes = [c.c_char_p]
        x.XStringToKeysym.restype = c.c_ulong
        x.XKeysymToKeycode.argtypes = [c.c_void_p, c.c_ulong]
        x.XKeysymToKeycode.restype = c.c_uint
        x.XFlush.argtypes = [c.c_void_p]
        xt.XTestFakeKeyEvent.argtypes = [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]
    held = []
    try:
        focus, revert = c.c_ulong(), c.c_int()
        x.XGetInputFocus(display, c.byref(focus), c.byref(revert))
        name = c.c_char_p()
        x.XFetchName(display, focus.value, c.byref(name))
        title = name.value.decode(errors="replace") if name.value else ""
        if name:
            x.XFree(name)
        if title != "NieR:Automata":
            parser.error(f"Refusing input: focused window is {title!r}")
        if args.look:
            subprocess.run(["ydotool", "mousemove", "--", *map(str, args.look)], check=True)
        if args.click:
            button = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}[args.click]
            subprocess.run(["ydotool", "click", button], check=True)
        codes = dict(
            w=17,
            a=30,
            s=31,
            d=32,
            e=18,
            q=16,
            r=19,
            f=33,
            space=57,
            Shift_L=42,
            Alt_L=56,
            Return=28,
            Escape=1,
            Left=105,
            Right=106,
            Up=103,
            Down=108,
            F8=66,
            Tab=15,
        )
        codes["1"] = 2
        for key in args.keys:
            code = (
                x.XKeysymToKeycode(display, x.XStringToKeysym(key.encode())) if xt else codes[key]
            )
            held.append(code)
            if xt:
                xt.XTestFakeKeyEvent(display, code, 1, 0)
                x.XFlush(display)
            else:
                subprocess.run(["ydotool", "key", "-d", "0", f"{code}:1"], check=True)
        time.sleep(args.seconds)
    finally:
        for code in reversed(held):
            if xt:
                xt.XTestFakeKeyEvent(display, code, 0, 0)
                x.XFlush(display)
            else:
                subprocess.run(["ydotool", "key", "-d", "0", f"{code}:0"], check=True)
        x.XCloseDisplay(display)


if __name__ == "__main__":
    main()
