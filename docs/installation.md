# Installation

## Requirements

| | Needed for |
|---|---|
| A Mac with Apple Silicon and a logged-in desktop session | Simulators; they do not show over SSH |
| Xcode 26 or later, with an iOS runtime | Everything (`xcode-select -p` names the one used) |
| [uv](https://docs.astral.sh/uv/) | Installing and running PhoneSimulator (Python 3.10 or later) |
| idb_companion 1.5, optional | Another way to touch the screen and read it; PhoneSimulator's own helper needs no install |
| An iPhone or iPad in Developer Mode, optional | A [real device](real-devices.md); touching it needs WebDriverAgent, built with your own development team |

[Compatibility](compatibility.md) has the details.

## Install PhoneSimulator

As a command on your `PATH` (recommended), from [PyPI](https://pypi.org/project/phonesimulator/):

```sh
uv tool install phonesimulator==3.13.0
```

Or run it without installing, as MCP client configurations do:

```sh
uvx --from phonesimulator==3.13.0 phonesimulator doctor
```

Or from the repository's default branch, built from source:

```sh
uv tool install git+https://github.com/Soflutionltd/phonesimulator
```

An install from git is not pinned to a release and has no prebuilt helper: see [The native helper](#the-native-helper).
There is no Homebrew formula.

Or as a library in a Python project that embeds it (see [Python host applications](embedding/python-fastapi.md)):

```sh
uv add "git+https://github.com/Soflutionltd/phonesimulator"
```

The viewer's page is built into the package, so none of these needs Node.

## The native helper

PhoneSimulator touches, reads and streams a simulator's screen with its own helper, the app PhoneSimulator Helper
(`PhoneSimulator Helper.app`, whose program is `phonesimulator-helper`; [Connectors](connectors.md#native)). The wheel on PyPI carries it, built for both Mac architectures, so `uv tool
install phonesimulator` and `uvx --from phonesimulator==<version>` need nothing more. The helper in the wheel is signed ad
hoc: it has no Developer ID signature and is not notarized. An install without it (one from
`git+https://github.com/...`, or a git checkout) builds it once with the Xcode it uses:

```sh
phonesimulator helper build     # a minute or two; kept in the state folder, under helpers/
phonesimulator helper status    # which helper PhoneSimulator runs, and whether it fits this PhoneSimulator
```

Until then `phonesimulator doctor` says so, and `auto` uses idb_companion if it is there, or simctl, view-only.

PhoneSimulator runs the helper from one place, `~/Library/Application Support/PhoneSimulator/helper/PhoneSimulator
Helper.app`, which every version replaces in a single rename; that is the app to allow in System Settings when macOS
apps are driven ([macOS apps](macos.md#setup)). `phonesimulator helper request` asks macOS for those permissions.

## idb_companion, optionally

```sh
brew install facebook/fb/idb-companion
```

PhoneSimulator finds it on `PATH` or where Homebrew puts it; set `connectors.idb.companion_path` for anywhere else. `auto`
uses it when the native helper cannot be used, and `connectors.preferred = "idb"` always. Check with
`phonesimulator doctor`.

## The viewer library, for your own pages

The viewer is [on npm](https://www.npmjs.com/package/@soflution/phonesimulator) as `@soflution/phonesimulator`:

```sh
npm install @soflution/phonesimulator@3.13.0
```

See [the web component](embedding/web-component.md).

## Where files live

| Folder | Holds | Moved by |
|---|---|---|
| `~/Library/Application Support/PhoneSimulator` | `config.toml`, the admin token, `tokens.json` (digests only), remembered devices, build results, the helpers built here (`helpers/`), WebDriverAgent's source and builds (`wda/`) | `PHONESIMULATOR_STATE_DIR` |
| `~/Library/Application Support/PhoneSimulator/claims` | Which process uses which device, shared by every PhoneSimulator on the Mac | `PHONESIMULATOR_CLAIMS_DIR` |
| `~/.phonesimulator/run` | `daemon.json`, the native helpers' and idb_companion's sockets and pid files (kept short: a socket path may have 104 bytes), and `device-changes.json`, what PhoneSimulator changed on a device and has yet to put back | `PHONESIMULATOR_RUN_DIR` |
| `~/Library/Logs/PhoneSimulator` | The daemon's, the native helpers' and the companions' logs | `PHONESIMULATOR_LOG_DIR` |
| `~/Movies/PhoneSimulator` | [Recordings](recording.md) | `recording.folder` |

`PHONESIMULATOR_CONFIG` points at a different `config.toml`. Every folder is private to your user.

## Update

Installs are pinned to a version, so an update is the same command with the new one:

```sh
uv tool install phonesimulator==<new version>
```

It replaces the installed version (`uv tool upgrade` does not move an install pinned with `==`). Change the version
in your MCP client configurations too (`phonesimulator==<new version>`), then restart the daemon with
`phonesimulator stop --daemon --force`: a running daemon keeps the old version until then.

## Uninstall

The [README](../README.md#uninstall) lists every step: what to remove from devices first, the daemon, the MCP entry,
the package, its folders, the simulators it created and the recordings.
