"""Server-friendly Android settings: never sleep, no animations, Wi-Fi always on."""

from __future__ import annotations

from .adb import Adb

# (namespace, key, value)
SERVER_SETTINGS: tuple[tuple[str, str, str], ...] = (
    ("global", "window_animation_scale", "0"),
    ("global", "transition_animation_scale", "0"),
    ("global", "animator_duration_scale", "0"),
    ("global", "stay_on_while_plugged_in", "7"),
    ("system", "screen_off_timeout", "2147483647"),
    ("secure", "sleep_timeout", "-1"),
    ("global", "wifi_sleep_policy", "2"),
    ("secure", "screensaver_enabled", "0"),
    ("secure", "screensaver_activate_on_sleep", "0"),
    ("global", "auto_time", "1"),
)


def apply(adb: Adb) -> dict[str, bool]:
    """Apply settings and return {namespace/key: verified}."""
    result: dict[str, bool] = {}
    for ns, key, value in SERVER_SETTINGS:
        adb.shell(f"settings put {ns} {key} {value}")
        got = adb.shell(f"settings get {ns} {key}").strip()
        result[f"{ns}/{key}"] = got == value
    return result
