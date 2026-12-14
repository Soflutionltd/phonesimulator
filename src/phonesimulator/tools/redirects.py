# SPDX-License-Identifier: Apache-2.0
"""The shell commands an agent might run instead of these tools, offered to its MCP client as guardrails.

Each route names a command -- read from the start of one shell command, as a Rust regex, so no look-around and no
backreference -- and the tool that does the same job. Each belongs to one ``agent.redirect_*`` setting: on, the route's
mode is ``auto`` and a client that applies guardrails sends the agent to the tool; off, the default, its mode is
``off``. The manifest carries them (`guardrails`) and the MCP relay hands them to the client.

Only jobs these tools do on the same device are routed. A command they cannot replace -- ``simctl create``, ``erase``
or ``runtime``, ``adb reverse``, ``push`` or ``uninstall``, ``xcodebuild``, ``devicectl``, ``maestro`` -- is left
alone, so no agent is stopped without a way on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from phonesimulator.config.model import SimConfig

_SIMCTL = r"^xcrun\s+simctl\s+"
#: adb, optionally aimed at one device (``-s SERIAL``, ``-d``, ``-e``).
_ADB = r"^adb(\s+(-s\s+\S+|-[de]))*\s+"


@dataclass(frozen=True)
class Redirect:
    #: The `SimConfig` flag that turns it on.
    setting: str
    match: str
    use: str
    why: str

    def route(self, config: SimConfig) -> dict[str, Any]:
        on = getattr(config, self.setting)
        return {"tool": "Bash", "match": self.match, "use": self.use, "why": self.why, "mode": "auto" if on else "off"}


REDIRECTS: tuple[Redirect, ...] = (
    Redirect(
        "agent_redirect_screenshots",
        _SIMCTL + r"io\s+\S+\s+screenshot\b",
        "sim_screenshot",
        "A simulator's screen: sim_screenshot, or sim_snapshot for its text.",
    ),
    Redirect(
        "agent_redirect_screenshots",
        _ADB + r"(exec-out|shell)\s+screencap\b",
        "sim_screenshot",
        "An Android device's screen: sim_screenshot, or sim_snapshot for its text.",
    ),
    Redirect(
        "agent_redirect_screenshots", r"^idb\s+screenshot\b", "sim_screenshot", "A simulator's screen: sim_screenshot."
    ),
    Redirect(
        "agent_redirect_recordings",
        _SIMCTL + r"io\s+\S+\s+recordVideo\b",
        "sim_record",
        "Recording a simulator: sim_record (MP4 or GIF, touches drawn).",
    ),
    Redirect(
        "agent_redirect_recordings",
        _ADB + r"shell\s+screenrecord\b",
        "sim_record",
        "Recording an Android device: sim_record.",
    ),
    Redirect(
        "agent_redirect_touches",
        _ADB + r"shell\s+input\b",
        "sim_act",
        "Touches, keys and text on an Android device: sim_act.",
    ),
    Redirect(
        "agent_redirect_touches",
        r"^idb\s+ui\s+(tap|swipe|text|key|key-sequence|button)\b",
        "sim_act",
        "Touches, keys and text on a simulator: sim_act.",
    ),
    Redirect(
        "agent_redirect_screen_reading",
        _ADB + r"(exec-out|shell)\s+uiautomator\s+dump\b",
        "sim_snapshot",
        "What an Android screen shows: sim_snapshot.",
    ),
    Redirect(
        "agent_redirect_screen_reading",
        r"^idb\s+ui\s+describe-(all|point)\b",
        "sim_snapshot",
        "What a simulator's screen shows: sim_snapshot.",
    ),
    Redirect(
        "agent_redirect_apps",
        _SIMCTL + r"(launch|terminate|install|uninstall|openurl|push|privacy|addmedia|appinfo)\b",
        "sim_app",
        "Apps on a simulator: sim_app install, launch, terminate, open_url, push, privacy, add_media.",
    ),
    Redirect(
        "agent_redirect_apps",
        _SIMCTL + r"get_app_container\s+\S+\s+\S+(\s+data)?\s*$",
        "sim_app",
        "An app's data folder: sim_app data_folder.",
    ),
    Redirect(
        "agent_redirect_apps",
        _ADB + r"(install(\s|$)|shell\s+(am\s+(start|force-stop)|monkey\s+-p)\b)",
        "sim_app",
        "Apps on an Android device: sim_app install, launch, terminate, open_url.",
    ),
    Redirect(
        "agent_redirect_logs",
        _SIMCTL + r"spawn\s+\S+\s+log\s+(stream|show)\b",
        "sim_app",
        "A simulator's log: sim_app logs.",
    ),
    Redirect("agent_redirect_logs", _ADB + r"logcat\b", "sim_app", "An Android device's log: sim_app logs."),
    Redirect(
        "agent_redirect_devices",
        _SIMCTL + r"(boot|shutdown|bootstatus|status_bar|location|ui|pbcopy|pbpaste)\b",
        "sim_device",
        "A simulator itself: sim_device boot, stop, appearance, status_bar, location, clipboard.",
    ),
    Redirect(
        "agent_redirect_devices",
        _SIMCTL + r"list(\s+(-j|--json|-v|devices|available|booted))*\s*$",
        "sim_device",
        "The simulators and devices: sim_device list.",
    ),
    Redirect("agent_redirect_devices", r"^adb\s+devices\b", "sim_device", "The Android devices: sim_device list."),
    Redirect(
        "agent_redirect_devices",
        r"^emulator\s+(-list-avds|(-avd\s+|@)\S+(\s+-no-(window|snapshot|audio|boot-anim))*)\s*$",
        "sim_device",
        "Android emulators are listed and started by sim_device list and choose.",
    ),
)


def guardrails(config: SimConfig) -> list[dict[str, Any]]:
    """Every route, with the mode its setting gives it in `config`."""
    return [redirect.route(config) for redirect in REDIRECTS]
