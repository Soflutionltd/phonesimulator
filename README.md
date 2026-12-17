<!-- mcp-name: io.github.Soflutionltd/phonesimulator -->

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/brand/phonesimulator-logo-dark.svg">
    <img src="docs/media/brand/phonesimulator-logo.svg" alt="PhoneSimulator" width="520">
  </picture>
</h1>

**An MCP server and a local viewer that let an AI coding agent see and drive iOS Simulators, cabled iPhones and
iPads, Android emulators and phones, and macOS apps. It runs on a Mac with Xcode.**

[![PyPI](https://img.shields.io/pypi/v/phonesimulator?label=PyPI)](https://pypi.org/project/phonesimulator/)
[![CI](https://github.com/Soflutionltd/phonesimulator/actions/workflows/ci.yml/badge.svg)](https://github.com/Soflutionltd/phonesimulator/actions/workflows/ci.yml)
[![License: source available](https://img.shields.io/badge/license-source%20available-blue.svg)](LICENSE)

<img src="docs/media/hero.gif" width="100%"
  alt="A Claude Code session driving a calendar app on an iPhone 17 simulator in the viewer: it opens an event, scrolls
through its notes, then fills in and saves a new one, the agent's cursor gliding to each spot before it taps">

*Recorded on 17 September 2026 with an earlier build, when the tool was still named SimMirror (`sim-mirror`), which
is the name the terminal shows. Sped up four times.*

PhoneSimulator is a local [MCP](https://modelcontextprotocol.io) server published by Soflution. Connected to an MCP
client (Claude Code, Codex, Cursor or another), it gives the agent up to 12 tools: read the screen as text, take
screenshots, tap and type, install and launch apps, record the screen and, when you switch it on, build and test a
project. A page served on `127.0.0.1` shows the device live and draws each of the agent's gestures.

PhoneSimulator includes software from SimMirror by Andrew Kochulab (Apache-2.0), modified by Soflution: see
[NOTICE](NOTICE). Screenshots in the documentation still show the names SimMirror and `sim-mirror`. The published
project was called Simtrail from 3.9.0 to 3.11.8 and Rocketwright in 3.12.0 and 3.12.1. The `simtrail` command still
works. The [changelog](CHANGELOG.md) says what an older install keeps.

## Is it for you?

- **Yes, if you build an iOS, Android, Flutter or macOS app on a Mac with an AI coding agent** and want the agent to
  open the app, read its screens, walk a flow and report what it saw, while you watch in a browser tab.
- **Yes, if you want that from any MCP client.** The server speaks MCP over stdio. Only Claude Code with
  `claude mcp add` was checked end to end by the maintainer. Codex, Cursor and the Claude Code plugin are marked
  "expected" in [Compatibility](docs/compatibility.md).
- **Probably not, if you need a test runner for CI.** PhoneSimulator needs a logged-in desktop session on a Mac,
  simulators do not show over SSH, and there is no cloud device farm. Saved flows (`sim_flow`) replay steps. They
  are not an assertion framework.
- **Probably not, if you only target Android and have no Mac.** The daemon and the helper are macOS programs.
- **Not for an Intel Mac.** The helper is compiled for both architectures, but nothing was ever run on an Intel
  Mac and [Compatibility](docs/compatibility.md) lists it as unsupported (Xcode 27 and idb_companion 1.5 are Apple
  Silicon only).

Requirements:

| | Needed for |
|---|---|
| An Apple Silicon Mac with a logged-in desktop session | Everything |
| macOS 26 | The only version checked (26.6.2). The helper is built for macOS 14 or later, but macOS 14 was not tested, and macOS 15 with Xcode 16.4 is expected to work view-only and was not checked |
| Xcode 26 or later, with an iOS runtime | Simulators and real iOS devices |
| [uv](https://docs.astral.sh/uv/) (Python 3.10 or later) | Installing and running the package |
| An iPhone or iPad in Developer Mode, and an Apple development team | Optional: a real device. Touch needs WebDriverAgent, built on your Mac and signed with your team |
| The Android SDK | Optional: Android emulators and phones |

## Before you install

- **License.** Source available ([LICENSE](LICENSE), [NOTICE](NOTICE),
  [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)).
- **What gets installed.** One Python package from [PyPI](https://pypi.org/project/phonesimulator/) with seven
  direct dependencies (FastAPI, uvicorn, grpclib, protobuf, tomlkit, Pillow, and tomli on Python 3.10). The macOS
  wheel carries a native helper, the app `PhoneSimulator.app` (its program `phonesimulator-helper`), built for
  arm64 and x86_64. The helper is signed ad hoc.
  It is not signed with a Developer ID and it is not notarized. The wheel is published from GitHub Actions with
  PyPI Trusted Publishing and carries a provenance attestation.
- **What runs in the background.** `phonesimulator mcp` starts a daemon on `127.0.0.1`, port 7466 by default (`server.port`), when none is running.
  The daemon is detached from the client and keeps running after the client quits. It stops with
  `phonesimulator stop --daemon` (add `--force` when other projects still use it), a signal or a restart of the Mac.
  It installs no launch agent, login item or scheduled job. A device nobody uses is shut down after 15 minutes by
  default (`device.idle_minutes`), or 30 minutes after the last tool call while an agent's client is still
  connected (`device.agent_idle_minutes`). To keep the simulator used last booted instead, set
  `device.keep_booted` ([Fast start](#fast-start)). The daemon itself has
  no idle exit.
- **No automatic update, with one exception.** PhoneSimulator does not check for new versions. An MCP entry that
  runs `uvx --from git+https://github.com/Soflutionltd/phonesimulator` is not pinned: it runs whatever the default
  branch holds when uv resolves it. The Claude Code plugin uses that entry. Pin a version if you want to choose
  when you update ([Install](#install)).
- **What an agent can do with it.** With the default settings an agent can:
  - boot, restart and shut down the simulator of its project, and choose another simulator, a cabled iPhone or iPad,
    an Android emulator or phone, or a running macOS app;
  - read the screen as text and as screenshots, tap, type, swipe and press hardware buttons;
  - install a built app from the project folder, launch and terminate apps, open URLs on the device and read device
    logs;
  - record the screen to `~/Movies/PhoneSimulator` and save screenshots in the project folder.
- **What is off until you turn it on.**
  - `build.tools` (off): `sim_build_run`, `sim_test` and `sim_flutter` run `xcodebuild`, the project's Gradle
    wrapper or `flutter` in the project folder. Those run the project's own build scripts.
  - `login.sources` (empty): `sim_login` types a login from 1Password, Bitwarden or the macOS Keychain into an app.
  - `agent.observe` (off): refuses taps on controls that read like Delete, Save, Send or Sign out unless the call
    confirms it.
- **What protects you, and what does not.**
  - PhoneSimulator has no confirmation step of its own for a tool call. The gate is the tool-permission prompt of
    your MCP client.
  - The daemon listens on loopback only, checks the `Host` and `Origin` headers, and requires a token for its API
    and for the screen stream ([Security](docs/security.md)).
  - An agent is limited to the device of its project (its "scope") and to the folders its token names. There are
    exceptions, listed under [Known limits](#known-limits).
  - **macOS app targets are on by default** (`mac.apps.enabled`). An agent can choose any running app that has a
    Dock icon, and quit and relaunch it with launch arguments of its choice. Reading the app's window and clicking
    or typing in it also need the Screen Recording and Accessibility permissions, which only you can grant to the
    helper, shown as PhoneSimulator: macOS prompts for them the first time (`phonesimulator helper request`
    asks again, [macOS apps](docs/macos.md)). If you do not need macOS apps, turn them off: `phonesimulator config set mac.apps.enabled false`.
  - A real iPhone is usually someone's own phone. An agent can switch to a cabled device while
    `real_devices.agents_choose` is on (the default).
  - Observe mode catches slips. It does not stop an agent that sets `confirm: true`, and it does not cover
    `sim_app` or `sim_device`.
- **One maintainer, and no audit by an outside firm.** The public history starts on 24 November 2026. The automated
  tests use fakes for simulators, devices and build tools. What was checked on real hardware, and when, is in
  [Compatibility](docs/compatibility.md). [SECURITY.md](SECURITY.md) lists the weaknesses known today.

## Install

All commands below install version 3.13.0 from PyPI. The same package is listed in the official
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.Soflutionltd/phonesimulator`.

### The command

```sh
uv tool install phonesimulator==3.13.0
phonesimulator doctor
```

`doctor` checks Xcode, the runtimes and the helper, then taps a simulator to prove that input works.

### Claude Code

```sh
claude mcp add phonesimulator -- uvx --from phonesimulator==3.13.0 phonesimulator mcp
```

Or, as a plugin (the tools, four skills and `/phonesimulator:open`):

```
/plugin marketplace add Soflutionltd/phonesimulator
/plugin install phonesimulator@phonesimulator
```

The plugin is not pinned and does not use PyPI: it runs
`uvx --from git+https://github.com/Soflutionltd/phonesimulator phonesimulator mcp`, which builds the default branch
from source. A build from source has no prebuilt helper. Run
`uvx --from git+https://github.com/Soflutionltd/phonesimulator phonesimulator helper build` once: it compiles the
helper with your Xcode. Until then a simulator is view-only, unless idb_companion is installed.

### Cursor

In the project's `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "phonesimulator": {
      "command": "uvx",
      "args": ["--from", "phonesimulator==3.13.0", "phonesimulator", "mcp"]
    }
  }
}
```

### Codex

In `~/.codex/config.toml`:

```toml
[mcp_servers.phonesimulator]
command = "uvx"
args = ["--from", "phonesimulator==3.13.0", "phonesimulator", "mcp"]
tool_timeout_sec = 900
```

### Any other MCP client

A stdio server: command `uvx`, arguments `--from phonesimulator==3.13.0 phonesimulator mcp`. See
[other clients](docs/clients/other-mcp.md).

### From a clone

```sh
git clone https://github.com/Soflutionltd/phonesimulator.git
cd phonesimulator && uv sync
uv run phonesimulator helper build
```

To update, change the version in the commands above and restart the daemon
(`phonesimulator stop --daemon --force`): a running daemon keeps the old version. With `uv tool`, run
`uv tool install phonesimulator==<new version>` again: it replaces the installed version. `uv tool upgrade` does
not move an install pinned with `==`.

## First run

```sh
phonesimulator open       # this project's simulator, live in a browser tab
```

Then ask the agent, for example: "Open Settings, General, About and tell me which iOS version this simulator runs."

For a cabled iPhone, press **Set up touch** in the viewer once. It downloads WebDriverAgent and builds it with your
signing team ([Real devices](docs/real-devices.md)). [Getting started](docs/getting-started.md) explains each step.

## What it does

### The tools

| Tool | What it does | Offered |
|---|---|---|
| `sim_device` | Lists devices, chooses one, boots, restarts or stops it. Sets appearance, status bar, location, text size, contrast, reduced motion and rotation | always |
| `sim_snapshot` | The screen as lines of text, one per element, each with a ref and a tap point. Can return only what changed | always |
| `sim_screenshot` | A JPEG or PNG of the screen or of a region, returned to the agent or saved to a file | always |
| `sim_act` | Up to 20 steps in one call (tap, long press, swipe, drag, type, keys, buttons), with waits for text or for the screen to settle | always |
| `sim_app` | Launch, terminate, install, open a URL, read logs, app info | always |
| `sim_record` | Records the screen as an MP4, a GIF or both, with each touch drawn in | always |
| `sim_flow` | Saves a sequence of `sim_act` steps under a name and replays it | always |
| `sim_matrix` | Screenshots of one screen on several devices, in light and dark, with a contact sheet | always |
| `sim_build_run` | Builds with `xcodebuild`, Gradle or `flutter`, installs and launches | with `build.tools` |
| `sim_test` | Runs the project's tests and returns the failures | with `build.tools` |
| `sim_flutter` | Keeps a Flutter app running for hot reload | with `build.tools` |
| `sim_login` | Types a saved login into an app without returning the password to the agent | with `login.sources` |

`phonesimulator tools` prints the list your install offers. The full parameters are in the
[tool reference](docs/reference/tools.md), which is generated from the code.

### Devices

- **iOS Simulator.** Full control through the packaged helper. Each project gets its own simulator, and all git
  worktrees of a repository share it. A folder inside a project that already has a simulator uses that one rather
  than getting a new one (`device.inherit_parent`). At most 2 simulators are booted at once (`device.max_booted`).
- **Real iPhone or iPad, by cable.** The screen, apps, logs, appearance and location through Xcode's `devicectl`.
  Touch, typing and the element tree need WebDriverAgent. Without it the device is view-only. Wi-Fi is not used.
- **Android emulators and phones.** Through `adb`. The live screen needs scrcpy's server, which you set up once.
  An Android phone (as opposed to an emulator) was never checked on real hardware: its code paths are tested
  against a fake adb server only.
- **macOS apps.** One app window at a time, through the Accessibility API and ScreenCaptureKit. Every row of the
  macOS app table in [Compatibility](docs/compatibility.md) is "expected", not verified. PhoneSimulator does not
  move the Mac's pointer.

### Fast start

How long an agent waits for its simulator depends on where it stands. Measured on an Apple Silicon Mac with
iOS 26.5, from the `sim_device boot` call to its answer, through a direct MCP client:

| The simulator is | Wait |
| --- | --- |
| booted and already attached by PhoneSimulator | 5 to 50 ms |
| booted, not yet attached (after the daemon restarted) | about 1.8 s |
| shut down | about 10.5 to 12 s, set by `simctl boot` and SpringBoard; attaching adds about 1.6 s of it |
| new, for a folder inside a project that has one | about 0.2 s: it uses the project's simulator |
| new, for a project with none | about 20 s: it is created, then booted for the first time |

What keeps the wait short:

- **Keep the simulator used last booted, when you choose to.** `device.keep_booted` (0 by default, up to 8) exempts
  that many of the simulators used last from the idle shutdown. `device.max_booted` still caps how many run. Each
  booted simulator keeps 2.5 to 3 GB of memory in use (measured with `top`, summed over its processes), which is
  why the default keeps none.
- **A subfolder uses its project's simulator.** With `device.inherit_parent` on (the default), a folder with no
  simulator yet is given the simulator of the nearest folder above it that has one. The home folder and the folders
  above it are never used: a session started there once would otherwise hand its simulator to every project.
- **The answer carries the viewer link.** `sim_device boot`, `choose`, and `info` on a running device end with a
  `viewer:` line: the same link `phonesimulator open --print` prints. The agent opens it in the browser at once,
  without a CLI detour. The code in it lets one page in, within a minute.
- **Boot ahead of time, when you choose to.** `phonesimulator warm [FOLDER]` boots the project's simulator now and
  waits until it is ready. The next call then answers in milliseconds. Nothing boots a simulator unasked, since each
  one keeps about 3 GB of memory in use. To boot one at login, a LaunchAgent can run the command. Save this as
  `~/Library/LaunchAgents/com.example.phonesimulator-warm.plist`, with your own paths, then run
  `launchctl load` on it:

  ```xml
  <?xml version="1.0" encoding="UTF-8"?>
  <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
  <plist version="1.0">
  <dict>
    <key>Label</key><string>com.example.phonesimulator-warm</string>
    <key>ProgramArguments</key>
    <array>
      <string>/Users/you/.local/bin/phonesimulator</string>
      <string>warm</string>
      <string>/Users/you/Code/MyApp</string>
    </array>
    <key>RunAtLoad</key><true/>
  </dict>
  </plist>
  ```

A shut-down simulator cannot be ready in under a second: booting it is bounded by `simctl`. Keeping it booted
(`device.keep_booted`) or booting it ahead of time (`phonesimulator warm`) is what makes the first call instant.

### The viewer

A page on `http://127.0.0.1:7466` (the default port), opened by `phonesimulator open` with a one-time code. It shows the device as
H.264 (WebCodecs) or JPEG, accepts your touches and typing, and draws the agent's cursor before each gesture lands.
It can also be embedded as an [iframe](docs/embedding/iframe.md) or as the
[`<phone-simulator>` element](docs/embedding/web-component.md) from the npm package `@soflution/phonesimulator`.
Chrome and Safari were checked. Firefox and Edge are expected to work.

### Other parts

- **Reading pixels** (`perception.ocr`): when accessibility returns nothing, a snapshot is built from the text that
  macOS's Vision framework finds on the screen ([Screen understanding](docs/screen-understanding.md)).
- **App SDK**: an app can link `PhoneSimulatorKit` to share its own view hierarchy in Debug builds on the simulator
  ([The app SDK](docs/app-sdk.md)).
- **Settings panel**: `phonesimulator open --settings`. Settings that decide what runs or who may reach the daemon
  need a code from `phonesimulator settings confirm` ([Settings](docs/settings.md)).
- **Embedding in a Python application**: [Python host applications](docs/embedding/python-fastapi.md).

## Your data

- **Telemetry.** None. The source contains no analytics or crash-reporting code and no update check. There is no
  account.
- **What leaves your Mac, and to whom.**
  - *To your agent's model provider*: everything a tool returns. That is screen text, screenshots, device logs,
    build errors and file paths. PhoneSimulator hands them to your MCP client, and the client sends them on.
  - *To GitHub, on setup only*: the viewer's **Set up touch** or `phonesimulator wda setup` downloads the
    WebDriverAgent source from `codeload.github.com` (one pinned commit, SHA-256 checked).
    `phonesimulator android setup` downloads scrcpy's server 5.0.1 from `github.com` (size and SHA-256 checked).
    The requests carry nothing about your Mac or your projects.
  - *From the tools PhoneSimulator starts*: `uv` contacts PyPI or GitHub to install it. `xcodebuild`, Gradle and
    `flutter` fetch what your project asks for. The 1Password and Bitwarden command-line tools talk to their own
    services when `sim_login` is on.
  - Everything else is on loopback or a Unix socket: the relay, the viewer, the helper and the cable to a device.
- **What it writes on your Mac.**

  | Path | Holds |
  |---|---|
  | `~/Library/Application Support/PhoneSimulator` | `config.toml`, the admin token (mode 0600), `tokens.json` (SHA-256 digests only), viewer sessions, remembered devices, saved flows, build results, `claims/` (which process uses which device), helpers built on this Mac, `signing/` (a certificate and its keychain, if you ran `helper sign`), WebDriverAgent's source and builds, scrcpy's server |
  | `~/.phonesimulator/run` | `daemon.json`, sockets, pid files, and `device-changes.json` (what was changed on a device and is still to be put back) |
  | `~/Library/Logs/PhoneSimulator` | `daemon.log` (rotated at 8 MB) and the helpers' logs |
  | `~/Movies/PhoneSimulator` | Recordings and `sim_matrix` screenshots, unless `recording.folder` names another folder |
  | `~/Library/Developer/Xcode/DerivedData/PhoneSimulator-<scope>` | Build output, when build tools are on |
  | Your project folder | A screenshot, when the agent passes `save_to` |

- **Screenshots and recordings are not masked.** A password typed with `sim_login` or into a secure field is masked
  in the text PhoneSimulator returns. If an app shows it in clear, a screenshot, a recording and the live viewer show
  it too. Build logs and recordings on disk are stored as written.
- **What it leaves on a device.**
  - *iPhone or iPad*: the WebDriverAgent app, until `phonesimulator wda uninstall <udid>`.
  - *Android*: scrcpy's server in `/data/local/tmp`, until `phonesimulator android clean`. A test APK installed by
    a build stays until you remove it.
  - *Simulators*: the simulators it created, named `PhoneSimulator · <project>`. An app that links
    `PhoneSimulatorKit` writes a small listing (its port and a random secret) in the simulator's data folder, under
    `Library/Caches/PhoneSimulator`, and removes it when it stops.
  - Settings it changes on a real device (appearance, location and others) are recorded and put back when the
    device is released. A setting it could not read first is not put back.
- **`phonesimulator helper sign` changes your user trust settings.** It is optional and you run it yourself. It
  makes a self-signed certificate and marks it as trusted for code signing for your user
  (`security add-trusted-cert -r trustRoot -p codeSign`; macOS asks for your password). Deleting PhoneSimulator's
  folders does not remove that setting: see [Uninstall](#uninstall).
- **An install from before the rename is moved.** On each start of the command, a folder named `Simtrail` or
  `Rocketwright` in `~/Library/Application Support` or `~/Library/Logs`, and `~/.simtrail`, are renamed to
  PhoneSimulator's names when PhoneSimulator has none yet. Simtrail's old paths become symbolic links.

## Uninstall

```sh
# 1. What was put on devices, while they are still connected
phonesimulator wda uninstall <udid>      # each iPhone or iPad set up for touch
phonesimulator android clean             # Android devices adb lists

# 2. The daemon (--force: even while other projects use it)
phonesimulator stop --daemon --force

# 3. Only if you ran `phonesimulator helper sign`: the code-signing trust setting, before the folder goes
security remove-trusted-cert ~/Library/Application\ Support/PhoneSimulator/signing/certificate.pem

# 4. The MCP entry
claude mcp remove phonesimulator         # Claude Code

# 5. The package and its files
uv tool uninstall phonesimulator
rm -rf ~/Library/Application\ Support/PhoneSimulator ~/.phonesimulator ~/Library/Logs/PhoneSimulator
rm -rf ~/Library/Developer/Xcode/DerivedData/PhoneSimulator-*
```

Then, by hand:

- remove the plugin in Claude Code (`/plugin`), if you installed it that way;
- remove the `phonesimulator` entry from the MCP settings of each other client (`.cursor/mcp.json`,
  `~/.codex/config.toml`);
- if the folder was deleted before step 3, open Keychain Access, search for "PhoneSimulator helper signing (this
  Mac)" and delete the certificate, which removes its trust setting;
- delete the simulators named `PhoneSimulator · …` in Xcode's device list, if you do not want them;
- delete `~/Movies/PhoneSimulator` if you do not want the recordings;
- remove PhoneSimulator (and `phonesimulator-helper`, from earlier versions) from System Settings, Privacy &
  Security, Accessibility, Screen Recording and Camera, if you allowed it there;
- delete the symbolic links `~/Library/Application Support/Simtrail`, `~/Library/Logs/Simtrail` and `~/.simtrail`,
  if you came from Simtrail.

A copy started with `uvx` also stays in uv's cache (`uv cache clean phonesimulator`).

## Known limits

**Security** ([SECURITY.md](SECURITY.md) has the details)

- **macOS apps widen what an agent reaches.** With macOS app targets on (the default), launch arguments chosen by
  the agent are passed to the app it relaunches. They are only checked for count and length. For some apps a launch
  argument is enough to run code, and `build.tools` being off does not prevent this.
- **`sim_login` trusts the app name the agent gives.** It does not check which app or page is on the screen before
  it types the password. Leave `login.sources` empty unless you need it.
- **`sim_app open_url` refuses a short list of schemes** (`file`, `data`, `javascript`, `about`, settings URLs,
  Android `intent` and `content`). Any other scheme is opened, including `tel:` and `shortcuts:` on a real iPhone.
- **Agent tokens do not expire.** A token is revoked when its MCP client exits normally. After a crash or a kill it
  stays valid until `phonesimulator token revoke <id>` (`phonesimulator token list` gives the ids).
- **Observe mode is a guard against slips**, limited to `sim_act`, `sim_flow`, `sim_matrix` and `sim_login`.

**What was not checked**

- **Platforms.** Android phones, macOS app targets, Firefox, Edge, Codex, Cursor, the Claude Code plugin and
  macOS 15 are "expected" in [Compatibility](docs/compatibility.md): nobody checked them end to end.
- **The verification dates** in that table (September and October 2026) are the maintainer's own checks on one Mac,
  made before the repository was public. No third party reproduced them.
- **Performance.** The only measurements with a published method and raw data are in
  [docs/performance.md](docs/performance.md). They were taken on 29 October 2026 with version 2.4.0, which was never
  published, on one simulator screen and one iPhone. Earlier versions of this README gave other figures (41 ms to
  act and read, 57 ms for a first screen, 17 s for a new simulator). No benchmark in this repository produces them,
  so they were removed.
- **Token savings.** Token counts in the performance report are estimates (text length divided by 4, image pixels
  divided by 750), not billed usage.
- **Comparisons.** [Comparison](docs/comparison.md) describes other tools from their own documentation as read on
  15 September 2026. It was not rechecked since, and nothing in it is a benchmark.

**Behaviour**

- **Tests in CI use fakes.** No test in CI starts a simulator, a device, Xcode or adb. The tests that drive real
  devices (`make live`) run only on a maintainer's Mac.
- **A snapshot is what accessibility exposes.** A custom-drawn control with no accessibility label is missing or
  unnamed, unless the app links the SDK or `perception.ocr` reads it from pixels.
- **On a real device a snapshot is slow.** The 29 October 2026 run measured about 0.86 s (median) for a full
  snapshot through WebDriverAgent, against about 0.07 s on a simulator.
- **The viewer's interface is in English only.**
- **Versions before 3.9.0 were never published.** [Stability](docs/stability.md) and some other pages mention 1.0,
  2.0 and other earlier versions: they belong to the project's private history. The changelog starts at 3.9.0.
- **There is no published roadmap.**

## Documentation

[The documentation index](docs/README.md) covers getting started, each client, real devices, Android, macOS apps,
Flutter, recording, embedding, security and architecture. The reference pages for
[tools](docs/reference/tools.md), [configuration](docs/reference/configuration.md) and the
[command line](docs/reference/cli.md) are generated from the code.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Bugs and questions go to
[Issues](https://github.com/Soflutionltd/phonesimulator/issues). Security reports follow [SECURITY.md](SECURITY.md).

## License

[Earlier Apache-2.0 terms](LICENSE-Apache-2.0.txt). See [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

PhoneSimulator is an independent project, not affiliated with Apple or Anthropic. iOS, iPhone, Xcode and Simulator
are trademarks of Apple Inc. Claude and Claude Code are trademarks of Anthropic PBC.

## License and contributions

New Soflution work is [source-available](LICENSE). You may read it, learn from it, run it and propose changes here. Reusing the covered code in another project or redistributing it requires permission. The [previous terms](LICENSE-Apache-2.0.txt) remain in effect for earlier material. Third-party rights are unchanged.
