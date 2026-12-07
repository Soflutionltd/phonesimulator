# SPDX-License-Identifier: Apache-2.0
"""The wheel's build hook: the native helper's Swift package, and the helper itself when a release built one.

Every wheel carries the helper's sources at ``phonesimulator/_helper_src``, so ``phonesimulator helper build`` works
from any install. A release sets `APP_ENV` to the helper's app it built and signed -- ``PhoneSimulator Helper.app``,
the universal helper inside -- and the wheel then also carries it at ``phonesimulator/_bin/PhoneSimulator Helper.app``
and, holding a Mac binary, is tagged for macOS rather than any platform. A wheel built without it is the pure one, which
falls back to building the helper on first use.

Hatchling loads this file by path (``[tool.hatch.build.targets.wheel.hooks.custom]``); only `HelperBuildHook` needs it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

APP_ENV = "PHONESIMULATOR_HELPER_APP"
PROGRAM = "phonesimulator-helper"
APP = "PhoneSimulator Helper.app"
HELPER = "helper"
SOURCES = ("Package.swift", "Sources", "Support", "Tests")
SOURCES_TARGET = "phonesimulator/_helper_src"
APP_TARGET = f"phonesimulator/_bin/{APP}"
BINARY_TARGET = f"{APP_TARGET}/Contents/MacOS/{PROGRAM}"
#: The helper is built for macOS 14 or later, for both Mac architectures (`make helper-build`).
MAC_TAG = "py3-none-macosx_14_0_universal2"


class HelperAppMissing(Exception):
    """`APP_ENV` names something other than the helper's app, its executable inside."""


# A NamedTuple, not a dataclass: hatchling loads this file without registering it as a module, which dataclasses need.
class WheelHelper(NamedTuple):
    """What the hook adds to a wheel: each source or built path → its path in the wheel, and the wheel's tag if new."""

    force_include: dict[str, str]
    tag: str | None = None


def wheel_helper(root: Path, env: Mapping[str, str]) -> WheelHelper:
    """What a wheel built from `root` carries of the helper, given the build's environment."""
    helper = root / HELPER
    include = {str(helper / name): f"{SOURCES_TARGET}/{name}" for name in SOURCES if (helper / name).exists()}
    configured = env.get(APP_ENV, "").strip()
    if not configured:
        return WheelHelper(include)
    app = Path(configured)
    binary = app / "Contents" / "MacOS" / PROGRAM
    if app.name != APP or not binary.is_file() or not os.access(binary, os.X_OK):
        raise HelperAppMissing(f"{APP_ENV} names {app}, which is not {APP} with an executable helper inside")
    include[str(app)] = APP_TARGET
    return WheelHelper(include, MAC_TAG)


def apply(build_data: dict[str, Any], helper: WheelHelper) -> None:
    """Record `helper` in hatchling's build data for a wheel."""
    build_data.setdefault("force_include", {}).update(helper.force_include)
    if helper.tag:
        build_data["tag"] = helper.tag
        build_data["pure_python"] = False


try:
    from hatchling.builders.hooks.plugin.interface import BuildHookInterface
except ImportError:  # the repository's checks import this file without hatchling
    pass
else:

    class HelperBuildHook(BuildHookInterface):  # type: ignore[misc]
        PLUGIN_NAME = "custom"

        def initialize(self, version: str, build_data: dict[str, Any]) -> None:
            if self.target_name == "wheel":
                apply(build_data, wheel_helper(Path(self.root), os.environ))
