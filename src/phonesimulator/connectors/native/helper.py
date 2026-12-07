# SPDX-License-Identifier: Apache-2.0
"""phonesimulator-helper: found, asked its version, started and ended only here -- one per booted device.

The native helper is PhoneSimulator's own Swift program (``helper/``) that reaches a simulator's screen, input and
element tree through Apple's frameworks. It lives the life every helper does (`connectors.helper_process`): its own
process group, the scope's Xcode, a unix socket and pid file in the host's run folder, ready when it answers, and a
helper a crashed host left running ended the next time that host starts. What is the native helper's own is here:

* **an app**, ``PhoneSimulator Helper.app`` (`APP`), whose executable is `PROGRAM`: macOS shows a program in an app
  bundle by its name and icon -- in System Settings > Privacy & Security and in its own permission prompts -- where a
  bare program is a grey line named after its file;
* **found** where it is (`find_helper`): the configured path, else the installed copy (`install_helper`), else the copy
  shipped inside PhoneSimulator's wheel, else the copy `phonesimulator helper build` built for this version;
* **installed** at one path that stays the same across versions (`install_helper`): a package manager unpacks every
  release into a folder of its own, and macOS keeps a Screen Recording or Accessibility grant for one path and one
  code identity. The helper is signed with a designated requirement on its identifier rather than its hash
  (``make helper-build``), and a new version replaces the installed app in place, in one rename, so a grant made once
  survives an upgrade;
* **asked its version** (`helper_version`) -- a helper of another version or wire protocol is not used -- and, by the
  doctor, **to check a device** (`self_check`): reach its screen, a picture, input and the element tree, and say which
  worked;
* **run with its flags** (`helper_argv`), told the process that started it so it ends when that process does;
* **kept in a folder of its own** under the run folder, so idb_companion's cleanup never touches its files.

`scripts/check_containment.py` keeps every other module from starting one.
"""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import os
import shutil
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from phonesimulator._version import __version__
from phonesimulator.connectors.base import ConnectorUnavailable
from phonesimulator.connectors.helper_process import HelperProcesses, HelperSpec, RunningHelper, Spawn
from phonesimulator.connectors.native import wire
from phonesimulator.connectors.native.client import HelperClient
from phonesimulator.host_copy import HostCopy
from phonesimulator.platform import process
from phonesimulator.platform.local_signing import LocalSigning, SigningError
from phonesimulator.platform.process import Runner
from phonesimulator.storage.private import ensure_private_dir, write_atomic

PROGRAM = "phonesimulator-helper"
#: What macOS calls the helper: in System Settings, in its permission prompts, in the Finder.
DISPLAY_NAME = "PhoneSimulator Helper"
#: The app bundle the helper is shipped, built and installed as; its executable is `PROGRAM`.
APP = f"{DISPLAY_NAME}.app"
#: What the app bundle holds besides its executable, from the helper's ``Support`` folder.
APP_INFO = "Info.plist"
APP_ICON = "AppIcon.icns"
#: How long a self-check may take: the first read of a device's element tree waits for its accessibility to wake up.
SELF_CHECK_TIMEOUT_S = 60.0
#: The folder under the run folder the helpers' sockets and pid files are kept in.
FOLDER = "native"


def app_executable(app: Path) -> Path:
    """The helper's executable inside its app bundle."""
    return app / "Contents" / "MacOS" / PROGRAM


def app_of(executable: Path) -> Path | None:
    """The app bundle an executable is the helper of, or None when it is not inside one."""
    macos = executable.parent
    app = macos.parent.parent
    if executable.name != PROGRAM or macos.name != "MacOS" or macos.parent.name != "Contents" or app.suffix != ".app":
        return None
    return app


#: Where the wheel ships the helper's app, beside this package, and its executable.
PACKAGED_APP = Path(__file__).resolve().parents[2] / "_bin" / APP
PACKAGED = app_executable(PACKAGED_APP)
_HERE = Path(__file__).resolve()
#: Where the helper's Swift package is: inside the wheel, or at the top of a source checkout.
SOURCE_CANDIDATES = (_HERE.parents[2] / "_helper_src", _HERE.parents[4] / "helper")


class HelperUnavailable(ConnectorUnavailable):
    """A native helper that could not be had, with the HTTP status it means."""


def _runnable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def built_app(helpers: Path, version: str = __version__) -> Path:
    """Where `phonesimulator helper build` puts the helper's app for a version of PhoneSimulator, in the helpers folder
    (`storage.app_support.helpers_dir`)."""
    return helpers / f"native-{version}" / APP


def built_helper(helpers: Path, version: str = __version__) -> Path:
    """The executable of the helper `phonesimulator helper build` built for a version of PhoneSimulator."""
    return app_executable(built_app(helpers, version))


def installed_helper(folder: Path) -> Path:
    """The installed helper's executable, inside its app in the one folder it is run from
    (`storage.app_support.installed_helper_dir`)."""
    return app_executable(folder / APP)


#: Each source's SHA-256 by its file facts, so a copy already in place is not read again on every look.
_hashed: dict[str, tuple[tuple[int, int, int], str]] = {}
#: Beside the installed helper: which source it was copied from and who signed it.
INSTALLED_RECORD = "installed.json"


def _facts(path: Path) -> tuple[int, int, int]:
    found = path.stat()
    return (found.st_ino, found.st_size, found.st_mtime_ns)


def _sha256(path: Path) -> str:
    facts = _facts(path)
    known = _hashed.get(str(path))
    if known is not None and known[0] == facts:
        return known[1]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _hashed[str(path)] = (facts, digest)
    return digest


def _app_digest(app: Path) -> str:
    """One SHA-256 for every file of an app bundle, each named by its place in it."""
    digest = hashlib.sha256()
    for path in sorted(found for found in app.rglob("*") if found.is_file() and not found.is_symlink()):
        digest.update(f"{path.relative_to(app).as_posix()}\0{_sha256(path)}\n".encode())
    return digest.hexdigest()


#: renamex_np's flag for swapping two paths in one step (``<stdio.h>``).
RENAME_SWAP = 0x2


def _swap(first: Path, second: Path) -> None:
    """Swap two paths in one rename, so whoever looks at either finds a whole one, never none."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renamex_np(os.fsencode(first), os.fsencode(second), RENAME_SWAP) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(second))


def _put_in_place(new: Path, app: Path) -> None:
    """Put the app bundle at `new` at `app` in one rename: swapped with the copy already there, which is then removed
    (a helper running from it keeps running)."""
    if os.path.lexists(app):
        _swap(new, app)
        shutil.rmtree(new, ignore_errors=True)
    else:
        os.rename(new, app)


def _remove_bare(folder: Path) -> None:
    """Remove the bare helper an earlier version installed in `folder`: the app replaces it. Only that file."""
    bare = folder / PROGRAM
    try:
        if bare.is_symlink() or bare.is_file():
            bare.unlink()
    except OSError:
        pass


def install_helper(sources: Sequence[Path], target: Path, signing: LocalSigning | None = None) -> Path | None:
    """The helper installed at `target` -- the executable inside an app bundle (`installed_helper`) -- from the app of
    the first of `sources` that runs; None when there is none or it cannot be written there.

    With `signing` set up (`platform.local_signing`), the app is signed with this Mac's certificate -- or the identity
    a person named -- so its designated requirement is that certificate and a grant made to it survives the next
    version; otherwise it keeps the signature it shipped with. An app from another source, or signed otherwise, is
    replaced whole, in one rename: a helper already running keeps the copy it started from, and nothing ever runs half
    an app. Two PhoneSimulator versions running at once take turns at it, which costs a copy, not a grant. The bare
    program an earlier version installed beside it is removed once the app is in place.
    """
    source_app = next((found for path in sources if _runnable(path) and (found := app_of(path)) is not None), None)
    app = app_of(target)
    if source_app is None or app is None:
        return None
    record = app.with_name(INSTALLED_RECORD)
    temporary = app.with_name(f".{app.name}.{os.getpid()}.part")
    try:
        wanted = {"source": _app_digest(source_app), "signer": signing.signer() if signing is not None else ""}
        try:
            if _runnable(target) and json.loads(record.read_text()) == wanted:
                _remove_bare(app.parent)
                return target
        except (OSError, ValueError):
            pass
        ensure_private_dir(app.parent)
        _copy_app(source_app, temporary)
        if wanted["signer"] and signing is not None:
            try:
                signing.sign(temporary)
            except SigningError:
                _copy_app(source_app, temporary)
                wanted["signer"] = ""
        _put_in_place(temporary, app)
        write_atomic(record, json.dumps(wanted).encode(), mode=0o600)
        _remove_bare(app.parent)
        return target
    except OSError:
        shutil.rmtree(temporary, ignore_errors=True)
        return None


def _copy_app(source: Path, copy: Path) -> None:
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(source, copy, symlinks=True)


def make_app(binary: Path, support: Path, app: Path) -> Path:
    """Put a built helper in an app bundle at `app`, with the Info.plist and icon of the helper's ``Support`` folder,
    replacing one already there; answers its executable. `OSError` when one of them cannot be read or written."""
    temporary = app.with_name(f".{app.name}.{os.getpid()}.part")
    try:
        shutil.rmtree(temporary, ignore_errors=True)
        executable = app_executable(temporary)
        resources = temporary / "Contents" / "Resources"
        ensure_private_dir(executable.parent)
        resources.mkdir()
        shutil.copyfile(support / APP_INFO, temporary / "Contents" / APP_INFO)
        shutil.copyfile(support / APP_ICON, resources / APP_ICON)
        shutil.copyfile(binary, executable)
        executable.chmod(0o755)
        _put_in_place(temporary, app)
    except OSError:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return app_executable(app)


def helper_sources(candidates: Sequence[Path] = SOURCE_CANDIDATES) -> Path | None:
    """The helper's Swift package this install has, or None."""
    return next((folder for folder in candidates if (folder / "Package.swift").is_file()), None)


def find_helper(configured: str, candidates: Sequence[Path]) -> str | None:
    """The helper to run: the configured one when it runs, else the first candidate installed.

    A configured path that cannot be run is not quietly replaced by another copy: the person named that one. A
    configured app bundle runs its executable.
    """
    if configured:
        named = Path(configured)
        if named.suffix == ".app" and named.is_dir():
            named = app_executable(named)
        return str(named) if _runnable(named) else None
    return next((str(path) for path in candidates if _runnable(path)), None)


@dataclass(frozen=True)
class HelperVersion:
    """What a helper says of itself."""

    version: str
    wire: int
    core_simulator: str | None
    #: What it can do besides serving a simulator -- ``render`` -- as it says; an older helper says nothing.
    features: tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        """Whether this PhoneSimulator can use it: the same version, and the same wire protocol."""
        return self.version == __version__ and self.wire == wire.VERSION


@dataclass(frozen=True)
class FoundHelper:
    """The helper an install would run, if any, and what it says of its version."""

    binary: str | None
    version: HelperVersion | None = None

    @property
    def usable(self) -> bool:
        return self.version is not None and self.version.usable

    def reason(self, copy: HostCopy, configured: str) -> str | None:
        """Why it cannot be used, said so a person can act on it; None when it can."""
        if self.binary is None:
            return copy.helper_missing(configured)
        wanted = f"version {__version__} (wire {wire.VERSION})"
        if self.version is None:
            return copy.helper_mismatch(self.binary, "a helper that does not say its version", wanted)
        if not self.version.usable:
            found = f"version {self.version.version} (wire {self.version.wire})"
            return copy.helper_mismatch(self.binary, found, wanted)
        return None


async def locate_helper(
    configured: str, candidates: Sequence[Path], ask_version: Callable[[str], Awaitable[HelperVersion | None]]
) -> FoundHelper:
    """The helper to run (`find_helper`) and its version."""
    binary = find_helper(configured, candidates)
    return FoundHelper(binary, await ask_version(binary) if binary else None)


async def helper_version(binary: str, run: Runner = process.run) -> HelperVersion | None:
    """What a helper prints for ``version``, or None when it cannot be run or says nothing readable."""
    code, out = await run((binary, "version"))
    if code != 0:
        return None
    try:
        data: object = json.loads(out)
        if not isinstance(data, dict):
            return None
        core = data.get("core_simulator")
        features = data.get("features")
        said = tuple(str(feature) for feature in features) if isinstance(features, list) else ()
        return HelperVersion(str(data["version"]), int(data["wire"]), str(core) if core else None, said)
    except (ValueError, KeyError, TypeError):
        return None


async def helper_permissions(binary: str, run: Runner = process.run) -> dict[str, bool] | None:
    """What a helper says of the macOS permissions it holds -- ``accessibility`` and ``screen_recording``, each
    granted or not -- or None when it cannot be run or says nothing readable. It asks for itself: the helper disclaims
    the process that started it, so the answer is the helper's own grant, not its parent's. It exits 1 while one is
    missing, and says which all the same: what it prints is read whatever its exit code."""
    _, out = await run((binary, "permissions"))
    try:
        data: object = json.loads(out)
        if not isinstance(data, dict) or not isinstance(data.get("parts"), list):
            return None
        return {str(part["name"]): bool(part["ok"]) for part in data["parts"]}
    except (ValueError, KeyError, TypeError):
        return None


@dataclass(frozen=True)
class PermissionRequest:
    """What ``phonesimulator-helper request`` did for one permission."""

    name: str
    #: Whether macOS had allowed it already.
    ok: bool
    #: Whether macOS was asked for it now.
    requested: bool
    #: Whether the helper had asked for it before: macOS shows its prompt only the first time, so it will not again.
    asked_before: bool

    @property
    def prompted(self) -> bool:
        """Whether macOS shows its own prompt for it now."""
        return self.requested and not self.asked_before


async def request_permissions(binary: str, run: Runner = process.run) -> tuple[PermissionRequest, ...] | None:
    """Have a helper ask macOS for the permissions it lacks -- macOS's own prompts, naming PhoneSimulator Helper -- and
    say what it did for each; None when it cannot be run or says nothing readable. It exits 1 while one is missing, and
    says which all the same."""
    _, out = await run((binary, "request"))
    try:
        data: object = json.loads(out)
        if not isinstance(data, dict) or not isinstance(data.get("parts"), list):
            return None
        return tuple(
            PermissionRequest(str(part["name"]), bool(part["ok"]), bool(part["requested"]), bool(part["asked_before"]))
            for part in data["parts"]
        )
    except (ValueError, KeyError, TypeError):
        return None


AskVersion = Callable[[str], Awaitable[HelperVersion | None]]


class CachedVersions:
    """What each helper says of its version, asked once for each path and modification time, so asking stays cheap."""

    def __init__(self, ask: AskVersion = helper_version) -> None:
        self._ask = ask
        self._said: dict[tuple[str, int], HelperVersion | None] = {}

    async def __call__(self, binary: str) -> HelperVersion | None:
        key = (binary, _modified(binary))
        if key not in self._said:
            self._said[key] = await self._ask(binary)
        return self._said[key]


def _modified(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


async def helper_able(
    feature: str, doing: str, configured: str, candidates: Sequence[Path], ask_version: AskVersion, copy: HostCopy
) -> tuple[str | None, str | None]:
    """The helper that says it can do `feature` -- what `doing` names -- or why there is none."""
    found = await locate_helper(configured, candidates, ask_version)
    why = found.reason(copy, configured)
    if why is not None or found.binary is None or found.version is None:
        return None, why or copy.helper_missing(configured)
    if feature not in found.version.features:
        build = copy.helper_build_command
        return None, f"the native helper at {found.binary} cannot {doing}; build it again with `{build}`"
    return found.binary, None


@dataclass(frozen=True)
class SelfCheckPart:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class SelfCheck:
    """What a helper found when it checked a device, part by part."""

    parts: tuple[SelfCheckPart, ...]

    @property
    def ok(self) -> bool:
        return all(part.ok for part in self.parts)


async def _run_self_check(argv: Sequence[str]) -> tuple[int, str]:
    return await process.run(argv, timeout=SELF_CHECK_TIMEOUT_S)


async def self_check(
    binary: str,
    udid: str,
    developer_dir: str = "",
    run: Callable[[Sequence[str]], Awaitable[tuple[int, str]]] = _run_self_check,
) -> SelfCheck | None:
    """What a helper finds when it reaches a device with the Xcode at `developer_dir`, or None when it says nothing
    readable. It exits 1 when a part did not work, and says which, so its output is read either way."""
    command = (binary, "self-check", "--udid", udid)
    argv = ("/usr/bin/env", f"DEVELOPER_DIR={developer_dir}", *command) if developer_dir else command
    _code, out = await run(argv)
    try:
        data: object = json.loads(out)
        if not isinstance(data, dict):
            return None
        parts = tuple(SelfCheckPart(str(part["name"]), bool(part["ok"]), str(part["detail"])) for part in data["parts"])
    except (ValueError, KeyError, TypeError):
        return None
    return SelfCheck(parts)


def helper_argv(
    binary: str, udid: str, socket: Path, *, parent: int, hid: str, idle_key_frames: bool
) -> tuple[str, ...]:
    return (
        binary, "serve", "--udid", udid, "--socket", str(socket), "--parent-pid", str(parent), "--hid", hid,
        "--idle-key-frames", "on" if idle_key_frames else "off",
    )  # fmt: skip


@dataclass(frozen=True)
class CaptureTarget:
    """A cabled real device whose screen the helper reads: how it is found among the Mac's capture devices, and its
    screen as devicectl measures it."""

    udid: str
    #: Its name, which its capture device is called too.
    name: str
    width_px: int
    height_px: int
    scale: float
    #: The capture device it was found to be before, tried first.
    capture_id: str | None = None
    #: A picture of its screen taken another way, which tells apart devices that share its name.
    reference: Path | None = None


#: How long a cabled device's screen keeps being read after the last picture was asked for, in seconds: the next
#: picture is quick, and a device nobody looks at is not left showing 9:41.
CAPTURE_LINGER_S = 30


def capture_argv(
    binary: str, target: CaptureTarget, socket: Path, *, parent: int, wait_s: float, idle_key_frames: bool
) -> tuple[str, ...]:
    optional: list[str] = []
    if target.capture_id:
        optional += ["--capture-id", target.capture_id]
    if target.reference is not None:
        optional += ["--reference", str(target.reference)]
    return (
        binary, "capture", "--udid", target.udid, "--name", target.name, "--socket", str(socket),
        "--width-px", str(target.width_px), "--height-px", str(target.height_px), "--scale", f"{target.scale:g}",
        "--parent-pid", str(parent), "--wait", f"{wait_s:g}", "--linger", str(CAPTURE_LINGER_S),
        "--idle-key-frames", "on" if idle_key_frames else "off", *optional,
    )  # fmt: skip


RunningNative = RunningHelper[HelperClient]


class HelperLauncher(HelperProcesses[HelperClient]):
    """Starts, ends and cleans up after native helpers. The keyword arguments after `copy` are the test seams."""

    def __init__(
        self,
        *,
        run_dir: Path,
        log_dir: Path,
        owner_tag: str,
        copy: HostCopy | None = None,
        spawn: Spawn = process.spawn,
        connect: Callable[[str], HelperClient] = HelperClient.at,
        signal_group: Callable[[int, int], None] = process.signal_group,
        pid_alive: Callable[[int], bool] = process.pid_alive,
        command_of: Callable[[int], Awaitable[str | None]] = process.command_of,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        owner: int | None = None,
        ensure_dir: Callable[[Path], Path] = ensure_private_dir,
    ) -> None:
        super().__init__(
            HelperSpec(program=PROGRAM, log_prefix=FOLDER, unavailable=HelperUnavailable),
            folder=run_dir / FOLDER,
            log_dir=log_dir,
            owner_tag=owner_tag,
            connect=connect,
            copy=copy,
            spawn=spawn,
            signal_group=signal_group,
            pid_alive=pid_alive,
            command_of=command_of,
            clock=clock,
            sleep=sleep,
            owner=owner,
            ensure_dir=ensure_dir,
        )

    async def start(
        self,
        binary: str,
        udid: str,
        developer_dir: str = "",
        *,
        hid: str = "auto",
        idle_key_frames: bool = True,
        ready_timeout_s: float | None = None,
    ) -> RunningNative:
        """A helper for this booted device, running with the Xcode at `developer_dir` and ready to answer."""

        def argv(socket: Path) -> tuple[str, ...]:
            return helper_argv(binary, udid, socket, parent=self._owner, hid=hid, idle_key_frames=idle_key_frames)

        return await self.launch(argv, udid, developer_dir, ready_timeout_s=ready_timeout_s)

    async def start_window(
        self,
        binary: str,
        udid: str,
        pid: int,
        *,
        window_id: int | None = None,
        accessibility: bool = True,
        overlay: bool = False,
    ) -> RunningNative:
        """A helper confined to one app PID and one of its windows -- drawing the agent over that window when
        `overlay` (only a helper that has ``mac-overlay`` among its features knows the flag)."""

        def argv(socket: Path) -> tuple[str, ...]:
            extra = ("--window-id", str(window_id)) if window_id is not None else ()
            if overlay:
                extra = (*extra, "--overlay", "on")
            return (
                binary,
                "window",
                "--pid",
                str(pid),
                "--socket",
                str(socket),
                "--parent-pid",
                str(self._owner),
                "--accessibility",
                "on" if accessibility else "off",
                *extra,
            )

        return await self.launch(argv, udid, "")

    async def start_capture(
        self, binary: str, target: CaptureTarget, *, wait_s: float, idle_key_frames: bool = True
    ) -> RunningNative:
        """A helper reading a cabled device's screen, ready to answer; it needs no Xcode."""

        def argv(socket: Path) -> tuple[str, ...]:
            idle = idle_key_frames
            return capture_argv(binary, target, socket, parent=self._owner, wait_s=wait_s, idle_key_frames=idle)

        return await self.launch(argv, target.udid, "", ready_timeout_s=wait_s)


#: How long rendering a recording may take at the least: a long recording as a GIF takes a while.
RENDER_TIMEOUT_S = 900.0
#: How long rendering may take besides, for each second the recording ran: its frames are drawn for all of it, however
#: long the screen stood still, and an hour-long recording takes far longer than the least.
RENDER_S_PER_RECORDED_S = 2.0


def render_timeout(duration_s: float) -> float:
    """How long rendering a recording that ran `duration_s` seconds may take before it is given up on."""
    return RENDER_TIMEOUT_S + RENDER_S_PER_RECORDED_S * max(0.0, duration_s)


async def render_recording(
    binary: str, job: Path, run: Runner | None = None, *, duration_s: float = 0.0
) -> dict[str, Any]:
    """What ``phonesimulator-helper render --job`` answers: the files it wrote, or -- under ``error`` -- why it did not.
    It may take as long as the recording, `duration_s` seconds of it, needs (`render_timeout`)."""
    argv = (binary, "render", "--job", str(job))
    limit = render_timeout(duration_s)
    code, out = await (run(argv) if run is not None else process.run(argv, timeout=limit))
    if code == process.TIMED_OUT and not out:
        return {"error": f"the native helper did not finish rendering within {limit:.0f}s"}
    try:
        answer = json.loads(out)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        return {"error": f"the native helper answered nothing readable (exit {code})"}
    if code != 0 and "error" not in answer:
        return {"error": f"the native helper failed (exit {code})"}
    return answer
