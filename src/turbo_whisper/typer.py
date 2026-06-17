"""Auto-type functionality - cross-platform using PyAutoGUI and evdev."""

import os
import platform
import shutil
import subprocess

SYSTEM = platform.system()


class Typer:
    """Types text into the currently focused window."""

    def __init__(self, typing_delay_ms: int = 5):
        self.system = SYSTEM
        self._uinput = None
        self._evdev_available = False
        self._typing_delay = typing_delay_ms / 1000.0  # Convert to seconds
        # Pausa extra SOLO para caracteres multi-tecla (tecla muerta + vocal,
        # p.ej. á é í ó ú ü): da tiempo a que el compositor procese la tecla
        # muerta antes de la vocal y no se reordene (ej. "café" -> "caef").
        self._compose_delay = 0.020  # 20 ms entre pasos de un acento

        if self.system == "Linux":
            self._setup_linux()

    def _setup_linux(self) -> None:
        """Set up Linux typing backend (evdev for uinput access)."""
        try:
            from evdev import UInput, ecodes

            # Key mapping: character -> (keycode, needs_shift)
            self._key_map = self._build_key_map(ecodes)
            self._ecodes = ecodes

            # Try to create UInput device
            cap = {ecodes.EV_KEY: list(range(1, 128))}
            self._uinput = UInput(cap, name="turbo-whisper-keyboard")
            self._evdev_available = True
        except PermissionError:
            print("evdev: Permission denied for /dev/uinput")
            print("Fix with: sudo usermod -aG input $USER (then log out/in)")
            self._evdev_available = False
        except Exception as e:
            print(f"evdev unavailable: {e}")
            self._evdev_available = False

    def _build_key_map(self, ecodes) -> dict:
        """Build character to keycode mapping."""
        # US QWERTY layout
        key_map = {
            # Letters (lowercase - no shift)
            "a": (ecodes.KEY_A, False),
            "b": (ecodes.KEY_B, False),
            "c": (ecodes.KEY_C, False),
            "d": (ecodes.KEY_D, False),
            "e": (ecodes.KEY_E, False),
            "f": (ecodes.KEY_F, False),
            "g": (ecodes.KEY_G, False),
            "h": (ecodes.KEY_H, False),
            "i": (ecodes.KEY_I, False),
            "j": (ecodes.KEY_J, False),
            "k": (ecodes.KEY_K, False),
            "l": (ecodes.KEY_L, False),
            "m": (ecodes.KEY_M, False),
            "n": (ecodes.KEY_N, False),
            "o": (ecodes.KEY_O, False),
            "p": (ecodes.KEY_P, False),
            "q": (ecodes.KEY_Q, False),
            "r": (ecodes.KEY_R, False),
            "s": (ecodes.KEY_S, False),
            "t": (ecodes.KEY_T, False),
            "u": (ecodes.KEY_U, False),
            "v": (ecodes.KEY_V, False),
            "w": (ecodes.KEY_W, False),
            "x": (ecodes.KEY_X, False),
            "y": (ecodes.KEY_Y, False),
            "z": (ecodes.KEY_Z, False),
            # Letters (uppercase - with shift)
            "A": (ecodes.KEY_A, True),
            "B": (ecodes.KEY_B, True),
            "C": (ecodes.KEY_C, True),
            "D": (ecodes.KEY_D, True),
            "E": (ecodes.KEY_E, True),
            "F": (ecodes.KEY_F, True),
            "G": (ecodes.KEY_G, True),
            "H": (ecodes.KEY_H, True),
            "I": (ecodes.KEY_I, True),
            "J": (ecodes.KEY_J, True),
            "K": (ecodes.KEY_K, True),
            "L": (ecodes.KEY_L, True),
            "M": (ecodes.KEY_M, True),
            "N": (ecodes.KEY_N, True),
            "O": (ecodes.KEY_O, True),
            "P": (ecodes.KEY_P, True),
            "Q": (ecodes.KEY_Q, True),
            "R": (ecodes.KEY_R, True),
            "S": (ecodes.KEY_S, True),
            "T": (ecodes.KEY_T, True),
            "U": (ecodes.KEY_U, True),
            "V": (ecodes.KEY_V, True),
            "W": (ecodes.KEY_W, True),
            "X": (ecodes.KEY_X, True),
            "Y": (ecodes.KEY_Y, True),
            "Z": (ecodes.KEY_Z, True),
            # Numbers
            "1": (ecodes.KEY_1, False),
            "2": (ecodes.KEY_2, False),
            "3": (ecodes.KEY_3, False),
            "4": (ecodes.KEY_4, False),
            "5": (ecodes.KEY_5, False),
            "6": (ecodes.KEY_6, False),
            "7": (ecodes.KEY_7, False),
            "8": (ecodes.KEY_8, False),
            "9": (ecodes.KEY_9, False),
            "0": (ecodes.KEY_0, False),
            # Shifted numbers (symbols)
            "!": (ecodes.KEY_1, True),
            "@": (ecodes.KEY_2, True),
            "#": (ecodes.KEY_3, True),
            "$": (ecodes.KEY_4, True),
            "%": (ecodes.KEY_5, True),
            "^": (ecodes.KEY_6, True),
            "&": (ecodes.KEY_7, True),
            "*": (ecodes.KEY_8, True),
            "(": (ecodes.KEY_9, True),
            ")": (ecodes.KEY_0, True),
            # Punctuation
            " ": (ecodes.KEY_SPACE, False),
            "\n": (ecodes.KEY_ENTER, False),
            "\t": (ecodes.KEY_TAB, False),
            "-": (ecodes.KEY_MINUS, False),
            "_": (ecodes.KEY_MINUS, True),
            "=": (ecodes.KEY_EQUAL, False),
            "+": (ecodes.KEY_EQUAL, True),
            "[": (ecodes.KEY_LEFTBRACE, False),
            "{": (ecodes.KEY_LEFTBRACE, True),
            "]": (ecodes.KEY_RIGHTBRACE, False),
            "}": (ecodes.KEY_RIGHTBRACE, True),
            "\\": (ecodes.KEY_BACKSLASH, False),
            "|": (ecodes.KEY_BACKSLASH, True),
            ";": (ecodes.KEY_SEMICOLON, False),
            ":": (ecodes.KEY_SEMICOLON, True),
            "'": (ecodes.KEY_APOSTROPHE, False),
            '"': (ecodes.KEY_APOSTROPHE, True),
            ",": (ecodes.KEY_COMMA, False),
            "<": (ecodes.KEY_COMMA, True),
            ".": (ecodes.KEY_DOT, False),
            ">": (ecodes.KEY_DOT, True),
            "/": (ecodes.KEY_SLASH, False),
            "?": (ecodes.KEY_SLASH, True),
            "`": (ecodes.KEY_GRAVE, False),
            "~": (ecodes.KEY_GRAVE, True),
        }

        # --- Spanish (es) layout: acentos, ñ y signos invertidos ---
        # En el layout 'es', la tecla muerta de acento agudo (´) / diéresis (¨)
        # está en la posición US "'" (KEY_APOSTROPHE). Pulsarla y luego una
        # vocal compone á é í ó ú. (La posición US '[' es el acento GRAVE.)
        DEAD_ACUTE = ecodes.KEY_APOSTROPHE
        vowels = {"a": ecodes.KEY_A, "e": ecodes.KEY_E, "i": ecodes.KEY_I,
                  "o": ecodes.KEY_O, "u": ecodes.KEY_U}
        accented = {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú"}
        for v, vk in vowels.items():
            acc = accented[v]
            key_map[acc] = [(DEAD_ACUTE, False), (vk, False)]          # á
            key_map[acc.upper()] = [(DEAD_ACUTE, False), (vk, True)]   # Á
        # Diéresis ü (tecla muerta ¨ = Shift sobre la de acento agudo)
        key_map["ü"] = [(DEAD_ACUTE, True), (ecodes.KEY_U, False)]
        key_map["Ü"] = [(DEAD_ACUTE, True), (ecodes.KEY_U, True)]

        # Teclas de un solo paso que en el layout español están en otra posición
        # que en US (ñ, signos invertidos, y símbolos del bloque numérico).
        # OJO: ';' ':' '"' '/' '(' ')' '=' etc. sobrescriben a propósito sus
        # entradas US de arriba (la posición US de ';' produce 'ñ' en 'es').
        key_map.update({
            "ñ": (ecodes.KEY_SEMICOLON, False), "Ñ": (ecodes.KEY_SEMICOLON, True),
            "¡": (ecodes.KEY_EQUAL, False),     "¿": (ecodes.KEY_EQUAL, True),
            ";": (ecodes.KEY_COMMA, True),      ":": (ecodes.KEY_DOT, True),
            '"': (ecodes.KEY_2, True),          "·": (ecodes.KEY_3, True),
            "&": (ecodes.KEY_6, True),          "/": (ecodes.KEY_7, True),
            "(": (ecodes.KEY_8, True),          ")": (ecodes.KEY_9, True),
            "=": (ecodes.KEY_0, True),          "'": (ecodes.KEY_MINUS, False),
            "?": (ecodes.KEY_MINUS, True),      "-": (ecodes.KEY_SLASH, False),
            "_": (ecodes.KEY_SLASH, True),      "+": (ecodes.KEY_RIGHTBRACE, False),
            "*": (ecodes.KEY_RIGHTBRACE, True), "<": (ecodes.KEY_102ND, False),
            ">": (ecodes.KEY_102ND, True),
        })
        return key_map

    def type_text(self, text: str) -> bool:
        """
        Type text into the currently focused window.

        Args:
            text: Text to type

        Returns:
            True if successful, False otherwise
        """
        if not text:
            return False

        if self.system == "Windows" or self.system == "Darwin":
            return self._type_pyautogui(text)
        else:
            return self._type_linux(text)

    def _type_pyautogui(self, text: str) -> bool:
        """Type text using PyAutoGUI (Windows/macOS)."""
        try:
            import time

            import pyautogui

            # Small delay to let focus settle
            time.sleep(0.1)
            pyautogui.write(text, interval=0.01)
            return True
        except Exception as e:
            print(f"PyAutoGUI typing error: {e}")
            return self.copy_to_clipboard(text)

    def _type_linux(self, text: str) -> bool:
        """Type text on Linux using evdev UInput."""
        import time

        # Small delay to let focus settle after our window hides
        time.sleep(0.05)

        if self._evdev_available and self._uinput:
            try:
                return self._type_evdev(text)
            except Exception as e:
                print(f"evdev typing failed: {e}")

        # Fallback to PyAutoGUI (works on X11 only). On Wayland it cannot inject
        # keystrokes and importing it can hard-crash the process, so skip it.
        if not os.environ.get("WAYLAND_DISPLAY"):
            try:
                import pyautogui

                pyautogui.write(text, interval=0.01)
                return True
            except Exception as e:
                print(f"PyAutoGUI fallback failed: {e}")

        # Last resort: clipboard
        if self.copy_to_clipboard(text):
            print("Text copied to clipboard - press Ctrl+V to paste")
            return True

        return False

    def _clear_modifiers(self) -> None:
        """Suelta (envía 'up') los modificadores antes de inyectar texto.

        Evita que un modificador FÍSICO que el usuario aún tenga pulsado (p.ej.
        el Ctrl+Shift del atajo Ctrl+Shift+Space, sobre todo al parar el dictado)
        se combine con las teclas que inyectamos y dispare atajos como Ctrl+O.
        Es el patrón habitual de ydotool/wtype antes de teclear sintéticamente.
        """
        ec = self._ecodes
        for mod in (
            ec.KEY_LEFTCTRL, ec.KEY_RIGHTCTRL,
            ec.KEY_LEFTSHIFT, ec.KEY_RIGHTSHIFT,
            ec.KEY_LEFTALT, ec.KEY_RIGHTALT,
            ec.KEY_LEFTMETA, ec.KEY_RIGHTMETA,
        ):
            try:
                self._uinput.write(ec.EV_KEY, mod, 0)
            except Exception:
                pass
        self._uinput.syn()

    def _type_evdev(self, text: str) -> bool:
        """Type text using evdev UInput (works on Wayland)."""
        import time

        ecodes = self._ecodes

        # Limpia modificadores físicos/colgados antes de inyectar (ver arriba).
        self._clear_modifiers()

        for char in text:
            entry = self._key_map.get(char)
            if entry is None:
                continue

            # An entry is either a single (keycode, shift) or a list of them
            # (multi-step, e.g. dead-accent key followed by a vowel -> á).
            steps = entry if isinstance(entry, list) else [entry]
            multi = len(steps) > 1

            for i, (keycode, needs_shift) in enumerate(steps):
                if needs_shift:
                    self._uinput.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1)
                    self._uinput.syn()

                # Key press
                self._uinput.write(ecodes.EV_KEY, keycode, 1)
                self._uinput.syn()
                # Key release
                self._uinput.write(ecodes.EV_KEY, keycode, 0)
                self._uinput.syn()

                if needs_shift:
                    self._uinput.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0)
                    self._uinput.syn()

                # Entre la tecla muerta y la vocal: pausa para que componga bien
                if multi and i < len(steps) - 1:
                    time.sleep(self._compose_delay)

            # Tras un acento, pausa extra antes del siguiente carácter para no
            # reordenarlo; el resto va a la velocidad normal (rápida).
            time.sleep(self._compose_delay if multi else self._typing_delay)

        return True

    def copy_to_clipboard(self, text: str) -> bool:
        """
        Copy text to clipboard.

        Args:
            text: Text to copy

        Returns:
            True if successful, False otherwise
        """
        if self.system == "Windows":
            try:
                import pyperclip

                pyperclip.copy(text)
                return True
            except Exception:
                pass
            return False

        if self.system == "Darwin":
            try:
                proc = subprocess.Popen(
                    ["pbcopy"],
                    stdin=subprocess.PIPE,
                )
                proc.communicate(input=text.encode())
                return proc.returncode == 0
            except Exception:
                pass
            return False

        # Linux - try multiple clipboard tools
        clipboard_commands = [
            ["wl-copy"],  # Wayland
            ["xclip", "-selection", "clipboard"],  # X11
            ["xsel", "--clipboard", "--input"],  # X11 alternative
        ]

        for cmd in clipboard_commands:
            if shutil.which(cmd[0]):
                try:
                    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
                    proc.communicate(input=text.encode())
                    if proc.returncode == 0:
                        return True
                except Exception:
                    pass

        return False

    def __del__(self):
        """Clean up UInput device."""
        if self._uinput:
            try:
                self._uinput.close()
            except Exception:
                pass
