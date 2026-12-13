# SPDX-License-Identifier: Apache-2.0
"""`sim_app`: launching, quitting and installing apps, opening URLs, reading the device's log, and what is installed.

What a call may reach is checked here: a URL's scheme, a launch's arguments, and an app to install, which must be a
built ``.app`` -- an ``.apk``, or a folder of an app's split APKs, for an Android device -- inside a folder the scope
may install from (`Policy.install_roots`), with every link followed first.

``info`` says which app is installed under a bundle id, and -- for one `sim_build_run` stamped (`build.stamp`) -- the
commit it was built from, and whether that is the code in the folder builds run in now, so an agent can check before
it records or reports what the app does.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from phonesimulator.build.provider import working_folder
from phonesimulator.build.stamp import SHA_KEY, compared, described, stamp_of
from phonesimulator.connectors.base import Capability
from phonesimulator.core.actions import ActionError
from phonesimulator.core.control import AppControl, LogReader, SimulatorTools
from phonesimulator.core.instance import DeviceInstance
from phonesimulator.platform.simctl import PRIVACY_ACTIONS, PRIVACY_SERVICES, PUSH_MAX
from phonesimulator.protocol import DeviceKind
from phonesimulator.tools.context import (
    ToolContext,
    flag_arg,
    make_tool,
    ready_device,
    require,
    simulator_tools,
    whole_arg,
)
from phonesimulator.tools.results import Result, ToolRefused, text
from phonesimulator.tools.schemas import APP_ACTIONS, LAUNCH_ARGS_MAX, LOG_LINES, LOG_SINCE_S

URL_MAX = 2000
LAUNCH_ARG_MAX = 500
FILTER_MAX = 200
#: Each action, and what the device's connector must be able to do for it.
NEEDS: dict[str, Capability] = {
    "launch": Capability.APP_LAUNCH,
    "terminate": Capability.APP_LAUNCH,
    "install": Capability.APP_INSTALL,
    "open_url": Capability.OPEN_URL,
    "logs": Capability.LOGS,
    "info": Capability.APP_LAUNCH,
    "uninstall": Capability.APP_INSTALL,
    "push": Capability.APP_LAUNCH,
    "privacy": Capability.APP_LAUNCH,
    "add_media": Capability.APP_INSTALL,
    "data_folder": Capability.APP_LAUNCH,
}
#: The actions only a simulator's tool can serve (`SimulatorTools`).
SIMULATOR_ONLY = frozenset({"uninstall", "push", "privacy", "add_media", "data_folder"})
#: The photos and videos ``add_media`` puts in the library: what the Photos app imports.
MEDIA_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".mov", ".mp4", ".m4v"})
ACTIONS = APP_ACTIONS
#: Schemes an agent may not open on the device: local files, inline documents, script, and the device's settings --
#: an Android intent, which names any activity, and a content provider's data among them.
REFUSED_SCHEMES = frozenset(
    {"file", "data", "javascript", "about", "x-apple.systempreferences", "prefs", "app-prefs", "intent", "content"}
)

_SCHEME = re.compile(r"\A([A-Za-z][A-Za-z0-9+.-]*):")
#: An app's id: an iOS bundle identifier, or an Android package name, which may hold an underscore.
_BUNDLE_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,254}\Z")


def bundle_of(value: object) -> str:
    if not isinstance(value, str) or not _BUNDLE_ID.match(value):
        raise ToolRefused(
            "bundle_id must be an app's id: a bundle identifier like com.example.Notes, or an Android package name "
            "like com.example.notes"
        )
    return value


def _launch_args(value: object) -> list[str]:
    if value is None:
        return []
    if not (
        isinstance(value, list)
        and len(value) <= LAUNCH_ARGS_MAX
        and all(isinstance(arg, str) and len(arg) <= LAUNCH_ARG_MAX and "\x00" not in arg for arg in value)
    ):
        raise ToolRefused(f"args must be a list of at most {LAUNCH_ARGS_MAX} strings")
    return value


def _url(value: object) -> str:
    match = _SCHEME.match(value) if isinstance(value, str) and len(value) <= URL_MAX else None
    if match is None:
        raise ToolRefused(f"url must be a URL with a scheme, at most {URL_MAX} characters")
    if match.group(1).lower() in REFUSED_SCHEMES:
        raise ToolRefused(f"{match.group(1)}: URLs are not opened on the device")
    return match.string


def _built(path: Path, kind: DeviceKind) -> bool:
    """Whether a path is an app built for this kind of device: an ``.app`` bundle, or an ``.apk`` or a folder of an
    Android app's split APKs."""
    if kind == "android":
        return (path.suffix == ".apk" and path.is_file()) or (path.is_dir() and any(path.glob("*.apk")))
    if kind == "mac" and path.suffix == ".app" and (path / "Contents" / "Info.plist").is_file():
        return True
    return path.suffix == ".app" and (path / "Info.plist").is_file()


def installable(value: object, roots: tuple[Path, ...], kind: DeviceKind = "simulator") -> Path:
    """A built app inside a folder this scope may install from, with every link followed first."""
    what = "an .apk, or a folder of an app's split APKs" if kind == "android" else "a built .app"
    if not isinstance(value, str) or not value.startswith("/"):
        raise ToolRefused(f"path must be the absolute path of {what}")
    real = Path(value).resolve()
    if not _built(real, kind):
        raise ToolRefused(f"{value} is not {what}")
    if not any(real.is_relative_to(root.resolve()) for root in roots):
        places = ", ".join(str(root) for root in roots) or "no folder here"
        raise ToolRefused(f"only an app built inside {places} can be installed")
    return real


def media(value: object, roots: tuple[Path, ...]) -> Path:
    """A photo or a video inside a folder this scope may install from, with every link followed first."""
    if not isinstance(value, str) or not value.startswith("/"):
        raise ToolRefused("path must be the absolute path of a photo or a video")
    real = Path(value).resolve()
    if real.suffix.lower() not in MEDIA_SUFFIXES or not real.is_file():
        raise ToolRefused(f"{value} is not a photo or a video: {', '.join(sorted(MEDIA_SUFFIXES))}")
    if not any(real.is_relative_to(root.resolve()) for root in roots):
        places = ", ".join(str(root) for root in roots) or "no folder here"
        raise ToolRefused(f"only a file inside {places} can be added")
    return real


def _payload(value: object) -> bytes:
    """A notification's JSON, as APNs takes it: an object with its ``aps`` dictionary, at most `PUSH_MAX` bytes."""
    if not isinstance(value, dict) or not isinstance(value.get("aps"), dict):
        raise ToolRefused('payload is the notification as APNs takes it: {"aps": {"alert": "Hello"}}')
    encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
    if len(encoded) > PUSH_MAX:
        raise ToolRefused(f"payload is at most {PUSH_MAX} bytes of JSON, as APNs allows")
    return encoded


async def _simulator_only(args: dict[str, Any], action: str, instance: DeviceInstance, ctx: ToolContext) -> str:
    """What only a simulator's tool does to its apps: each checked, then made under a caption viewers show."""
    tools: SimulatorTools = simulator_tools(ctx.manager.control(instance), f"sim_app {action}", instance)
    udid = instance.udid
    if action == "data_folder":
        bundle = bundle_of(args.get("bundle_id"))
        found = await tools.data_container(udid, bundle)
        return f"{bundle} keeps its data in {found}" if found else f"{bundle} is not installed on {instance.name}"
    if action == "add_media":
        file = media(args.get("path"), ctx.roots)
        await ctx.actions.announced(instance, ctx.caller, "app", f"add {file.name}", tools.add_media(udid, [str(file)]))
        return f"added {file.name} to the library"
    if action == "privacy":
        access, service = args.get("access"), args.get("service")
        if access not in PRIVACY_ACTIONS:
            raise ToolRefused(f"privacy takes access: {', '.join(PRIVACY_ACTIONS)}")
        if service not in PRIVACY_SERVICES:
            raise ToolRefused(f"privacy takes a service: {', '.join(PRIVACY_SERVICES)}")
        named = args.get("bundle_id")
        if named is None and access != "reset":
            raise ToolRefused(f"privacy {access} needs the bundle_id of the app it is for")
        for_app = None if named is None else bundle_of(named)
        whose = for_app or "every app"
        changing = tools.privacy(udid, str(access), str(service), for_app)
        await ctx.actions.announced(instance, ctx.caller, "app", f"{access} {service} for {whose}", changing)
        return f"{service}: {access} for {whose}; iOS may have ended the app if it was running"
    bundle = bundle_of(args.get("bundle_id"))
    if action == "push":
        payload = _payload(args.get("payload"))
        await ctx.actions.announced(instance, ctx.caller, "app", f"notify {bundle}", tools.push(udid, bundle, payload))
        return f"delivered a notification to {bundle}"
    # simctl says nothing of an app that was not there: asked first, so the answer does not claim a removal.
    if await ctx.manager.control(instance).app_info(udid, bundle) is None:
        return f"{bundle} is not installed on {instance.name}"
    await ctx.actions.announced(instance, ctx.caller, "app", f"uninstall {bundle}", tools.uninstall(udid, bundle))
    instance.launched.pop(bundle, None)
    return f"uninstalled {bundle}"


async def _logs(args: dict[str, Any], instance: DeviceInstance, control: LogReader) -> str:
    since = whole_arg(args.get("since_s"), 60, LOG_SINCE_S, "since_s")
    lines = whole_arg(args.get("lines"), 50, LOG_LINES, "lines")
    wanted = args.get("filter")
    if wanted is not None and (not isinstance(wanted, str) or len(wanted) > FILTER_MAX):
        raise ToolRefused(f"filter is text of at most {FILTER_MAX} characters")
    bundle = bundle_of(args["bundle_id"]) if args.get("bundle_id") is not None else None
    shown = await control.logs(instance.udid, since_s=since, bundle_id=bundle)
    rows = [row for row in shown if not wanted or wanted.casefold() in row.casefold()]
    return "\n".join(rows[-lines:]) if rows else f"no log lines in the last {since}s"


async def _info(args: dict[str, Any], instance: DeviceInstance, control: AppControl, ctx: ToolContext) -> str:
    bundle = bundle_of(args.get("bundle_id"))
    app = await control.app_info(instance.udid, bundle)
    if app is None:
        return f"{bundle} is not installed on {instance.name}"
    lines = [" · ".join(part for part in (bundle, f"{app.name} {app.version}".strip(), app.location) if part)]
    mark = stamp_of(app.info) if app.info is not None else None
    if app.info is None and instance.kind == "android":
        lines.append("no stamp: an app on an Android phone is never stamped")
    elif app.info is None and instance.kind == "mac":
        lines.append("no stamp: signed macOS apps are left unchanged; source details are in the build report")
    elif app.info is None:
        lines.append("no stamp: a real device's app is never stamped, and its Info.plist is not read off the device")
    elif mark is None:
        lines.append("no stamp: it was installed with build.stamp_source off, or not by sim_build_run")
    else:
        lines.append(f"stamped {described(mark)} ({SHA_KEY})")
        # Compared only where this scope builds: reading the folder's checkout is part of building it.
        if ctx.builds is not None and ctx.folder is not None and ctx.config.build_tools and ctx.shells_allowed:
            folder, notes = working_folder(args, ctx, ctx.folder)
            lines += [*notes, compared(mark, await ctx.builds.source_of(folder), folder)]
    return "\n".join(lines)


async def _landed(ctx: ToolContext, instance: DeviceInstance, look: str) -> str:
    """The screen an app opened on, once it stopped moving -- so the agent sees where it landed without another call --
    or nothing when not asked for, or a word on why it could not be read."""
    if look == "none" or Capability.ELEMENT_TREE not in instance.capabilities:
        return ""
    most = ctx.config.snapshot_max_elements
    try:
        await ctx.actions.settled(instance, ctx.caller, most)
        return "\n" + await ctx.actions.snapshot(instance, ctx.caller, mode="full", max_elements=most)
    except ActionError as exc:
        return f"\nthe screen it opened on could not be read: {exc}"


async def run(args: dict[str, Any], ctx: ToolContext) -> Result:
    action = args.get("action")
    if action not in ACTIONS:
        raise ToolRefused(f"action is one of {', '.join(ACTIONS)}")
    instance = await ready_device(ctx)
    require(ctx, instance, (NEEDS[action],), f"sim_app {action}")
    if action in SIMULATOR_ONLY:
        return text(await _simulator_only(args, action, instance, ctx))
    control = ctx.manager.control(instance)
    if action == "launch":
        bundle, launch_args = bundle_of(args.get("bundle_id")), _launch_args(args.get("args"))
        relaunch = flag_arg(args.get("relaunch"), "relaunch")
        look = args.get("snapshot", "full")
        if look not in ("full", "none"):
            raise ToolRefused("snapshot is full or none")
        verb = "relaunch" if relaunch else "launch"
        launching = control.launch(instance.udid, bundle, launch_args, terminate_running=relaunch)
        pid = await ctx.actions.announced(instance, ctx.caller, "app", f"{verb} {bundle}", launching)
        if pid is not None and not relaunch and instance.launched.get(bundle) == pid:
            if instance.kind == "mac":
                return text(f"{bundle} was already running (pid {pid}); relaunch: true starts it fresh")
            said = f"{bundle} was already running (pid {pid}) and is in front again; relaunch: true starts it fresh"
            return text(said + await _landed(ctx, instance, look))
        if instance.kind == "mac":
            # A window, SDK listing and helper all belong to one process lifetime. Close them before returning,
            # rather than waiting for the old helper's process watcher to notice a relaunch.
            await ctx.manager.let_go(instance.udid)
            instance = await ready_device(ctx)
        if pid is not None:
            instance.launched[bundle] = pid
        said = f"{verb}ed {bundle}" + (f" (pid {pid})" if pid else "")
        return text(said + await _landed(ctx, instance, look))
    if action == "terminate":
        bundle = bundle_of(args.get("bundle_id"))
        ending = control.terminate(instance.udid, bundle)
        ended = await ctx.actions.announced(instance, ctx.caller, "app", f"quit {bundle}", ending)
        instance.launched.pop(bundle, None)
        if instance.kind == "mac":
            await ctx.manager.let_go(instance.udid)
        return text(f"terminated {bundle}" if ended else f"{bundle} was not running")
    if action == "install":
        app = installable(args.get("path"), ctx.roots, instance.kind)
        installing = control.install(instance.udid, str(app))
        await ctx.actions.announced(instance, ctx.caller, "app", f"install {app.name}", installing)
        return text(f"installed {app.name}")
    if action == "open_url":
        url = _url(args.get("url"))
        await ctx.actions.announced(instance, ctx.caller, "app", f"open {url}", control.openurl(instance.udid, url))
        return text(f"opened {url}")
    if action == "info":
        return text(await _info(args, instance, control, ctx))
    return text(await _logs(args, instance, control))


TOOL = make_tool("sim_app", (Capability.APP_LAUNCH,), run)
