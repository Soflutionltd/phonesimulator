# SPDX-License-Identifier: Apache-2.0
"""``phonesimulator warm [FOLDER]``: boot a project's simulator ahead of time, so an agent's first call -- or a viewer
opened -- finds it up at once rather than waiting for it to boot (about 10 s for one shut down, 20 s for one created).

It does what that first call would: the daemon is started when it is not running, a folder with no device yet is given
the device of its git worktree's main checkout or of the nearest folder above it that has one (`adopt_main_device`),
then the device is brought up and waited for, up to `WAIT_S` -- ``--no-wait`` only asks. Nothing is held for anybody:
left unused, the device idles out like any other, unless it is among the ``device.keep_booted`` used last. It is
opt-in: a booted simulator takes 2.5-3 GB of memory, so nothing boots one unasked -- run it by hand, or from a
LaunchAgent at login for the project worked on most.
"""

from __future__ import annotations

import argparse
from typing import Any
from urllib.parse import quote

from phonesimulator.cli.context import CliContext
from phonesimulator.cli.devices import SCOPE_HELP
from phonesimulator.mcp.launcher import adopt_main_device, ensure_daemon
from phonesimulator.scope import Scope

#: How long a device being brought up is waited for: a first boot that migrates its data can take a minute or two.
WAIT_S = 180.0
WAIT_POLL_S = 0.5
#: The states a device being brought up passes through before it is ready, or stalls.
SETTLED = ("ready", "stalled")


def register(commands: Any) -> None:
    command = commands.add_parser("warm", help="boot a project's simulator ahead of time, so the first call is instant")
    command.add_argument("folder", nargs="?", help="the project's folder, instead of this one")
    command.add_argument("--scope", help=SCOPE_HELP)
    command.add_argument("--no-wait", dest="wait", action="store_false", help="ask for it and return at once")
    command.set_defaults(handler=run)


def run(args: argparse.Namespace, ctx: CliContext) -> int:
    folder = (ctx.cwd / args.folder).resolve() if args.folder else ctx.cwd
    if args.folder and not folder.is_dir():
        ctx.complain(f"{folder} is not a folder")
        return 2
    scope = Scope.named(args.scope) if args.scope else Scope.for_folder(folder)
    client = ctx.client()
    ensure_daemon(client, ctx.start_daemon)
    if args.scope is None:
        adopt_main_device(client, scope, folder)
    path = f"/api/v1/scopes/{quote(scope.id, safe='')}"
    started = ctx.clock()
    status = client.admin("POST", path, {})
    while args.wait and _state(status) not in SETTLED and ctx.clock() - started < WAIT_S:
        if _state(status) in ("failed", "stopped"):
            break
        ctx.sleep(WAIT_POLL_S)
        status = client.admin("GET", path)
    device = status.get("device") if isinstance(status, dict) else None
    name = device.get("name") if isinstance(device, dict) else None
    state = _state(status) or "not started"
    took = ctx.clock() - started
    ctx.say(f"{scope.label}: {name or 'its device'} is {state} ({took:.1f} s)")
    if _state(status) in ("failed", "stopped") or (args.wait and _state(status) not in SETTLED):
        reason = device.get("reason") if isinstance(device, dict) else None
        if reason:
            ctx.complain(str(reason))
        return 1
    return 0


def _state(status: object) -> str | None:
    device = status.get("device") if isinstance(status, dict) else None
    state = device.get("state") if isinstance(device, dict) else None
    return state if isinstance(state, str) else None
