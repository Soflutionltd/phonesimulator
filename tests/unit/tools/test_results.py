# SPDX-License-Identifier: Apache-2.0
"""A tool error that says macOS withholds a permission the helper needs starts with its stable code and JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from phonesimulator.config.model import SimConfig
from phonesimulator.core.actions import AgentActions
from phonesimulator.seams import Caller
from phonesimulator.testing.fakes import no_wait
from phonesimulator.testing.rig import DeviceRig, scope
from phonesimulator.tools.context import Tool, ToolContext
from phonesimulator.tools.registry import ToolRegistry
from phonesimulator.tools.results import PERMISSION_MISSING, Result, ToolRefused, images, permission_first, text

#: What the helper says, word for word (`HelperCore/Permissions.swift`).
SAID = (
    'macos_permission_missing: {"permissions":["screen_recording","accessibility"],"program":"PhoneSimulator Helper"} '
    "macOS has not allowed PhoneSimulator Helper Screen Recording and Accessibility: allow it in System Settings > "
    "Privacy & Security > Screen Recording and Accessibility, or run `phonesimulator helper request`"
)
CODE_AND_JSON = SAID.split(" macOS", 1)[0]


def lead(result: Result) -> tuple[str, dict[str, Any], str]:
    """The code, the JSON object and the sentence an error's text starts with."""
    said = str(result["content"][0]["text"])
    code, _, rest = said.partition(": ")
    found, end = json.JSONDecoder().raw_decode(rest)
    return code, found, rest[end:].strip()


def test_a_permission_error_that_starts_with_its_code_is_left_as_it_is() -> None:
    said = text(SAID, error=True)
    assert permission_first(said) is said
    code, found, sentence = lead(said)
    assert code == PERMISSION_MISSING == "macos_permission_missing"
    assert found == {"permissions": ["screen_recording", "accessibility"], "program": "PhoneSimulator Helper"}
    assert sentence.startswith("macOS has not allowed PhoneSimulator Helper")


def test_a_permission_error_said_after_other_words_is_put_first_and_keeps_them() -> None:
    said = f"phonesimulator-helper exited as it started (exit 3): {SAID}; its log is /logs/native-a.log"
    moved = permission_first(text(said, error=True, data={"connector": "mac-app"}))
    assert moved["content"][0]["text"] == (
        f"{CODE_AND_JSON} phonesimulator-helper exited as it started (exit 3): macOS has not allowed PhoneSimulator "
        "Helper Screen Recording and Accessibility: allow it in System Settings > Privacy & Security > Screen "
        "Recording and Accessibility, or run `phonesimulator helper request`; its log is /logs/native-a.log"
    )
    assert moved["structuredContent"] == {"connector": "mac-app", "text": moved["content"][0]["text"]}
    assert moved["isError"] is True
    twice = permission_first(text(f"first: {SAID}\nagain: {SAID}", error=True))
    assert twice["content"][0]["text"].count(PERMISSION_MISSING) == 1


def test_only_an_error_with_the_code_in_its_first_text_is_changed() -> None:
    elsewhere = f"the window: {SAID}"
    for result in (
        text(elsewhere),
        text("the helper did not answer", error=True),
        {"content": [], "isError": True},
        {"isError": True},
        {**images("caption", [b"jpeg"]), "isError": True, "content": [{"type": "image", "data": elsewhere}]},
    ):
        assert permission_first(result) is result
    own: Result = {
        "content": [{"type": "text", "text": elsewhere}],
        "isError": True,
        "structuredContent": {"text": "a text of its own"},
    }
    assert permission_first(own)["structuredContent"] == {"text": "a text of its own"}


class Refusing:
    """A provider of one tool that refuses as a window helper macOS withheld permissions from would."""

    def __init__(self, refusal: str) -> None:
        async def handler(arguments: dict[str, Any], ctx: ToolContext) -> Result:
            raise ToolRefused(refusal)

        self.tools = (Tool("sim_window", "a window", {"type": "object"}, frozenset(), handler),)

    def offered(self, config: SimConfig) -> bool:
        return True

    def instructions(self, config: SimConfig) -> str:
        return ""


async def test_the_registry_answers_a_missing_permission_with_the_code_first(tmp_path: Path) -> None:
    rig = DeviceRig(tmp_path)
    caller = Caller(scope("tp-1"), key="agent-1", title="an agent")
    ctx = ToolContext(
        manager=rig.manager,
        actions=AgentActions(rig.manager, rig.config, clock=rig.clock, sleep=no_wait),
        caller=caller,
        config=rig.config.get(caller.scope),
        copy=rig.copy,
        sleep=no_wait,
    )
    registry = ToolRegistry([Refusing(f"the macOS app could not be reached: {SAID}")])
    answered = await registry.call("sim_window", {}, ctx)
    assert answered["isError"] is True
    code, found, sentence = lead(answered)
    assert (code, found["program"]) == (PERMISSION_MISSING, "PhoneSimulator Helper")
    assert sentence.startswith("the macOS app could not be reached: macOS has not allowed PhoneSimulator Helper")
