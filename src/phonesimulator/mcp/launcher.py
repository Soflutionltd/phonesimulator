# SPDX-License-Identifier: Apache-2.0
"""``phonesimulator mcp``: PhoneSimulator's tools for one project, over stdio, backed by the local daemon.

1. **The daemon**: asked whether it is up (``/healthz``) -- with a fresh nonce and no credential, and believed only when
   it proves it holds the admin token (`daemon.health`). When nothing answers, it is started detached and waited for,
   up to `HEALTH_WAIT_S`; when something else answers on its port, that is refused and sent nothing. A daemon of an
   older PhoneSimulator -- still running after the plugin was updated -- is stopped and this version's started in its
   place, so the tools the client is offered are this version's; its viewers and other clients reconnect by themselves.
2. **A token**: the CLI runs as the person who installed PhoneSimulator, so it reads the admin token and mints an agent
   token for this project's scope -- naming the folders its builds and installs may reach (``--root``). The token
   reaches the relay in its environment, never argv, and is revoked when the client goes.
3. **The relay** (`mcp.relay`), in this process, talking to ``/api/v1/agent``. It passes on the folders the client
   says it works in (its MCP roots), so a build runs in the one the agent is in -- the same project's git worktree,
   say -- when its token may build there (`build.checkouts`). A label for the session -- ``--label``, else
   ``PHONESIMULATOR_AGENT_LABEL`` -- goes along in ``X-PhoneSimulator-Label``, read from the relay's environment, never
   its argv, so viewers and other agents tell this session from another of the same client (`daemon.auth`).
4. **A lease** (`LeaseKeeper`): taken at the client's first tool call and renewed every `RENEW_S` while calls keep
   coming, so the reaper leaves the project's device alone between them. A client that has made none for
   ``device.agent_idle_minutes`` -- which each renewal's answer says, from the scope's settings in the daemon -- stops
   renewing, so an idle session does not keep a device, and the WebDriverAgent on a phone, up for ever; its next call
   takes the lease again. A token the daemon refuses -- revoked -- is not renewed again, and revoking it when the
   client goes lets the lease go at once.
5. **The daemon back** (`reviver`): a call that finds nothing listening -- the daemon stopped, or gone -- starts it
   again as step 1 does and is sent once more, its token still good. After ``phonesimulator stop --daemon`` the first
   such call only answers that a person stopped it, and the next starts it. Two relays starting a daemon at once start
   one: each start waits for the run folder's start lock. A daemon started again may listen on another port -- its
   config changed -- so where it listens is read again each time it is looked for (`daemon.json`, else the config), and
   the relay's calls follow it there once what answers proved it is this user's daemon (`follower`).
6. **A warm-up** (`warm_up`): once the token is made, the daemon is asked, on a thread of its own, to attach the
   project's simulator before the client's first call -- only when it is booted already (``agent.warm_up``,
   `DeviceManager.warm`) -- so that call does not wait for it. Nothing waits for the answer, and a failure is only
   logged. With ``--scope-from-roots``, each project's token is followed by a warm-up of its own.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import IO, Any
from urllib.parse import quote

from phonesimulator._version import __version__
from phonesimulator.build.checkouts import twin_in_main
from phonesimulator.daemon import health, lifecycle
from phonesimulator.daemon.lease import RENEW_S
from phonesimulator.mcp import relay
from phonesimulator.scope import Scope
from phonesimulator.storage.private import file_lock

HEALTH_WAIT_S = 10.0
#: The most folders above a project's that `ancestor_scopes` names: the daemon takes no more (`daemon.app`).
ANCESTORS_MAX = 32
#: How often a daemon being started is looked for: a refused connection on the loopback costs next to nothing, and a
#: daemon comes up in about a second, so the wait after it is ready stays short.
HEALTH_POLL_S = 0.05
REQUEST_TIMEOUT_S = 5.0
AGENT_PATH = "/api/v1/agent"
WARM_PATH = f"{AGENT_PATH}/warm"
URL_ENV, TOKEN_ENV, SCOPE_ENV = "PHONESIMULATOR_URL", "PHONESIMULATOR_TOKEN", "PHONESIMULATOR_SCOPE"
TOKEN_HEADER, SCOPE_HEADER, CLIENT_HEADER = (
    "X-PhoneSimulator-Token",
    "X-PhoneSimulator-Scope",
    "X-PhoneSimulator-Client",
)
ROOTS_HEADER = "X-PhoneSimulator-Roots"
#: The header a session's label goes in, and the variable that carries it to the relay -- and that a person or a tool
#: starting the client may set to name the session.
LABEL_HEADER, LABEL_ENV = "X-PhoneSimulator-Label", "PHONESIMULATOR_AGENT_LABEL"
#: The longest label passed on; the daemon keeps fewer characters still (`daemon.auth.LABEL_MAX`).
LABEL_MAX = 200
#: What a probe of the daemon's port found: this user's daemon, something else, or nothing listening.
OURS, OTHER, NOTHING = "ours", "other", "nothing"
#: What the lease route answers a token it will not take: unknown or revoked, or not an agent's or this scope's.
REFUSED_TOKEN = (401, 403)
#: How long a client may go without a tool call before its lease is no longer renewed, until a renewal's answer says
#: what the scope's ``device.agent_idle_minutes`` is.
AGENT_IDLE_S = 30 * 60.0
STOPPED_ON_PURPOSE = (
    "PhoneSimulator was stopped by `phonesimulator stop --daemon`, so this call was not made. Call again to start it, "
    "or reconnect this MCP server."
)

logger = logging.getLogger(__name__)


def version_of(server: object) -> tuple[int, ...] | None:
    """A PhoneSimulator version from what a daemon calls itself -- ``phonesimulator/2.0.0`` -- or None."""
    if not isinstance(server, str) or not server.startswith("phonesimulator/"):
        return None
    try:
        return tuple(int(part) for part in server.removeprefix("phonesimulator/").split("+")[0].split("."))
    except ValueError:
        return None


def older(server: object, mine: str = __version__) -> bool:
    """Whether a daemon calling itself `server` runs an older PhoneSimulator than this one. One that says no version is
    not called older: it is left as it is."""
    theirs, ours = version_of(server), version_of(f"phonesimulator/{mine}")
    return theirs is not None and ours is not None and theirs < ours


class DaemonUnavailable(Exception):
    """The daemon could not be reached or started, said so a person knows what to do."""


class NotTheDaemon(ValueError):
    """Something answered on the daemon's port without proving it is this user's daemon."""


class LeaseRefused(Exception):
    """The daemon refused an agent token's lease for the token itself -- revoked, or not an agent's."""


def impostor(url: str) -> str:
    return (
        f"something on {url} answered that is not your PhoneSimulator daemon, so nothing was sent to it: stop it, or "
        "move "
        "PhoneSimulator to another port with `phonesimulator config set server.port <port>`"
    )


class DaemonClient:
    """The local daemon, as the CLI talks to it: a credential goes only to a listener that proved it is the daemon.

    The CLI holds the admin token, and the daemon proves it holds that too. A host holds only a scoped token, so it
    names the token's id (`token_id`) and the daemon proves it knows that token's digest instead.
    """

    def __init__(
        self, url: str, token: str, *, token_id: str | None = None, opener: relay.Opener | None = None
    ) -> None:
        self.url = url.rstrip("/")
        self._token = token
        self._token_id = token_id
        self._open = opener or relay.direct_opener()
        #: The URL whose listener last proved it is this user's daemon; a credential goes nowhere else.
        self._proven: str | None = None
        #: What the daemon called itself when it last proved it is this user's: ``phonesimulator/<version>``.
        self.server: str | None = None

    def move(self, url: str) -> None:
        """Look for the daemon at `url` from now on -- one started again may listen on another port. What answers there
        proves itself before it is sent a credential."""
        self.url = url.rstrip("/")

    def _send(
        self,
        method: str,
        path: str,
        payload: object,
        headers: Mapping[str, str],
        url: str,
        timeout: float = REQUEST_TIMEOUT_S,
        *,
        enveloped: bool = True,
    ) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{url}{path}", data=data, method=method, headers={"Content-Type": "application/json", **headers}
        )
        with self._open(request, timeout) as response:
            answer = json.loads(response.read().decode("utf-8"))
        if not enveloped:
            # A tool's result, as the agent routes answer it: no envelope around it.
            return answer
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            raise ValueError(f"the daemon answered {path} with something unexpected")
        return answer.get("data")

    def probe(self) -> str:
        """`OURS`, `OTHER` or `NOTHING`: a fresh nonce and no credential, so a listener that is not the daemon learns
        nothing it could use."""
        return self._probe(self.url)

    def _probe(self, url: str) -> str:
        nonce = health.new_nonce()
        asked = f"/healthz?nonce={nonce}" + (f"&token_id={quote(self._token_id, safe='')}" if self._token_id else "")
        found = OTHER
        try:
            data = self._send("GET", asked, None, {}, url)
        except (urllib.error.HTTPError, ValueError):
            data = None  # something answered, and not as the daemon does
        except (urllib.error.URLError, OSError):
            data, found = None, NOTHING
        if isinstance(data, dict):
            if self._token_id is None:
                ours = health.proves(self._token, nonce, data.get("proof"))
            else:
                ours = health.token_proves(self._token, nonce, data.get("token_proof"))
            if ours:
                server = data.get("server")
                self.server = server if isinstance(server, str) else None
                found = OURS
        self._proven = url if found == OURS else None
        return found

    def healthy(self) -> bool:
        return self.probe() == OURS

    def request(
        self,
        method: str,
        path: str,
        payload: object = None,
        *,
        token: str | None = None,
        timeout: float = REQUEST_TIMEOUT_S,
        enveloped: bool = True,
    ) -> Any:
        """A request with a credential, sent only to a listener that has proved it is this user's daemon -- answered
        within `timeout` seconds; with `enveloped` off, its body is the answer, as a tool's result is."""
        url = self.url
        if self._proven != url:
            found = self._probe(url)
            if found == NOTHING:
                raise urllib.error.URLError(f"nothing answers at {url}")
            if found == OTHER:
                raise NotTheDaemon(impostor(url))
        try:
            auth = {"Authorization": f"Bearer {token or self._token}"}
            return self._send(method, path, payload, auth, url, timeout, enveloped=enveloped)
        except (urllib.error.URLError, OSError):
            # The daemon may have gone; whatever answers on the port next must prove itself again.
            self._proven = None
            raise

    def admin(self, method: str, path: str, payload: object = None, *, timeout: float = REQUEST_TIMEOUT_S) -> Any:
        """A request with the admin token, answering its data. Raises `DaemonUnavailable` with what the daemon said."""
        try:
            return self.request(method, path, payload, timeout=timeout)
        except NotTheDaemon as exc:
            raise DaemonUnavailable(str(exc)) from exc
        except urllib.error.HTTPError as exc:
            raise DaemonUnavailable(f"the daemon refused {path}: {relay.refusal(exc)}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise DaemonUnavailable(f"the daemon could not be reached: {exc}") from exc

    def get(self, path: str) -> Any:
        return self.admin("GET", path)

    def post(self, path: str, payload: object) -> Any:
        return self.admin("POST", path, payload)

    def put(self, path: str, payload: object) -> Any:
        return self.admin("PUT", path, payload)

    def mint_agent_token(self, scope_id: str, roots: Sequence[str], label: str) -> tuple[str, str]:
        """A new agent token for this scope: its id, and the token."""
        data = self.post(
            "/api/v1/admin/tokens", {"kind": "agent", "scopes": [scope_id], "roots": list(roots), "label": label}
        )
        return str(data["id"]), str(data["token"])

    def call_tool(
        self, token: str, name: str, arguments: Mapping[str, Any], *, timeout: float = REQUEST_TIMEOUT_S
    ) -> Mapping[str, Any]:
        """Call one tool as the agent this token is for, answering its result. Raises `DaemonUnavailable` with what the
        daemon said when it refused the call itself."""
        try:
            call = {"name": name, "arguments": dict(arguments)}
            answer = self.request("POST", f"{AGENT_PATH}/call", call, token=token, timeout=timeout, enveloped=False)
        except NotTheDaemon as exc:
            raise DaemonUnavailable(str(exc)) from exc
        except urllib.error.HTTPError as exc:
            raise DaemonUnavailable(f"the daemon refused {name}: {relay.refusal(exc)}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise DaemonUnavailable(f"the daemon could not be reached: {exc}") from exc
        if not isinstance(answer, Mapping):
            raise DaemonUnavailable(f"the daemon answered {name} with no result")
        return answer

    def inherit(self, scope_id: str, source_id: str) -> str | None:
        """Give a scope with no device yet another scope's device; None when it was given none, or this daemon is too
        old to know how."""
        try:
            data = self.post(f"/api/v1/admin/scopes/{quote(scope_id, safe='')}/inherit", {"source": source_id})
        except DaemonUnavailable:
            return None
        udid = data.get("udid") if isinstance(data, Mapping) else None
        return udid if isinstance(udid, str) else None

    def adopt(self, scope_id: str, ancestors: Sequence[str]) -> str | None:
        """Give a scope with no device yet the device of the nearest of `ancestors` that has one; None when it was
        given none, or this daemon is too old to know how."""
        try:
            data = self.post(f"/api/v1/admin/scopes/{quote(scope_id, safe='')}/adopt", {"ancestors": list(ancestors)})
        except DaemonUnavailable:
            return None
        udid = data.get("udid") if isinstance(data, Mapping) else None
        return udid if isinstance(udid, str) else None

    def revoke(self, token_id: str) -> None:
        """Stop the daemon accepting a token; a daemon already gone has nothing to revoke."""
        try:
            self.request("DELETE", f"/api/v1/admin/tokens/{token_id}")
        except (urllib.error.URLError, OSError, ValueError):
            return

    def lease(self, token: str) -> Mapping[str, Any] | None:
        """Renew an agent token's lease on its scope, answering what the daemon said -- or None when it could not be
        reached. Raises `LeaseRefused` when the daemon refused the token itself: renewing it again is no use."""
        try:
            answer = self.request("POST", f"{AGENT_PATH}/lease", {}, token=token)
        except urllib.error.HTTPError as exc:
            if exc.code in REFUSED_TOKEN:
                raise LeaseRefused(relay.refusal(exc)) from exc
            return None
        except (urllib.error.URLError, OSError, ValueError):
            return None
        return answer if isinstance(answer, dict) else {}

    def warm(self, token: str) -> str | None:
        """Ask the daemon to get this agent token's scope's simulator ready before its first call
        (`DeviceManager.warm`), answering what it did -- ``warming``, ``running`` or ``skipped`` -- or None when it
        could not be asked: a daemon that is gone, refuses, or is too old to know how. Never raises."""
        try:
            data = self.request("POST", WARM_PATH, {}, token=token)
        except (NotTheDaemon, urllib.error.URLError, OSError, ValueError) as exc:
            logger.debug("the daemon was not asked to warm up: %s", exc)
            return None
        outcome = data.get("warm") if isinstance(data, Mapping) else None
        reason = data.get("reason") if isinstance(data, Mapping) else None
        logger.debug("warm-up: %s%s", outcome, f" ({reason})" if reason else "")
        return outcome if isinstance(outcome, str) else None

    def renew_lease(self, token: str, scope_id: str) -> bool:
        """Whether the lease was renewed."""
        try:
            return self.lease(token) is not None
        except LeaseRefused:
            return False


def ensure_daemon(
    client: DaemonClient,
    start: Callable[[], object],
    *,
    wait_s: float = HEALTH_WAIT_S,
    poll_s: float = HEALTH_POLL_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    retire: Callable[[], object] | None = None,
    locate: Callable[[], str] | None = None,
) -> None:
    """This user's daemon, running: started when nothing answers, and waited for. Something else on its port is
    refused rather than started over or trusted. With `retire`, a daemon of an older PhoneSimulator is stopped by it and
    this version's started instead; a newer one is used as it is. With `locate`, the daemon is looked for each time
    where it says the daemon listens now: one started again may have read another port."""

    def look() -> str:
        if locate is not None:
            client.move(locate())
        return client.probe()

    found = look()
    if found == OURS and retire is not None and older(client.server):
        retire()
        deadline = clock() + wait_s
        while (found := look()) == OURS:
            if clock() >= deadline:
                raise DaemonUnavailable(
                    f"the older PhoneSimulator daemon ({client.server}) did not stop within {wait_s:g}s; stop it, and "
                    "this version starts in its place"
                )
            sleep(poll_s)
    if found == OURS:
        return
    if found == OTHER:
        raise DaemonUnavailable(impostor(client.url))
    start()
    deadline = clock() + wait_s
    while (found := look()) != OURS:
        if found == OTHER:
            raise DaemonUnavailable(impostor(client.url))
        if clock() >= deadline:
            raise DaemonUnavailable(
                f"the PhoneSimulator daemon did not start within {wait_s:g}s; run `phonesimulator serve` to see why"
            )
        sleep(poll_s)


def starting(run_dir: Path | None) -> contextlib.AbstractContextManager[None]:
    """The run folder's start lock, held while a daemon is found or started; nothing without a run folder."""
    return contextlib.nullcontext() if run_dir is None else file_lock(run_dir / lifecycle.START_LOCK_FILE)


def reviver(
    client: DaemonClient,
    start: Callable[[], object],
    run_dir: Path | None = None,
    locate: Callable[[], str] | None = None,
) -> relay.Revive:
    """What the relay asks when a call finds nothing listening: the daemon started again, as on first launch, and None
    -- or why not. A daemon a person stopped (`lifecycle.mark_stopped`) is said to be stopped, once for each stop,
    before a call starts it again. With `locate`, the daemon is looked for where it listens now (`ensure_daemon`), so
    a relay that waited for another's start finds the daemon that one started, on whatever port it listens."""
    told: set[str] = set()

    def revive() -> str | None:
        mark = lifecycle.stopped_mark(run_dir) if run_dir is not None else None
        if mark is not None and mark not in told:
            told.add(mark)
            return STOPPED_ON_PURPOSE
        try:
            with starting(run_dir):
                ensure_daemon(client, start, locate=locate)
        except DaemonUnavailable as exc:
            return f"The PhoneSimulator daemon is not running, and could not be started again: {exc}"
        return None

    return revive


def follower(client: DaemonClient, locate: Callable[[], str]) -> relay.Locate:
    """Where the relay's calls go now: the agent routes of the daemon where `locate` says it listens, once what answers
    there proved it is this user's daemon -- else None, and calls stay where they went."""

    def where() -> str | None:
        client.move(locate())
        return client.url + AGENT_PATH if client.healthy() else None

    return where


class LeaseKeeper:
    """The scope's lease, held while the client is at work: taken at its first tool call, renewed every `every_s` while
    calls come within the scope's ``device.agent_idle_minutes`` of the last, and left to lapse after. `run` is the
    thread that renews it; the relay says when a call is handed on (`called`)."""

    def __init__(
        self,
        client: DaemonClient,
        token: str,
        *,
        every_s: float = RENEW_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._token = token
        self._every_s = every_s
        self._clock = clock
        #: How long after a call the lease is still renewed: the scope's setting, once a renewal has said it.
        self.idle_s = AGENT_IDLE_S
        self._last_call: float | None = None
        #: When it is renewed next while calls come; at once the first time.
        self._due = 0.0
        self._stopped = False
        self._wake = threading.Condition()

    def called(self) -> None:
        """A tool call was handed on: the lease is held from now -- taken at once when it was not."""
        with self._wake:
            self._last_call = self._clock()
            self._wake.notify_all()

    def stop(self) -> None:
        with self._wake:
            self._stopped = True
            self._wake.notify_all()

    def wait_s(self) -> float | None:
        """How long until the lease is renewed next: 0 for now, or None when it is not until another call comes --
        none yet, or none for `idle_s`."""
        now = self._clock()
        if self._last_call is None or now - self._last_call >= self.idle_s:
            return None
        return max(0.0, self._due - now)

    def renew(self) -> bool:
        """Renew it now, learning the scope's idle window from the answer. False once the daemon refused the token --
        revoked -- so it is not renewed again; a daemon that could not be reached is asked again next time."""
        try:
            answer = self._client.lease(self._token)
        except LeaseRefused:
            return False
        idle_s = answer.get("agent_idle_s") if answer is not None else None
        if isinstance(idle_s, (int, float)) and not isinstance(idle_s, bool) and idle_s > 0:
            self.idle_s = float(idle_s)
        self._due = self._clock() + self._every_s
        return True

    def run(self) -> None:
        """Hold the lease as calls come, until `stop` -- or until the daemon refuses the token."""
        while True:
            with self._wake:
                while not self._stopped and (wait := self.wait_s()) != 0:
                    self._wake.wait(wait)
                if self._stopped:
                    return
            if not self.renew():
                return


def warm_up(client: DaemonClient, token: str, name: str = "phonesimulator-warm") -> threading.Thread:
    """Ask the daemon, on a thread of its own, to get the token's scope's simulator ready before the client's first
    call (`DaemonClient.warm`): nothing waits for it, and whatever it answers -- or fails with -- changes nothing."""

    def ask() -> None:
        try:
            client.warm(token)
        except Exception:
            # Only ever a head start: whatever went wrong, the first call brings the device up as it always did.
            # Never fatal to the session it speeds up, but never silent either: said where a person looks.
            logger.warning("the warm-up failed", exc_info=True)

    thread = threading.Thread(target=ask, name=name, daemon=True)
    thread.start()
    return thread


def session_label(given: str | None, env: Mapping[str, str]) -> str:
    """The label this session goes by: the one given with ``--label``, else ``PHONESIMULATOR_AGENT_LABEL``, on one line;
    empty for none."""
    label = given if given is not None and given.strip() else env.get(LABEL_ENV, "")
    return " ".join(label.split())[:LABEL_MAX]


def relay_argv(*, labelled: bool = False, roots_meta: str | None = None) -> list[str]:
    """The relay's flags. A labelled session's relay also sends ``X-PhoneSimulator-Label``, from its environment; with
    `roots_meta`, it reads a call's folders from that ``_meta`` key."""
    label = ["--header", f"{LABEL_HEADER}={LABEL_ENV}"] if labelled else []
    meta = ["--roots-meta", roots_meta] if roots_meta else []
    return [
        *label,
        *meta,
        "--url-env",
        URL_ENV,
        "--header",
        f"{TOKEN_HEADER}={TOKEN_ENV}",
        "--header",
        f"{SCOPE_HEADER}={SCOPE_ENV}",
        "--client-header",
        CLIENT_HEADER,
        "--roots-header",
        ROOTS_HEADER,
        "--server-version",
        __version__,
    ]


def adopt_main_device(client: DaemonClient, scope: Scope, folder: Path, *, home: Path | None = None) -> str | None:
    """Give `folder`'s scope -- if it has no device yet -- a device it should share rather than a new blank one being
    created and booted for it: in a git worktree, the device of the same folder in the main checkout; elsewhere, the
    device of the nearest folder above it that has one (`ancestor_scopes`, ``device.inherit_parent``). Answers the
    UDID it was given, or None."""
    twin = twin_in_main(folder)
    if twin is not None:
        return client.inherit(scope.id, Scope.for_folder(twin).id)
    ancestors = ancestor_scopes(folder, Path.home() if home is None else home)
    return client.adopt(scope.id, [ancestor.id for ancestor in ancestors]) if ancestors else None


def ancestor_scopes(folder: Path, home: Path) -> list[Scope]:
    """The scopes of the folders above `folder`, nearest first, that a device may be taken from: never the home folder
    or a folder above it -- a session once started there would hand its device to every project -- and at most
    `ANCESTORS_MAX`."""
    real, home = folder.resolve(), home.resolve()
    barred = {home, *home.parents}
    found = [Scope.for_folder(parent) for parent in real.parents if parent not in barred and parent != parent.parent]
    return found[:ANCESTORS_MAX]


class ProjectTokens:
    """One agent token for each project a shared relay is called from (``phonesimulator mcp --scope-from-roots``): a
    client that serves several sessions -- a hub that starts one server for all of them -- names each call's folder, and
    the call acts for that folder's project, as `phonesimulator mcp` started there would: its device, its settings, its
    builds, and an agent of its own for the other agents to see. Each token is made at the first call from its project
    -- a git worktree given its main checkout's device first (`adopt_main_device`), and its simulator warmed up after
    (`warm_up`) -- holds its lease while calls come, and is revoked when the relay closes."""

    def __init__(self, client: DaemonClient, label: str, *, every_s: float = RENEW_S) -> None:
        self._client = client
        self._label = label
        self._every_s = every_s
        self._lock = threading.Lock()
        self._made: dict[str, tuple[str, str, LeaseKeeper, threading.Thread]] = {}

    def headers(self, folder: str, path: str) -> Mapping[str, str]:
        """The token and scope a request from `folder` goes with; a tool call renews its project's lease."""
        root = Path(folder)
        scope = Scope.for_folder(root)
        with self._lock:
            made = self._made.get(scope.id)
            if made is None:
                try:
                    adopt_main_device(self._client, scope, root)
                    token_id, token = self._client.mint_agent_token(scope.id, [str(root)], self._label)
                except DaemonUnavailable as exc:
                    # Said as the call's failure, never sent with another project's token.
                    raise ValueError(f"no agent token could be made for {scope.label}: {exc}") from exc
                lease = LeaseKeeper(self._client, token, every_s=self._every_s)
                keeper = threading.Thread(target=lease.run, name=f"phonesimulator-lease-{scope.id}", daemon=True)
                keeper.start()
                made = self._made[scope.id] = (token_id, token, lease, keeper)
                warm_up(self._client, token, f"phonesimulator-warm-{scope.id}")
        _token_id, token, lease, _keeper = made
        if path == relay.CALL_PATH.strip("/"):
            lease.called()
        return {TOKEN_HEADER: token, SCOPE_HEADER: scope.id}

    def close(self) -> None:
        """Let every project's lease lapse and revoke its token."""
        with self._lock:
            made, self._made = list(self._made.values()), {}
        for token_id, _token, lease, keeper in made:
            lease.stop()
            keeper.join(timeout=REQUEST_TIMEOUT_S)
            self._client.revoke(token_id)


@contextlib.contextmanager
def terminated_as_exit() -> Iterator[None]:
    """While serving, SIGTERM -- what a proxy or ``kill`` sends to end a server -- ends it as closing stdin does, so its
    token is revoked and the devices it held are let go at once rather than kept for a dead process. Only the main
    thread can set a handler; elsewhere nothing changes."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def leave(_signum: int, _frame: object) -> None:
        raise SystemExit(0)

    previous = signal.signal(signal.SIGTERM, leave)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def run(
    scope: Scope,
    roots: Sequence[Path],
    *,
    client: DaemonClient,
    start_daemon: Callable[[], object],
    retire_daemon: Callable[[], object] | None = None,
    env: Mapping[str, str] | None = None,
    stdin: IO[str] | None = None,
    stdout: IO[str] | None = None,
    every_s: float = RENEW_S,
    opener: relay.Opener | None = None,
    run_dir: Path | None = None,
    locate_daemon: Callable[[], str] | None = None,
    label: str | None = None,
    home: Path | None = None,
    scope_from_roots: bool = False,
    roots_meta: str | None = None,
) -> int:
    """Serve MCP for this scope until the client closes stdin. With `home` -- the folder the scope was made for -- a git
    worktree's scope with no device yet is given its main checkout's (`adopt_main_device`). `label` names the session,
    else ``PHONESIMULATOR_AGENT_LABEL`` does (`session_label`). With `scope_from_roots`, each call acts for the project
    of the folder the client names for it -- in its ``_meta`` under `roots_meta`, or its roots -- with a token of that
    project's own (`ProjectTokens`); a call that names none acts for `scope`. With `run_dir`, a daemon is started under
    its start lock, and one a person stopped is said to be (`reviver`). With `locate_daemon` -- the daemon's URL as its
    run folder and config say now -- the daemon is followed to another port when it is started again on one."""
    with starting(run_dir):
        ensure_daemon(client, start_daemon, retire=retire_daemon, locate=locate_daemon)
    if home is not None:
        adopt_main_device(client, scope, home)
    # From before its token is made, SIGTERM ends the server through the `finally` that revokes it.
    stack = contextlib.ExitStack()
    stack.enter_context(terminated_as_exit())
    token_label = f"phonesimulator mcp (pid {os.getpid()})"
    try:
        token_id, token = client.mint_agent_token(scope.id, [str(root) for root in roots], token_label)
    except BaseException:
        stack.close()
        raise
    lease = LeaseKeeper(client, token, every_s=every_s)
    keeper = threading.Thread(target=lease.run, name="phonesimulator-lease", daemon=True)
    keeper.start()
    warm_up(client, token)
    projects = ProjectTokens(client, token_label, every_s=every_s) if scope_from_roots else None
    try:
        environment = os.environ if env is None else env
        named = session_label(label, environment)
        relay_env = {
            **environment,
            URL_ENV: client.url + AGENT_PATH,
            TOKEN_ENV: token,
            SCOPE_ENV: scope.id,
            **({LABEL_ENV: named} if named else {}),
        }
        revive = reviver(client, start_daemon, run_dir, locate_daemon)
        locate = follower(client, locate_daemon) if locate_daemon is not None else None
        return relay.main(
            relay_argv(labelled=bool(named), roots_meta=roots_meta),
            env=relay_env,
            stdin=stdin,
            stdout=stdout,
            opener=opener,
            revive=revive,
            locate=locate,
            on_call=lease.called,
            per_root=projects.headers if projects is not None else None,
        )
    finally:
        if projects is not None:
            projects.close()
        lease.stop()
        keeper.join(timeout=REQUEST_TIMEOUT_S)
        # Revoking the token lets go of its lease too, so the device can idle out without waiting for it to lapse.
        client.revoke(token_id)
        stack.close()
