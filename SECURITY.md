# Security policy

## Reporting a vulnerability

Report it privately with GitHub's
**[Report a vulnerability](https://github.com/Soflutionltd/phonesimulator/security/advisories/new)** form (Security
tab of this repository). Please do not open a public issue for a vulnerability.

Say what an attacker can do, how to reproduce it, and which PhoneSimulator, macOS and Xcode versions you used
(`phonesimulator version`). The maintainer answers on the report itself, fixes confirmed vulnerabilities in a new
release, and credits you in its notes unless you prefer otherwise.

## Supported versions

Only the latest release on [PyPI](https://pypi.org/project/phonesimulator/) is supported. PhoneSimulator does not
update itself: you choose the version you run.

## What PhoneSimulator does on your computer

PhoneSimulator is a local program started by your MCP client or from a terminal, with your user's rights. It has no
sandbox of its own.

- **It runs a daemon.** `phonesimulator mcp` starts a daemon on `127.0.0.1`, port 7466 by default (`server.port`), that keeps running after the client
  quits, until `phonesimulator stop --daemon --force`, a signal or a restart of the Mac. It installs no launch agent, login
  item or scheduled job.
- **It drives devices.** It boots, shuts down, creates and deletes simulators, installs and launches apps, opens
  URLs, sends touches and keys, reads the screen and device logs, and records the screen. It does the same on a
  cabled iPhone or iPad, an Android emulator or phone, and a macOS app window.
- **It runs commands.** Xcode's tools (`xcrun`, `simctl`, `devicectl`), `adb`, `lsappinfo`, `open` and `codesign`.
  With `build.tools` on (off by default) it also runs `xcodebuild`, the project's Gradle wrapper and `flutter`,
  which execute the project's own build scripts. Commands are started with a list of arguments, never through a
  shell.
- **It runs a native helper.** `phonesimulator-helper` uses private Simulator frameworks of Xcode to read and touch a
  simulator. For macOS apps it uses the Accessibility API and ScreenCaptureKit, after you grant it Accessibility
  and Screen Recording in System Settings.
- **It downloads and builds third-party code, when you ask.** Setting up touch for a real device downloads the
  WebDriverAgent source (one pinned commit, SHA-256 checked), builds it with `xcodebuild` and installs it on the
  device. Setting up Android downloads scrcpy's server 5.0.1 (size and SHA-256 checked) and runs it on the device.
- **It can read a password manager.** With `login.sources` set (empty by default), `sim_login` asks the 1Password or
  Bitwarden command-line tool, the macOS Keychain or a program you name for a login, and types it into an app.
- **It writes files.** The README lists them under "Your data", with how to remove them.

## What it protects, and what it does not

PhoneSimulator has no confirmation step of its own for a tool call. The protection against an unwanted action is the
tool-permission prompt of your MCP client.

**What the code enforces** (read in the source, not audited by a third party; the full model is in
[docs/security.md](docs/security.md)):

- The daemon listens on loopback only, answers only for the `Host` values `127.0.0.1:<port>` and
  `localhost:<port>`, compares the `Origin` of state-changing requests and WebSockets exactly, and sends CORS headers
  only to origins you list.
- Tokens are stored as SHA-256 digests in a file of mode 0600 and compared in constant time. Login codes and screen
  tickets are one-shot and last 60 seconds. An agent token reaches the agent's routes only, for its scope.
- The agent token is passed to the relay in the environment, not in arguments. Credentials in a query string are
  redacted from the log.
- Build tools are refused by the daemon while `build.tools` is off. Scheme, configuration and test plan names that
  start with `-` are refused.
- An app is installed only from a folder the agent's token names, after links are resolved.
- `sim_login` is refused in observe mode, while recording, and on real devices unless `login.real_devices` is on.

**Known weaknesses in 3.13.0** (not fixed):

- **macOS app targets give an agent a way to run code even with `build.tools` off.** `mac.apps.enabled` and
  `mac.apps.agents_choose` are on by default. An agent can choose any running app with a Dock icon and relaunch it
  with arguments of its choice (`sim_app launch` with `relaunch: true`); the arguments are only checked for count
  and length. For some apps a launch argument enables remote debugging or loads code. `sim_app install` on a macOS
  target also accepts any `.app` folder inside the agent's folders whose `Info.plist` carries the chosen app's
  bundle identifier, and the next launch runs it. Turn macOS apps off if you do not use them:
  `phonesimulator config set mac.apps.enabled false`.
- **`sim_login` does not check what is on the screen.** The login is chosen from the app name the agent gives. An
  agent misled by text it read could open a page it controls and ask for the login of another service. The Keychain
  source reads any generic-password item the agent names. When several logins match, the refusal lists their
  titles and user names.
- **`sim_app open_url` uses a deny list.** It refuses `file`, `data`, `javascript`, `about`, settings URLs, and
  Android `intent` and `content`. Other schemes are opened, including `tel:`, `shortcuts:` and `itms-services:` on
  a real iPhone.
- **Agent tokens have no expiry.** They are revoked when the MCP client exits normally. After a crash or a kill
  they stay valid until `phonesimulator token revoke <id>` (`phonesimulator token list` gives the ids).
- **Observe mode is partial.** It covers `sim_act`, `sim_flow`, `sim_matrix` and `sim_login`. It does not cover
  `sim_app` (terminate, relaunch, install, open URL) or `sim_device`, and the agent itself can pass
  `confirm: true`.
- **The Claude Code plugin is not pinned.** Its MCP entry runs
  `uvx --from git+https://github.com/Soflutionltd/phonesimulator`, so it executes the default branch as it is when
  uv resolves it. The PyPI install in the README is pinned.
- **The helper in the wheel is signed ad hoc.** It has no Developer ID signature and is not notarized. The wheel
  itself is published from GitHub Actions with PyPI Trusted Publishing and carries a provenance attestation.
- **`phonesimulator helper sign` adds a trusted code-signing certificate to your user account.** It makes a
  self-signed certificate and runs `security add-trusted-cert -r trustRoot -p codeSign` on it (macOS asks for your
  password). The private key stays in a keychain in PhoneSimulator's state folder. Anything that can read that
  folder as you can sign code that this Mac's user trust settings accept for code signing. Deleting the folder does
  not remove the trust setting: the README's Uninstall section gives the command.
- **`phonesimulator helper sign` passes a keychain password in command arguments** to `security`. The password
  protects a keychain PhoneSimulator creates for its own signing certificate, not your login keychain. Another
  process of the same Mac can read it in the process list while the command runs.
- **Screenshots and recordings are not masked.** A password an app shows in clear appears in them, and screenshots
  go to the agent's model provider.
- **A start after the rename moves folders by name.** Each start of the command renames
  `~/Library/Application Support/Rocketwright` and `~/Library/Logs/Rocketwright` to PhoneSimulator's names when
  PhoneSimulator has none, without checking what they hold. Rocketwright is now the name of another tool of the same
  publisher.

**What is out of scope:** an attacker who already runs code as your macOS user (it can read the admin token), and
denial of service from the local machine.

## Advice

- Keep `sim_app`, `sim_act`, `sim_device`, `sim_login` and the build tools on manual approval in your MCP client
  when the agent reads content you do not trust.
- Leave `build.tools` and `login.sources` off unless you need them.
- Turn `mac.apps.enabled` off unless you drive macOS apps.
- Do not leave a personal iPhone cabled and unlocked while an agent works, or turn `real_devices.agents_choose` off.

## State of review

PhoneSimulator has one maintainer. No audit report by an outside security firm has been published. The source is
public to read, and reports from outside are welcome.
