"""Fork: configurable takeover hotkeys and the "any key takes over" option.

Upstream hard-codes Ctrl+Alt+Shift+Backspace in the keyboard hook. This module
parses the `[control] takeover_hotkeys` strings into sets of generic virtual-key
codes and answers, from inside the low-level hook, whether a key press ends AI
control. It is pure and allocation-light: the hook must never block.
"""

from collections.abc import Iterable

# Generic modifier codes; left/right variants are folded onto these.
SHIFT, CTRL, ALT, WIN = 0x10, 0x11, 0x12, 0x5B
MODIFIERS = frozenset({SHIFT, CTRL, ALT, WIN})

# Upstream's chord, kept as the coordinator default so upstream behavior and
# tests stay unchanged unless the config asks for more.
UPSTREAM_HOTKEY = frozenset({CTRL, ALT, SHIFT, 0x08})
DEFAULT_HOTKEYS = ("alt+space", "ctrl+alt+shift+backspace")

_NAMES = {
    "shift": SHIFT,
    "ctrl": CTRL,
    "control": CTRL,
    "alt": ALT,
    "win": WIN,
    "windows": WIN,
    "space": 0x20,
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "pause": 0x13,
    "break": 0x13,
    "scrolllock": 0x91,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
}
_NAMES.update({f"f{n}": 0x6F + n for n in range(1, 25)})
_NAMES.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
_NAMES.update({str(d): 0x30 + d for d in range(10)})


def generic(vk: int) -> int:
    """Fold left/right modifier codes onto one generic code."""
    if vk in (0xA0, 0xA1):
        return SHIFT
    if vk in (0xA2, 0xA3):
        return CTRL
    if vk in (0xA4, 0xA5):
        return ALT
    if vk == 0x5C:
        return WIN
    return vk


def parse_hotkey(text: str) -> frozenset[int]:
    """Parse "alt+space" style text; exactly one non-modifier key is required."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("control.takeover_hotkeys entries must be non-empty strings")
    keys = set()
    for part in text.lower().replace(" ", "").split("+"):
        if part not in _NAMES:
            raise ValueError(f"control.takeover_hotkeys: unknown key {part!r} in {text!r}")
        keys.add(_NAMES[part])
    if len(keys - MODIFIERS) != 1:
        raise ValueError(f"control.takeover_hotkeys: {text!r} needs exactly one non-modifier key")
    return frozenset(keys)


def parse_hotkeys(items: Iterable[str]) -> tuple[frozenset[int], ...]:
    if isinstance(items, str) or not isinstance(items, (list, tuple)):
        raise ValueError("control.takeover_hotkeys must be a list of strings")
    return tuple(parse_hotkey(item) for item in items)


def matching_hotkey(
    hotkeys: Iterable[frozenset[int]], vk: int, pressed: Iterable[int]
) -> frozenset[int] | None:
    """The hotkey completed by pressing *vk* (its non-modifier key), if any.

    Like upstream, the chord fires on the non-modifier key's first press while
    every other key of the chord is held; extra held keys do not prevent it.
    """
    key = generic(vk)
    if key in MODIFIERS:
        return None
    held = {generic(code) for code in pressed}
    held.add(key)
    for hotkey in hotkeys:
        if key in hotkey and hotkey <= held:
            return hotkey
    return None


def is_plain_key(vk: int) -> bool:
    """A key that counts for `key_takeover`: anything but a lone modifier."""
    return generic(vk) not in MODIFIERS
