# SPDX-License-Identifier: Apache-2.0
"""The guardrails the manifest offers an agent's MCP client: well formed, each pointing at a tool that exists, off
until its setting is on, and stopping only the shell commands those tools replace -- never one an agent would be left
with no way to do."""

from __future__ import annotations

import re

import pytest

from phonesimulator.config.model import SimConfig
from phonesimulator.config.schema import SETTINGS
from phonesimulator.tools.redirects import REDIRECTS, guardrails
from phonesimulator.tools.registry import ToolRegistry
from phonesimulator.tools.schemas import SCHEMAS

ALL_ON = SimConfig.defaults().overlay({redirect.setting: True for redirect in REDIRECTS})
GUARDRAILS = guardrails(ALL_ON)

#: What a client's guard compiles with Rust's regex crate refuses: look-around and backreferences.
NOT_RUST = re.compile(r"\(\?[=!<]|\\[1-9]|\\k<")


def _stops(command: str) -> list[str]:
    return [route["use"] for route in GUARDRAILS if re.search(route["match"], command)]


def test_each_guardrail_is_well_formed_and_names_a_real_tool() -> None:
    assert 0 < len(GUARDRAILS) <= 50
    assert len({route["match"] for route in GUARDRAILS}) == len(GUARDRAILS)
    for route in GUARDRAILS:
        assert set(route) == {"tool", "match", "use", "why", "mode"}
        assert route["tool"] == "Bash"
        assert route["match"].startswith("^")
        assert not NOT_RUST.search(route["match"]), route["match"]
        re.compile(route["match"])
        assert route["use"] in SCHEMAS
        assert route["why"] and "\n" not in route["why"]


@pytest.mark.parametrize(
    ("command", "tool"),
    [
        ("xcrun simctl io booted screenshot shot.png", "sim_screenshot"),
        ("xcrun simctl io booted recordVideo demo.mp4", "sim_record"),
        ("xcrun simctl boot 1A2B", "sim_device"),
        ("xcrun simctl shutdown all", "sim_device"),
        ("xcrun simctl status_bar booted override --time 9:41", "sim_device"),
        ("xcrun simctl ui booted appearance dark", "sim_device"),
        ("xcrun simctl pbpaste booted", "sim_device"),
        ("xcrun simctl list devices -j", "sim_device"),
        ("xcrun simctl list", "sim_device"),
        ("xcrun simctl launch booted com.example.app", "sim_app"),
        ("xcrun simctl install booted Build/App.app", "sim_app"),
        ("xcrun simctl privacy booted grant photos com.example.app", "sim_app"),
        ("xcrun simctl get_app_container booted com.example.app data", "sim_app"),
        ("xcrun simctl spawn booted log stream --level debug", "sim_app"),
        ("adb exec-out screencap -p", "sim_screenshot"),
        ("adb -s emulator-5554 shell screencap -p /sdcard/s.png", "sim_screenshot"),
        ("adb shell screenrecord /sdcard/demo.mp4", "sim_record"),
        ("adb -e shell input tap 200 300", "sim_act"),
        ("adb shell uiautomator dump /dev/tty", "sim_snapshot"),
        ("adb install app-debug.apk", "sim_app"),
        ("adb shell am start -n com.example/.Main", "sim_app"),
        ("adb shell am force-stop com.example", "sim_app"),
        ("adb logcat -d", "sim_app"),
        ("adb devices -l", "sim_device"),
        ("emulator -list-avds", "sim_device"),
        ("emulator -avd Pixel_9 -no-window", "sim_device"),
        ("emulator @Pixel_9", "sim_device"),
        ("idb ui tap 100 200", "sim_act"),
        ("idb ui describe-all", "sim_snapshot"),
        ("idb screenshot shot.png", "sim_screenshot"),
    ],
)
def test_a_command_these_tools_replace_is_sent_to_the_one_tool_that_does_it(command: str, tool: str) -> None:
    assert _stops(command) == [tool]


@pytest.mark.parametrize(
    "command",
    [
        "xcrun simctl create Test com.apple.CoreSimulator.SimDeviceType.iPhone-17",
        "xcrun simctl erase 1A2B",
        "xcrun simctl delete unavailable",
        "xcrun simctl runtime list",
        "xcrun simctl list runtimes",
        "xcrun simctl keychain booted add-root-cert ca.pem",
        "xcrun simctl get_app_container booted com.example.app groups",
        "xcrun simctl spawn booted defaults read",
        "xcrun devicectl device install app --device 0000 App.app",
        "xcodebuild -scheme App -destination 'platform=iOS Simulator,name=iPhone 17' build",
        "adb reverse tcp:8081 tcp:8081",
        "adb push fixture.json /sdcard/",
        "adb shell pm clear com.example",
        "adb uninstall com.example",
        "adb install-multiple base.apk split.apk",
        "emulator -avd Pixel_9 -wipe-data",
        "maestro test flows/login.yaml",
        "idb list-targets",
    ],
)
def test_a_command_they_cannot_replace_is_left_alone(command: str) -> None:
    assert _stops(command) == []


def test_each_guardrail_is_off_until_its_own_setting_is_on() -> None:
    settings = {setting.key: setting for setting in SETTINGS}
    assert {route["mode"] for route in guardrails(SimConfig.defaults())} == {"off"}
    assert {route["mode"] for route in GUARDRAILS} == {"auto"}
    for name in {redirect.setting for redirect in REDIRECTS}:
        assert settings[name].default is False and settings[name].reach == "global"
        modes = [route["mode"] for route in guardrails(SimConfig.defaults().overlay({name: True}))]
        assert modes == ["auto" if redirect.setting == name else "off" for redirect in REDIRECTS]


def test_the_manifest_carries_the_guardrails_as_its_settings_say() -> None:
    assert ToolRegistry().manifest(ALL_ON)["guardrails"] == GUARDRAILS
