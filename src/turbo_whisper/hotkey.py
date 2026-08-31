"""Global hotkey handling with platform-specific backends."""

import os
import selectors
import sys
import threading
import time
from typing import Callable


def is_wayland() -> bool:
    """Check if running on Wayland.

    Note: We default to pynput (X11) because it works on Wayland via XWayland.
    The xdg-desktop-portal GlobalShortcuts is experimental and doesn't work
    reliably on all desktop environments (e.g., KDE Plasma).

    Set TURBO_WHISPER_USE_PORTAL=1 to try the portal backend.
    """
    if os.environ.get("TURBO_WHISPER_USE_PORTAL") == "1":
        return os.environ.get("XDG_SESSION_TYPE") == "wayland"
    return False  # Default to pynput (works via XWayland)


_DISPLAY_NAMES = {
    "ctrl": "Ctrl",
    "ctrl_l": "Left Ctrl",
    "ctrl_r": "Right Ctrl",
    "alt": "Alt",
    "alt_l": "Left Alt",
    "alt_r": "Right Alt",
    "altgr": "AltGr",
    "shift": "Shift",
    "shift_l": "Left Shift",
    "shift_r": "Right Shift",
    "super": "Super",
    "super_l": "Left Super",
    "super_r": "Right Super",
    "win": "Super",
    "cmd": "Cmd",
    "space": "Space",
    "tab": "Tab",
    "enter": "Enter",
    "esc": "Esc",
    "capslock": "Caps Lock",
    "backspace": "Backspace",
}


def format_hotkey(hotkey_combo: list[str]) -> str:
    """Human-readable hotkey label, e.g. ['ctrl_r'] -> 'Right Ctrl'."""
    parts = []
    for key in hotkey_combo:
        name = key.lower()
        parts.append(_DISPLAY_NAMES.get(name, name.upper() if len(name) == 1 else name.title()))
    return "+".join(parts)


def _format_hotkey_for_portal(hotkey_combo: list[str]) -> str:
    """Convert hotkey combo to portal format (e.g., 'CTRL+SHIFT+space')."""
    parts = []
    for key in hotkey_combo:
        key_lower = key.lower()
        if key_lower in ("ctrl", "ctrl_l", "ctrl_r"):
            parts.append("CTRL")
        elif key_lower in ("alt", "alt_l", "alt_r"):
            parts.append("ALT")
        elif key_lower in ("shift", "shift_l", "shift_r"):
            parts.append("SHIFT")
        elif key_lower in ("super", "cmd"):
            parts.append("SUPER")
        else:
            parts.append(key_lower)
    return "+".join(parts)


class PortalHotkeyManager:
    """Wayland hotkey manager using xdg-desktop-portal GlobalShortcuts."""

    def __init__(
        self,
        hotkey_combo: list[str],
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ):
        """Initialize portal hotkey manager."""
        # Import here to make dependencies optional
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib

        self.callback = on_press
        self.on_release = on_release
        self.hotkey_combo = hotkey_combo
        self.hotkey_str = _format_hotkey_for_portal(hotkey_combo)
        self._running = False
        self._loop = None
        self._thread = None
        self._session = None

        # D-Bus setup
        DBusGMainLoop(set_as_default=True)
        self._bus = dbus.SessionBus()
        self._portal = self._bus.get_object(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
        )

        self._GLib = GLib
        self._dbus = dbus

    def _on_activated(self, session_handle, shortcut_id, timestamp, options):
        """Handle shortcut activation (key down)."""
        if shortcut_id == "turbo-whisper-toggle":
            self.callback()

    def _on_deactivated(self, session_handle, shortcut_id, timestamp, options):
        """Handle shortcut deactivation (key up) - used by push-to-talk."""
        if shortcut_id == "turbo-whisper-toggle" and self.on_release is not None:
            self.on_release()

    def _on_session_created(self, response, results):
        """Handle session creation response."""
        if response != 0:
            print(f"Portal: Failed to create session (response={response})")
            return

        self._session = results.get("session_handle")
        if not self._session:
            print("Portal: No session handle in response")
            return

        print(f"Portal: Session created: {self._session}")

        # Register Activated signal on the session path (not desktop path)
        self._bus.add_signal_receiver(
            self._on_activated,
            signal_name="Activated",
            dbus_interface="org.freedesktop.portal.GlobalShortcuts",
            bus_name="org.freedesktop.portal.Desktop",
            path=self._session,
        )
        self._bus.add_signal_receiver(
            self._on_deactivated,
            signal_name="Deactivated",
            dbus_interface="org.freedesktop.portal.GlobalShortcuts",
            bus_name="org.freedesktop.portal.Desktop",
            path=self._session,
        )
        print(f"Portal: Listening for Activated/Deactivated on {self._session}")

        # Bind the shortcut
        shortcuts = [
            (
                "turbo-whisper-toggle",
                {
                    "description": self._dbus.String("Toggle Turbo Whisper recording"),
                    "preferred-trigger": self._dbus.String(self.hotkey_str),
                },
            ),
        ]

        try:
            self._portal.BindShortcuts(
                self._session,
                shortcuts,
                "",  # parent_window
                {},  # options
                dbus_interface="org.freedesktop.portal.GlobalShortcuts",
            )
            print(f"Portal: Bound shortcut with preferred trigger: {self.hotkey_str}")
        except Exception as e:
            print(f"Portal: Failed to bind shortcuts: {e}")

    def _run_loop(self):
        """Run GLib main loop in background thread."""
        self._loop = self._GLib.MainLoop()
        self._loop.run()

    def start(self) -> None:
        """Start listening for hotkeys via portal."""
        if self._running:
            return

        self._running = True

        # Register our app id with the host portal registry first.
        # GNOME's GlobalShortcuts portal refuses sessions from unsandboxed
        # apps that have not registered an app id ("An app id is required").
        try:
            self._portal.Register(
                "turbo-whisper",
                {},
                dbus_interface="org.freedesktop.host.portal.Registry",
            )
            print("Portal: Registered app id 'turbo-whisper'")
        except Exception as e:
            print(f"Portal: Registry.Register failed (continuing anyway): {e}")

        # Create session
        options = {
            "handle_token": self._dbus.String("turbo_whisper"),
            "session_handle_token": self._dbus.String("turbo_whisper_session"),
        }

        try:
            reply = self._portal.CreateSession(
                options, dbus_interface="org.freedesktop.portal.GlobalShortcuts"
            )

            # Listen for response
            self._bus.add_signal_receiver(
                self._on_session_created,
                signal_name="Response",
                dbus_interface="org.freedesktop.portal.Request",
                bus_name="org.freedesktop.portal.Desktop",
                path=reply,
            )

            print("Portal: Creating session...")

        except Exception as e:
            print(f"Portal: Failed to create session: {e}")
            self._running = False
            return

        # Start GLib main loop in background thread
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop listening for hotkeys."""
        self._running = False
        if self._loop:
            self._loop.quit()
            self._loop = None
        self._thread = None


# --- Push-to-talk: nombres de tecla -> códigos evdev -------------------------

_EVDEV_ALIASES: dict[str, tuple[str, ...]] = {
    "super": ("KEY_LEFTMETA", "KEY_RIGHTMETA"),
    "cmd": ("KEY_LEFTMETA", "KEY_RIGHTMETA"),
    "win": ("KEY_LEFTMETA", "KEY_RIGHTMETA"),
    "super_l": ("KEY_LEFTMETA",),
    "super_r": ("KEY_RIGHTMETA",),
    "ctrl": ("KEY_LEFTCTRL", "KEY_RIGHTCTRL"),
    "ctrl_l": ("KEY_LEFTCTRL",),
    "ctrl_r": ("KEY_RIGHTCTRL",),
    "alt": ("KEY_LEFTALT", "KEY_RIGHTALT"),
    "alt_l": ("KEY_LEFTALT",),
    "alt_r": ("KEY_RIGHTALT",),
    "altgr": ("KEY_RIGHTALT",),
    "shift": ("KEY_LEFTSHIFT", "KEY_RIGHTSHIFT"),
    "shift_l": ("KEY_LEFTSHIFT",),
    "shift_r": ("KEY_RIGHTSHIFT",),
    "space": ("KEY_SPACE",),
    "tab": ("KEY_TAB",),
    "enter": ("KEY_ENTER",),
    "esc": ("KEY_ESC",),
    "backspace": ("KEY_BACKSPACE",),
    "capslock": ("KEY_CAPSLOCK",),
    "insert": ("KEY_INSERT",),
    "delete": ("KEY_DELETE",),
    "home": ("KEY_HOME",),
    "end": ("KEY_END",),
    "pause": ("KEY_PAUSE",),
    "scrolllock": ("KEY_SCROLLLOCK",),
    "menu": ("KEY_COMPOSE",),
}
for _i in range(1, 25):
    _EVDEV_ALIASES[f"f{_i}"] = (f"KEY_F{_i}",)

class EvdevHotkeyManager:
    """Global hotkey via /dev/input, with press AND release callbacks.

    Reads the raw keyboard event devices, so it works the same on Wayland and
    X11 (pynput only sees XWayland windows, and the portal backend gives no
    reliable release event on every desktop). Needs read access to
    /dev/input/event* -- the user must be in the `input` group.
    """

    # Our own virtual keyboard (typer.py UInput): never listen to it, or the
    # injected keystrokes would look like hotkey presses.
    _OWN_DEVICE_HINT = "turbo-whisper"

    _RESCAN_SECONDS = 5.0

    def __init__(
        self,
        hotkey_combo: list[str],
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ):
        import evdev  # noqa: F401  (fail fast if the dependency is missing)
        from evdev import ecodes

        self._evdev = evdev
        self._ecodes = ecodes
        self.hotkey_combo = list(hotkey_combo)
        self.on_press = on_press
        self.on_release = on_release

        self._groups = self._parse_hotkey(hotkey_combo)
        if not self._groups:
            raise ValueError(f"Unsupported hotkey for evdev backend: {hotkey_combo}")

        self._pressed: set[int] = set()
        self._active = False
        self._running = False
        self._thread: threading.Thread | None = None

    def _parse_hotkey(self, combo: list[str]) -> list[frozenset[int]]:
        """Turn ['ctrl', 'shift', 'space'] into one code group per required key.

        A group holds the interchangeable variants of that key (left/right
        modifiers), so any of them satisfies the group.
        """
        ec = self._ecodes
        groups: list[frozenset[int]] = []
        for name in combo:
            key = name.lower()
            names = _EVDEV_ALIASES.get(key)
            if names is None and len(key) == 1:
                names = (f"KEY_{key.upper()}",)
            if names is None:
                print(f"Warning: unknown key '{name}' for evdev backend")
                return []
            codes = {getattr(ec, n) for n in names if hasattr(ec, n)}
            if not codes:
                print(f"Warning: no evdev code for key '{name}'")
                return []
            groups.append(frozenset(codes))
        return groups

    def _combo_satisfied(self) -> bool:
        return all(self._pressed & group for group in self._groups)

    def _wanted_codes(self) -> set[int]:
        codes: set[int] = set()
        for group in self._groups:
            codes |= group
        return codes

    def _is_candidate(self, device) -> bool:
        """Keep devices that can emit every key of the combo (and aren't ours)."""
        if self._OWN_DEVICE_HINT in (device.name or "").lower():
            return False
        try:
            caps = set(device.capabilities().get(self._ecodes.EV_KEY, []))
        except OSError:
            return False
        return all(caps & group for group in self._groups)

    def _rescan(self, selector, devices: dict) -> None:
        """Open newly plugged keyboards (wireless receivers appear late)."""
        try:
            paths = set(self._evdev.list_devices())
        except OSError:
            return

        for path in paths - set(devices):
            try:
                device = self._evdev.InputDevice(path)
            except (OSError, PermissionError):
                continue
            if not self._is_candidate(device):
                device.close()
                continue
            try:
                selector.register(device, selectors.EVENT_READ)
            except (KeyError, ValueError, OSError):
                device.close()
                continue
            devices[path] = device
            # Seed the state with keys already held down.
            try:
                self._pressed |= set(device.active_keys()) & self._wanted_codes()
            except OSError:
                pass

        for path in set(devices) - paths:
            self._drop(selector, devices, devices[path])

    def _drop(self, selector, devices: dict, device) -> None:
        devices.pop(device.path, None)
        try:
            selector.unregister(device)
        except (KeyError, ValueError):
            pass
        try:
            device.close()
        except OSError:
            pass
        # A vanished device can't send releases: forget its keys.
        if self._active and not devices:
            self._active = False
            self._fire(self.on_release)
        self._pressed.clear()

    def _fire(self, callback: Callable[[], None] | None) -> None:
        if callback is None:
            return
        try:
            callback()
        except Exception as e:  # never kill the reader thread
            print(f"Hotkey callback error: {e}")

    def _handle(self, event) -> None:
        ec = self._ecodes
        if event.type != ec.EV_KEY or event.value == 2:  # 2 = autorepeat
            return
        if event.code not in self._wanted_codes():
            # A key outside the combo was pressed: irrelevant for matching, but
            # it means the user is typing, not dictating.
            return
        if event.value == 1:
            self._pressed.add(event.code)
            if not self._active and self._combo_satisfied():
                self._active = True
                self._fire(self.on_press)
        else:
            self._pressed.discard(event.code)
            if self._active and not self._combo_satisfied():
                self._active = False
                self._fire(self.on_release)

    def _run(self) -> None:
        devices: dict[str, object] = {}
        selector = selectors.DefaultSelector()
        self._rescan(selector, devices)
        if not devices:
            print("evdev hotkeys: no readable keyboard found (is the user in the 'input' group?)")
        last_scan = time.monotonic()

        try:
            while self._running:
                for key, _ in selector.select(timeout=1.0):
                    device = key.fileobj
                    try:
                        for event in device.read():
                            self._handle(event)
                    except (OSError, BlockingIOError):
                        self._drop(selector, devices, device)

                now = time.monotonic()
                if now - last_scan > self._RESCAN_SECONDS:
                    last_scan = now
                    self._rescan(selector, devices)
        finally:
            for device in list(devices.values()):
                self._drop(selector, devices, device)
            selector.close()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        thread, self._thread = self._thread, None
        if thread:
            thread.join(timeout=2.0)

class HotkeyManager:
    """Manages global hotkey registration using pynput (X11/Windows/macOS)."""

    def __init__(
        self,
        hotkey_combo: list[str],
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ):
        """
        Initialize hotkey manager.

        Args:
            hotkey_combo: List of key names, e.g., ["alt", "space"]
            on_press: Called when the combo becomes complete
            on_release: Called when the combo is released (push-to-talk).
                When None, the manager behaves as a plain toggle.
        """
        # Import here to make dependency optional (only needed on non-Wayland)
        from pynput import keyboard

        self._keyboard = keyboard

        self.callback = on_press
        self.on_release = on_release
        self._combo_active = False
        self.hotkey_combo = self._parse_hotkey(hotkey_combo)
        self.hotkey_chars = self._get_char_keys(hotkey_combo)
        self.current_keys = set()
        self.current_chars = set()
        self.listener = None
        self._running = False
        self._last_trigger = 0
        self._debounce_ms = 300  # Prevent double triggers

    def _get_char_keys(self, combo: list[str]) -> set:
        """Extract single character keys from combo."""
        return {k.lower() for k in combo if len(k) == 1}

    def _parse_hotkey(self, combo: list[str]) -> set:
        """Parse hotkey string names to pynput keys."""
        kb = self._keyboard
        key_map = {
            "alt": kb.Key.alt,
            "alt_l": kb.Key.alt_l,
            "alt_r": kb.Key.alt_r,
            "ctrl": kb.Key.ctrl,
            "ctrl_l": kb.Key.ctrl_l,
            "ctrl_r": kb.Key.ctrl_r,
            "shift": kb.Key.shift,
            "shift_l": kb.Key.shift_l,
            "shift_r": kb.Key.shift_r,
            "cmd": kb.Key.cmd,
            "super": kb.Key.cmd,
            "space": kb.Key.space,
            "tab": kb.Key.tab,
            "enter": kb.Key.enter,
            "esc": kb.Key.esc,
            "backspace": kb.Key.backspace,
            "f1": kb.Key.f1,
            "f2": kb.Key.f2,
            "f3": kb.Key.f3,
            "f4": kb.Key.f4,
            "f5": kb.Key.f5,
            "f6": kb.Key.f6,
            "f7": kb.Key.f7,
            "f8": kb.Key.f8,
            "f9": kb.Key.f9,
            "f10": kb.Key.f10,
            "f11": kb.Key.f11,
            "f12": kb.Key.f12,
        }

        parsed = set()
        for key_name in combo:
            key_lower = key_name.lower()
            if key_lower in key_map:
                parsed.add(key_map[key_lower])
            elif len(key_lower) == 1:
                # Single character key
                parsed.add(kb.KeyCode.from_char(key_lower))
            else:
                print(f"Warning: Unknown key '{key_name}'")

        return parsed

    def _on_press(self, key) -> None:
        """Handle key press event."""
        kb = self._keyboard
        # Track character keys separately
        if hasattr(key, "char") and key.char:
            self.current_chars.add(key.char.lower())
        else:
            self.current_keys.add(key)

        # Check for alt variants
        if key in (kb.Key.alt_l, kb.Key.alt_r):
            self.current_keys.add(kb.Key.alt)
        if key in (kb.Key.ctrl_l, kb.Key.ctrl_r):
            self.current_keys.add(kb.Key.ctrl)
        if key in (kb.Key.shift_l, kb.Key.shift_r):
            self.current_keys.add(kb.Key.shift)

        # Check if hotkey combo is pressed (special keys + char keys)
        special_keys_match = self.hotkey_combo.issubset(self.current_keys)
        char_keys_match = self.hotkey_chars.issubset(self.current_chars)

        if special_keys_match and char_keys_match:
            if self.on_release is not None:
                # Push-to-talk: we need the real release event, so the key state
                # must stay intact (no clearing) and no debounce may hide it.
                if not self._combo_active:
                    self._combo_active = True
                    self.callback()
                return

            # Debounce to prevent double triggers
            now = time.time() * 1000
            if now - self._last_trigger > self._debounce_ms:
                self._last_trigger = now
                # Clear key state to ensure next press re-triggers
                # (release events may be lost when window is shown)
                self.current_keys.clear()
                self.current_chars.clear()
                self.callback()

    def _on_release(self, key) -> None:
        """Handle key release event."""
        kb = self._keyboard
        # Clear character keys
        if hasattr(key, "char") and key.char:
            self.current_chars.discard(key.char.lower())
        else:
            self.current_keys.discard(key)

        # Also remove generic versions
        if key in (kb.Key.alt_l, kb.Key.alt_r):
            self.current_keys.discard(kb.Key.alt)
        if key in (kb.Key.ctrl_l, kb.Key.ctrl_r):
            self.current_keys.discard(kb.Key.ctrl)
        if key in (kb.Key.shift_l, kb.Key.shift_r):
            self.current_keys.discard(kb.Key.shift)

        if self.on_release is not None and self._combo_active:
            still_held = self.hotkey_combo.issubset(
                self.current_keys
            ) and self.hotkey_chars.issubset(self.current_chars)
            if not still_held:
                self._combo_active = False
                try:
                    self.on_release()
                except Exception as e:
                    print(f"Hotkey release callback error: {e}")

    def start(self) -> None:
        """Start listening for hotkeys."""
        if self._running:
            return

        self._running = True
        self.listener = self._keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )
        self.listener.start()

    def stop(self) -> None:
        """Stop listening for hotkeys."""
        self._running = False
        if self.listener:
            self.listener.stop()
            self.listener = None


def create_hotkey_manager(
    hotkey_combo: list[str],
    on_press: Callable[[], None],
    on_release: Callable[[], None] | None = None,
) -> "HotkeyManager | PortalHotkeyManager | EvdevHotkeyManager | None":
    """
    Create the best available hotkey backend for the current platform.

    Args:
        hotkey_combo: List of key names, e.g., ["super"]
        on_press: Called when the combo is pressed
        on_release: Called when the combo is released. Pass it for
            push-to-talk; leave it None for plain toggle behaviour.

    Returns:
        EvdevHotkeyManager on Linux when /dev/input is readable (only backend
        that reports key releases reliably under Wayland),
        PortalHotkeyManager on Wayland when the portal backend is requested,
        HotkeyManager (pynput) elsewhere,
        None if no backend is available.
    """
    if is_wayland():
        try:
            manager = PortalHotkeyManager(hotkey_combo, on_press, on_release)
            print("Using xdg-desktop-portal for global hotkeys (Wayland)")
            return manager
        except ImportError as e:
            print(f"Portal hotkeys unavailable (missing dependencies): {e}")
            print("Install with: pip install dbus-python PyGObject")
            return None
        except Exception as e:
            print(f"Portal hotkeys unavailable: {e}")
            return None

    # Linux: evdev first. pynput only sees XWayland windows, so under Wayland it
    # never gets the keys, and it cannot be trusted for key releases either.
    if sys.platform.startswith("linux") and os.environ.get("TURBO_WHISPER_NO_EVDEV") != "1":
        try:
            manager = EvdevHotkeyManager(hotkey_combo, on_press, on_release)
            print("Using evdev (/dev/input) for global hotkeys")
            return manager
        except ImportError as e:
            print(f"evdev hotkeys unavailable (missing dependency): {e}")
            print("Install with: pip install evdev")
        except Exception as e:
            print(f"evdev hotkeys unavailable: {e}")

    try:
        return HotkeyManager(hotkey_combo, on_press, on_release)
    except Exception as e:
        print(f"pynput hotkeys unavailable: {e}")
        return None
