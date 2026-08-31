#!/usr/bin/env python3
"""Print the config name of whatever key you press, to pick a push-to-talk key.

Usage (Linux, needs the `input` group):

    sg input -c ".venv/bin/python tools/keyprobe.py"

Hold a key for a second and read the name it prints. Then put that name in
~/.config/turbo-whisper/config.json, e.g. "hotkey": ["ctrl_r"].

A key that prints nothing (a keyboard `Fn` key, or a macro key handled by the
keyboard firmware) cannot be used: the system never sees it.
"""

import selectors
import sys
import time

try:
    import evdev
    from evdev import ecodes as e
except ImportError:
    sys.exit("evdev is missing. Install it: pip install evdev")

# evdev key name -> name to write in config.json
CONFIG_NAMES = {
    "KEY_LEFTCTRL": "ctrl_l",
    "KEY_RIGHTCTRL": "ctrl_r",
    "KEY_LEFTALT": "alt_l",
    "KEY_RIGHTALT": "alt_r",
    "KEY_LEFTSHIFT": "shift_l",
    "KEY_RIGHTSHIFT": "shift_r",
    "KEY_LEFTMETA": "super_l",
    "KEY_RIGHTMETA": "super_r",
    "KEY_COMPOSE": "menu",
    "KEY_CAPSLOCK": "capslock",
    "KEY_SPACE": "space",
    "KEY_TAB": "tab",
    "KEY_ENTER": "enter",
    "KEY_ESC": "esc",
    "KEY_PAUSE": "pause",
    "KEY_SCROLLLOCK": "scrolllock",
    "KEY_INSERT": "insert",
    "KEY_DELETE": "delete",
    "KEY_HOME": "home",
    "KEY_END": "end",
}
for _i in range(1, 25):
    CONFIG_NAMES[f"KEY_F{_i}"] = f"f{_i}"


def config_name(key_name: str) -> str:
    if key_name in CONFIG_NAMES:
        return CONFIG_NAMES[key_name]
    if key_name.startswith("KEY_") and len(key_name) == 5:
        return key_name[4].lower()  # single letter/digit
    return "(not usable as a hotkey)"


def main(seconds: float = 30.0) -> int:
    selector = selectors.DefaultSelector()
    devices = []
    for path in evdev.list_devices():
        try:
            device = evdev.InputDevice(path)
        except OSError:
            continue
        caps = set(device.capabilities().get(e.EV_KEY, []))
        # Real keyboards only, and never our own virtual one.
        if e.KEY_ESC in caps and "turbo-whisper" not in (device.name or "").lower():
            selector.register(device, selectors.EVENT_READ)
            devices.append(device)
        else:
            device.close()

    if not devices:
        return int(
            print(
                "No readable keyboard found. Add yourself to the input group:\n"
                "  sudo usermod -aG input $USER   (then log out and back in)"
            )
            or 1
        )

    print(f"Listening on: {', '.join(d.name for d in devices)}")
    print(f"Press the key you want to use ({int(seconds)} s). Ctrl+C to stop.\n")

    held: dict = {}
    end = time.time() + seconds
    try:
        while time.time() < end:
            for key, _ in selector.select(timeout=0.5):
                try:
                    for event in key.fileobj.read():
                        if event.type != e.EV_KEY or event.value == 2:
                            continue
                        name = e.KEY.get(event.code, str(event.code))
                        if isinstance(name, list):
                            name = name[0]
                        if event.value == 1:
                            held[(key.fileobj.path, name)] = time.time()
                        else:
                            started = held.pop((key.fileobj.path, name), None)
                            ms = int((time.time() - started) * 1000) if started else -1
                            print(
                                f'  "hotkey": ["{config_name(name)}"]'
                                f"   <- {name}, held {ms} ms, {key.fileobj.name}"
                            )
                except OSError:
                    pass
    except KeyboardInterrupt:
        pass
    finally:
        for device in devices:
            device.close()
        selector.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 30.0))
