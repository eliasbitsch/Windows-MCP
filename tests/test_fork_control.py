"""Fork: takeover hotkeys, any-key takeover, stop button and the claude theme."""

import ctypes

import pytest

from windows_mcp.desktop import control, control_hotkeys, control_overlay, control_theme
from windows_mcp.infrastructure.config import (
    ControlConfig,
    WindowsMCPConfig,
    load_config,
    write_config,
)

ALT, SPACE, CTRL, SHIFT, BACKSPACE = 0x12, 0x20, 0x11, 0x10, 0x08
LALT, LCTRL = 0xA4, 0xA2


def ai_controller(*, hotkeys=None, key_takeover=False) -> control.ControlCoordinator:
    owner = control.ControlCoordinator()
    with owner._lock:
        owner._set_locked("ready")
    if hotkeys is not None:
        owner.takeover_hotkeys = control_hotkeys.parse_hotkeys(hotkeys)
    owner.key_takeover = key_takeover
    owner.begin_call("Type")
    owner._suppress = True
    owner._deadline = control.time.monotonic() + 5
    return owner


def key(owner, vk, message=0x100):
    data = control._KeyHookData()
    data.vkCode = vk
    return owner._physical_key(0, message, ctypes.addressof(data))


def click(owner, x, y, message):
    data = control._MouseHookData()
    data.pt.x, data.pt.y = x, y
    return owner._physical_mouse(0, message, ctypes.addressof(data))


@pytest.fixture(autouse=True)
def pass_through(monkeypatch):
    monkeypatch.setattr(control._user32, "CallNextHookEx", lambda *args: 7)
    control_theme.set_stop_rect(None)
    yield
    control_theme.set_stop_rect(None)


# --- hotkey parsing -------------------------------------------------------------


def test_parse_hotkeys_accepts_defaults_and_aliases():
    parsed = control_hotkeys.parse_hotkeys(list(control_hotkeys.DEFAULT_HOTKEYS))
    assert parsed == (frozenset({ALT, SPACE}), control_hotkeys.UPSTREAM_HOTKEY)
    assert control_hotkeys.parse_hotkey("Ctrl + Pause") == frozenset({CTRL, 0x13})
    assert control_hotkeys.parse_hotkey("f12") == frozenset({0x7B})


@pytest.mark.parametrize("text", ["", "alt", "alt+shift", "alt+space+tab", "alt+nokey"])
def test_parse_hotkey_rejects_invalid(text):
    with pytest.raises(ValueError):
        control_hotkeys.parse_hotkey(text)


def test_parse_hotkeys_requires_a_list():
    with pytest.raises(ValueError):
        control_hotkeys.parse_hotkeys("alt+space")


def test_matching_hotkey_folds_left_right_modifiers():
    hotkeys = control_hotkeys.parse_hotkeys(["alt+space"])
    assert control_hotkeys.matching_hotkey(hotkeys, SPACE, {LALT}) == frozenset({ALT, SPACE})
    assert control_hotkeys.matching_hotkey(hotkeys, SPACE, set()) is None
    assert control_hotkeys.matching_hotkey(hotkeys, LALT, {SPACE}) is None  # Modifier last.


# --- keyboard hook ----------------------------------------------------------------


def test_alt_space_takes_over_and_is_swallowed():
    owner = ai_controller(hotkeys=["alt+space"])
    assert key(owner, LALT) == 1  # Swallowed while AI controls.
    assert owner._suppress
    assert key(owner, SPACE) == 1  # Swallowed: no window menu, no PowerToys Run.
    assert owner._fast_takeover and not owner._suppress
    assert owner._quarantine == {LALT, SPACE}
    assert key(owner, SPACE, 0x101) == 1
    assert key(owner, LALT, 0x105) == 1  # Alt release must not open a menu either.
    assert not owner._quarantine
    owner._handle(owner._events.get_nowait())
    while not owner._events.empty():
        owner._handle(owner._events.get_nowait())
    assert owner.status()["state"] == "user"


def test_alt_space_outside_ai_control_passes_through():
    owner = ai_controller(hotkeys=["alt+space"])
    owner._suppress = False
    assert key(owner, LALT) == 7
    assert key(owner, SPACE) == 7
    assert not owner._fast_takeover


def test_upstream_chord_still_works_with_fork_defaults():
    owner = ai_controller(hotkeys=list(control_hotkeys.DEFAULT_HOTKEYS))
    for vk in (CTRL, ALT, SHIFT):
        assert key(owner, vk) == 1
    assert key(owner, BACKSPACE) == 1
    assert owner._fast_takeover


def test_plain_key_is_swallowed_without_takeover_by_default():
    owner = ai_controller()  # Upstream behavior: key_takeover off.
    assert key(owner, 0x41) == 1
    assert owner._suppress and not owner._fast_takeover


def test_key_takeover_on_plain_key():
    owner = ai_controller(key_takeover=True)
    assert key(owner, 0x41) == 1  # The key that takes over does not reach the AI's window.
    assert owner._fast_takeover and not owner._suppress
    assert owner._quarantine == {0x41}
    assert key(owner, 0x41, 0x101) == 1
    assert key(owner, 0x42) == 7  # After takeover, typing reaches the user's window.


def test_key_takeover_ignores_lone_modifiers():
    owner = ai_controller(key_takeover=True)
    assert key(owner, LCTRL) == 1
    assert owner._suppress and not owner._fast_takeover


# --- stop button ------------------------------------------------------------------


def test_click_on_stop_button_takes_over_and_swallows_both_halves():
    owner = ai_controller()
    control_theme.set_stop_rect((100, 200, 300, 252))
    assert click(owner, 150, 220, 0x201) == 1  # WM_LBUTTONDOWN
    assert owner._fast_takeover and not owner._suppress
    assert click(owner, 150, 220, 0x202) == 1  # WM_LBUTTONUP
    assert owner._stop_click is None


def test_click_outside_stop_button_does_not_take_over():
    owner = ai_controller()
    control_theme.set_stop_rect((100, 200, 300, 252))
    assert click(owner, 10, 10, 0x201) == 1  # Swallowed like upstream, no takeover.
    assert owner._suppress and not owner._fast_takeover


# --- config -----------------------------------------------------------------------


def test_fork_defaults():
    ctrl = load_config(None).control
    assert ctrl.theme == "claude"
    assert ctrl.takeover_hotkeys == ["alt+space", "ctrl+alt+shift+backspace"]
    assert ctrl.key_takeover is True
    assert ctrl.stop_button_label == "Claude stoppen"


def test_fork_options_round_trip(tmp_path):
    config = WindowsMCPConfig()
    config.control.theme = "upstream"
    config.control.takeover_hotkeys = ["ctrl+pause"]
    config.control.key_takeover = False
    config.control.stop_button_label = "Stop Claude"
    path = tmp_path / "config.toml"
    write_config(config, path)
    assert load_config(path).control == config.control


def test_fork_defaults_omitted_on_write(tmp_path):
    path = tmp_path / "config.toml"
    write_config(WindowsMCPConfig(), path)
    assert "[control]" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "line",
    [
        'theme = "blue"',
        'takeover_hotkeys = "alt+space"',
        'takeover_hotkeys = ["alt"]',
        'key_takeover = "yes"',
        'stop_button_label = " "',
    ],
)
def test_fork_options_reject_invalid(tmp_path, line):
    path = tmp_path / "config.toml"
    path.write_text(f"[control]\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_control_config_keeps_upstream_positional_fields():
    assert ControlConfig(500, 500).theme == "claude"


# --- theme art --------------------------------------------------------------------


def _assert_premultiplied(bgra: bytes) -> None:
    for offset in range(0, len(bgra), 4):
        blue, green, red, alpha = bgra[offset : offset + 4]
        assert blue <= alpha and green <= alpha and red <= alpha


def test_edge_is_orange_and_fades_inward():
    width, height = 400, control_theme.GLOW
    bgra = control_theme.edge_bitmap(width, height, "top", control_theme.ORANGE)
    assert len(bgra) == width * height * 4
    _assert_premultiplied(bgra)
    mid = width // 2
    alphas = [bgra[(y * width + mid) * 4 + 3] for y in range(height)]
    assert alphas[0] == 235 and alphas[-1] < 5
    assert alphas == sorted(alphas, reverse=True)
    blue, green, red, alpha = bgra[mid * 4 : mid * 4 + 4]
    assert red > green > blue  # Orange, not upstream blue.


def test_cursor_tip_is_peach_with_white_outline():
    image = control_theme.cursor_image()
    assert image.size == (control_theme.CURSOR_SIZE,) * 2
    tip_x, tip_y = control_theme.CURSOR_TIP
    r, g, b, a = image.getpixel((tip_x + 3, tip_y + 9))  # Inside the arrow body.
    assert a > 240 and r > g > b
    edge = image.getpixel((tip_x, tip_y + 4))  # On the outline.
    assert min(edge[:3]) > 200
    _assert_premultiplied(control_theme.cursor_bitmap())


def test_button_is_small_and_labelled():
    image = control_theme.button_image("Claude stoppen")
    assert image.size == control_theme.BUTTON_SIZE
    x, y = control_theme.button_position((0, 0, 3440, 1400))
    assert (x, y) == ((3440 - 200) // 2, 1400 - 52 - 18)


def test_pulse_stays_visible():
    values = [control_theme.pulse_opacity(t / 10) for t in range(60)]
    assert values[0] == 255 and min(values) >= 85 and max(values) <= 255


def test_overlay_configure_validates_theme():
    try:
        control_overlay.configure(theme="claude", stop_label="Claude stoppen")
        assert control_overlay._opacity(0) == 255
        with pytest.raises(ValueError):
            control_overlay.configure(theme="neon")
    finally:
        control_overlay.configure(theme="upstream")


def test_claude_layers_have_no_notice_and_a_stop_button(monkeypatch):
    built = []

    class FakeLayer:
        def __init__(self, x, y, width, height, bgra, name, *, breathes=True):
            self.x, self.y, self.width, self.height = x, y, width, height
            self.name, self.breathes = name, breathes
            self.anchor = (width // 2, height // 2)
            built.append(self)

        def close(self):
            pass

    monkeypatch.setattr(control_overlay, "_Layer", FakeLayer)
    monkeypatch.setattr(control_theme, "_primary_work_area", lambda: (0, 0, 1920, 1040))
    monkeypatch.setattr(control_overlay._user32, "GetCursorPos", lambda ptr: True)
    control_overlay.configure(theme="claude")
    try:
        layers, cursor = control_overlay._build_layers(((0, 0, 1920, 1080),), False)
    finally:
        control_overlay.configure(theme="upstream")
    names = [layer.name for layer in layers]
    assert names == ["0_top", "0_bottom", "0_left", "0_right", "stop"]
    assert all(layer.height == control_theme.GLOW for layer in layers[:2])
    assert not any("notice" in name for name in names)
    assert cursor.anchor == control_theme.CURSOR_TIP
    stop = layers[-1]
    assert not stop.breathes
    assert control_theme.hits_stop_button((stop.x + 5, stop.y + 5))
