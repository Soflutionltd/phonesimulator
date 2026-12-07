# SPDX-License-Identifier: Apache-2.0
"""``phonesimulator helper``: the native helper this install runs.

* ``status`` says which helper the native connector would run -- the configured one, the one shipped in the wheel, or
  the one built for this version -- whether this PhoneSimulator can use it, and where its Swift sources are;
* ``build`` builds it from those sources with the scope's Xcode, for this Mac, into PhoneSimulator's state
  folder, where the native connector finds it. A release's wheel ships a built helper, so this is for a source
  checkout, an sdist, or a helper built again after Xcode changed;
* ``sign``, ``allow`` and ``request`` see to the macOS permissions the installed helper -- the app PhoneSimulator
  Helper -- needs to drive macOS apps: ``request`` has it ask macOS for them, which shows macOS's own prompts the
  first time, and opens System Settings where macOS will not prompt again; ``allow`` opens System Settings and shows
  the app in the Finder.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from phonesimulator._version import __version__
from phonesimulator.cli.context import CliContext
from phonesimulator.connectors.native import wire
from phonesimulator.connectors.native.helper import (
    APP,
    DISPLAY_NAME,
    PACKAGED,
    PROGRAM,
    HelperVersion,
    PermissionRequest,
    app_of,
    built_app,
    built_helper,
    helper_permissions,
    helper_version,
    install_helper,
    installed_helper,
    locate_helper,
    make_app,
    request_permissions,
)
from phonesimulator.host_copy import HostCopy
from phonesimulator.platform.local_signing import LocalSigning, SigningError
from phonesimulator.platform.macos import open_in_mac, show_in_finder
from phonesimulator.platform.swiftpm import build_package
from phonesimulator.storage.app_support import helpers_dir, installed_helper_dir, signing_dir
from phonesimulator.storage.private import ensure_private_dir


def register(commands: Any) -> None:
    command = commands.add_parser("helper", help="build the native helper, or say which one is used")
    actions = command.add_subparsers(dest="action", metavar="ACTION")
    status = actions.add_parser("status", help="say which native helper is used, and whether it can be")
    status.add_argument("--json", action="store_true", help="print it as JSON")
    status.add_argument("--scope", help="for this scope's settings, instead of this folder's project's")
    build = actions.add_parser("build", help="build the native helper with Xcode for this version of PhoneSimulator")
    build.add_argument("--force", action="store_true", help="build it even when a usable one is already built")
    build.add_argument("--scope", help="build with this scope's Xcode, instead of this folder's project's")
    sign = actions.add_parser(
        "sign",
        help="sign the helper with a lasting identity, so Screen Recording and Accessibility granted to it are kept "
        "across upgrades: one you name, else this Mac's own certificate, made once (macOS asks for your password)",
    )
    sign.add_argument(
        "--identity",
        help='a code-signing identity of yours, such as "Developer ID Application: …", kept for every later install; '
        "an empty one goes back to this Mac's own certificate",
    )
    actions.add_parser(
        "allow",
        help="show where System Settings allows the helper (Accessibility, Screen Recording) and show the helper "
        "in the Finder, to drag it in; needed only to drive macOS apps",
    )
    request = actions.add_parser(
        "request",
        help="have the helper ask macOS for the Screen Recording and Accessibility it lacks -- macOS's own prompts -- "
        "and open System Settings for those macOS will not prompt for again; needed only to drive macOS apps",
    )
    request.add_argument("--json", action="store_true", help="print what was done as JSON")
    command.set_defaults(handler=run, action="status", json=False, force=False, scope=None, signing=None, identity=None)


def run(args: argparse.Namespace, ctx: CliContext) -> int:
    if args.action == "sign":
        return _sign(args, ctx)
    if args.action == "allow":
        return asyncio.run(_allow(ctx))
    if args.action == "request":
        return asyncio.run(_request(args, ctx))
    return asyncio.run(_build(args, ctx) if args.action == "build" else _status(args, ctx))


def _signing(args: argparse.Namespace, ctx: CliContext) -> LocalSigning:
    made: LocalSigning | None = getattr(args, "signing", None)
    return made if made is not None else LocalSigning(signing_dir(ctx.env, ctx.home), env=ctx.env)


def _sign(args: argparse.Namespace, ctx: CliContext) -> int:
    signing = _signing(args, ctx)
    if args.identity is not None:
        signing.remember(args.identity)
    if not signing.configured:
        ctx.say("making this Mac's helper-signing certificate; macOS asks for your password once to trust it")
    try:
        found = signing.set_up()
    except SigningError as exc:
        ctx.complain(f"phonesimulator: {exc}")
        return 1
    place = installed_helper(installed_helper_dir(ctx.env, ctx.home))
    built = built_helper(helpers_dir(ctx.env, ctx.home))
    installed = install_helper((PACKAGED, built), place, signing)
    ctx.say(f"signing with {found}")
    if installed is None:
        ctx.say("no helper to install yet; the next one is signed with it")
        return 0
    ctx.say(
        f"installed {app_of(installed)}, signed with it. Allow {DISPLAY_NAME} once in System Settings > Privacy & "
        "Security > Screen Recording and > Accessibility (`phonesimulator helper request` asks; remove an earlier "
        "entry for it first); later versions keep that."
    )
    return 0


def _wanted() -> str:
    return f"version {__version__} (wire {wire.VERSION})"


async def _status(args: argparse.Namespace, ctx: CliContext) -> int:
    config = ctx.config().get(ctx.scope(args.scope))
    built = built_helper(helpers_dir(ctx.env, ctx.home))
    place = installed_helper(installed_helper_dir(ctx.env, ctx.home))
    signing = _signing(args, ctx)
    installed = install_helper((PACKAGED, built), place, signing)

    async def version_of(binary: str) -> HelperVersion | None:
        return await helper_version(binary, ctx.run)

    shipped = (PACKAGED, built)
    found = await locate_helper(config.native_helper_path, (installed, *shipped) if installed else shipped, version_of)
    binary, version, usable = found.binary, found.version, found.usable
    reason = found.reason(HostCopy(), config.native_helper_path)
    sources = ctx.helper_sources()
    # Asked of the helper that runs, since a grant is kept for one signed program: none to ask when it cannot run.
    granted = await helper_permissions(binary, ctx.run) if binary and usable else None
    if args.json:
        ctx.say(json.dumps({
            "path": binary,
            "version": version.version if version else None,
            "wire": version.wire if version else None,
            "core_simulator": version.core_simulator if version else None,
            "usable": usable,
            "reason": reason,
            "built": str(built),
            "installed": str(place),
            "app": str(app_of(place)),
            "signed_by": signing.signer() or None,
            "permissions": granted,
            "sources": str(sources) if sources else None,
        }, indent=2))  # fmt: skip
    else:
        described = ""
        if version is not None:
            described = f" ({version.version}, wire {version.wire}, CoreSimulator {version.core_simulator})"
        ctx.say(f"native helper: {binary or 'none'}{described}")
        ctx.say("usable: yes" if usable else f"usable: no -- {reason}")
        ctx.say(f"built for this version: {built}" + ("" if built.is_file() else " (not built)"))
        ctx.say(f"installed at: {app_of(place)}" + ("" if installed else " (not installed)"))
        if granted is not None:
            ctx.say(_permissions_line(granted))
        signer = signing.signer()
        ctx.say(
            f"signed by: {signer}"
            if signer
            else "signed by: as shipped -- run `phonesimulator helper sign` once so a permission granted to it is kept "
            "across upgrades"
        )
        ctx.say(f"Swift sources: {sources or 'not in this install'}")
    return 0 if usable else 1


#: What each permission is called in System Settings > Privacy & Security.
PERMISSION_PANES = {"accessibility": "Accessibility", "screen_recording": "Screen Recording"}


def _permissions_line(granted: dict[str, bool]) -> str:
    """Which permissions the helper holds, and where to allow the ones it lacks -- needed only to drive macOS apps."""
    named = {PERMISSION_PANES.get(name, name): ok for name, ok in granted.items()}
    held = ", ".join(f"{pane} {'allowed' if ok else 'not allowed'}" for pane, ok in named.items())
    missing = [pane for pane, ok in named.items() if not ok]
    if not missing:
        return f"permissions: {held}"
    where = " and ".join(missing)
    return (
        f"permissions: {held} -- allow {DISPLAY_NAME} in System Settings > Privacy & Security > {where} "
        "(`phonesimulator helper request` asks); simulators need neither, macOS apps need both"
    )


#: Where System Settings shows each permission's list.
PERMISSION_URLS = {
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen_recording": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
}


def _installed(ctx: CliContext) -> Path | None:
    """The installed helper's executable, or None -- said so -- when there is none yet."""
    place = installed_helper(installed_helper_dir(ctx.env, ctx.home))
    if place.is_file():
        return place
    ctx.complain(
        "phonesimulator: no helper is installed yet: run `phonesimulator helper status` (or `phonesimulator helper "
        "build`)"
    )
    return None


async def _allow(ctx: CliContext) -> int:
    """Open the panes of the permissions the installed helper lacks, and show it in the Finder: macOS lets only a person
    grant them, so this goes as far as it can and says what is left to do."""
    place = _installed(ctx)
    if place is None:
        return 1
    granted = await helper_permissions(str(place), ctx.run)
    if granted is None:
        ctx.complain(f"phonesimulator: the helper at {place} did not say which permissions it holds")
        return 1
    missing = [name for name, ok in granted.items() if not ok]
    if not missing:
        ctx.say("the helper already holds every permission it needs")
        return 0
    if not await _open_settings(ctx, place, missing):
        return 1
    panes = " and ".join(PERMISSION_PANES.get(name, name) for name in missing)
    ctx.say(
        f"opened Privacy & Security > {panes}, and showed the helper in the Finder: drag {DISPLAY_NAME} into each "
        "list (or + and pick it), turn it on, then run `phonesimulator helper status` to check"
    )
    return 0


async def _open_settings(ctx: CliContext, place: Path, missing: Sequence[str]) -> bool:
    """Open System Settings at each permission in `missing`, and show the helper's app in the Finder; False -- said
    so -- when System Settings did not open."""
    for name in missing:
        code, out = await open_in_mac(PERMISSION_URLS.get(name, PERMISSION_URLS["accessibility"]), ctx.run)
        if code != 0:
            ctx.complain(f"phonesimulator: System Settings did not open: {out.strip()[:200]}")
            return False
    await show_in_finder(app_of(place) or place, ctx.run)
    return True


async def _request(args: argparse.Namespace, ctx: CliContext) -> int:
    """Have the installed helper ask macOS for the permissions it lacks. macOS shows its own prompt for each the first
    time; for one it was asked for before, it shows none, so System Settings is opened at it and the app shown in the
    Finder (as `_allow` does)."""
    place = _installed(ctx)
    if place is None:
        return 1
    parts = await request_permissions(str(place), ctx.run)
    if parts is None:
        ctx.complain(f"phonesimulator: the helper at {place} did not say which permissions it asked for")
        return 1
    missing = [part for part in parts if not part.ok]
    prompted = [part.name for part in missing if part.prompted]
    settings = [part.name for part in missing if not part.prompted]
    opened = await _open_settings(ctx, place, settings) if settings else True
    if args.json:
        ctx.say(json.dumps({
            "program": DISPLAY_NAME,
            "app": str(app_of(place)),
            "permissions": {part.name: part.ok for part in parts},
            "prompted": prompted,
            "settings_opened": settings if opened else [],
        }, indent=2))  # fmt: skip
    elif opened or prompted:
        ctx.say(_request_summary(parts, prompted, settings if opened else []))
    return 0 if opened else 1


def _request_summary(parts: Sequence[PermissionRequest], prompted: Sequence[str], settings: Sequence[str]) -> str:
    """What `_request` did, said so a person knows what is left to do."""
    if all(part.ok for part in parts):
        return f"{DISPLAY_NAME} already holds every permission it needs"
    said: list[str] = []
    if prompted:
        panes = " and ".join(PERMISSION_PANES.get(name, name) for name in prompted)
        said.append(f"macOS asks to allow {DISPLAY_NAME} {panes}: answer its prompt and turn {DISPLAY_NAME} on")
    if settings:
        panes = " and ".join(PERMISSION_PANES.get(name, name) for name in settings)
        said.append(
            f"macOS will not ask again for {panes}: opened Privacy & Security > {panes} and showed {DISPLAY_NAME} "
            "in the Finder; turn it on there (or drag it into the list)"
        )
    return "; ".join(said) + ". Then run `phonesimulator helper status` to check."


async def _build(args: argparse.Namespace, ctx: CliContext) -> int:
    config = ctx.config().get(ctx.scope(args.scope))
    helpers = helpers_dir(ctx.env, ctx.home)
    target = built_helper(helpers)
    if not args.force and target.is_file():
        version = await helper_version(str(target), ctx.run)
        if version is not None and version.usable:
            ctx.say(f"the native helper for this version is already built at {target} (--force builds it again)")
            return 0
    sources = ctx.helper_sources()
    if sources is None:
        ctx.complain("phonesimulator: this install has no Swift sources for the native helper to build")
        return 1
    xcode = config.developer_dir or "the Xcode xcode-select names"
    ctx.say(f"building the native helper from {sources} with {xcode}; a first build takes a minute or two")
    scratch = helpers / "native-build"
    built = await build_package(sources, scratch, developer_dir=config.developer_dir, xcrun=ctx.xcrun)
    if built.products is None:
        ctx.complain(f"phonesimulator: the native helper did not build: {built.failure}")
        return 1
    product = built.products / PROGRAM
    if not product.is_file():
        ctx.complain(f"phonesimulator: the build finished without a {PROGRAM} in {built.products}")
        return 1
    app = built_app(helpers)
    try:
        ensure_private_dir(app.parent)
        make_app(product, sources / "Support", app)
    except OSError as exc:
        ctx.complain(f"phonesimulator: the built helper could not be put in {APP}: {exc}")
        return 1
    version = await helper_version(str(target), ctx.run)
    if version is None or not version.usable:
        said = "nothing readable" if version is None else f"version {version.version} (wire {version.wire})"
        ctx.complain(f"phonesimulator: the helper built at {target} says {said}, not {_wanted()}")
        return 1
    ctx.say(f"built the native helper at {app} (CoreSimulator {version.core_simulator or 'unknown'})")
    return 0
