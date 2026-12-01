# Media

Pictures the README and the docs show. Every clone carries every picture ever committed, so `scripts/check_media_sizes.py`
keeps them small: a GIF at most 3 MB, a still image at most 400 KB, the folder at most 25 MB. Videos are attached to a
GitHub Release instead.

Captured from real runs, never mocked up. Most were taken on 2026-09-16 from one machine -- macOS 26.6.2, Xcode 26.6,
an iPhone 17 Pro simulator on iOS 26.5; a row says so when its picture came from a later run. They were made with
builds from before the first public release (3.9.0), when the tool was named SimMirror (`sim-mirror`): that name is
what the pictures show, and the version numbers below are those of that private history.

| File | Shows | How it was made |
|---|---|---|
| `hero.gif` | A Claude Code session reading and writing calendar events, its cursor drawn before each tap | A screen recording made later, on 2026-09-17 with PhoneSimulator 1.2.0, Xcode 27.0 and an iPhone 17 simulator on iOS 27.0, of a real Claude Code session driving a calendar app over MCP -- which is why the cursor's chip reads `claude-code` and the device says it is in use. Sped up four times and cut to 700 px wide to stay under the GIF limit. The whole recording is not published |
| `cursor.gif` | The agent cursor gliding to a row and the screen following | The 2026-09-16 Settings run, the moment around one tap |
| `viewer.png` | The viewer in a browser tab | A screenshot of the tab, live |
| `snapshot-vs-screenshot.png` | A snapshot beside a screenshot of the same screen | The real answers of `sim_screenshot` and `sim_snapshot`, taken a moment apart, set side by side with their measured token estimates |
| `iframe.png` | The viewer framed in another page | The `examples/iframe` page on its own origin, with a one-shot embed ticket |
| `view-only.png` | The view-only mirror without idb_companion | The same viewer with `connectors.idb.companion_path` pointed at nothing, so the simctl connector serves it |
| `doctor.png` | `phonesimulator doctor` on a Mac | The real output of `phonesimulator doctor --no-tap`, typeset for the docs rather than photographed from a terminal |
| `social-preview.png` | GitHub's social preview, 1280×640 | The logo and the project's claim on Apple's light gray, rendered from `brand/` |
| `brand/phonesimulator-logo.svg` | The README's logo on a light page | A phone in a cyan-to-violet gradient, an agent's touch on its screen, beside the name drawn as outlines in Inter Display SemiBold (OFL) |
| `brand/phonesimulator-logo-dark.svg` | The README's logo on a dark page | The same, the name in white |
| `brand/phonesimulator-mark.svg` | The phone alone, where the name is already said | The gradient phone, 128×128 |
| `brand/phonesimulator-icon.svg` | An app or avatar icon | The phone in white on a rounded tile in the gradient, 1024×1024 |
| `recording-demo.gif` | A recording an agent made: Settings › Appearance switched to dark and back, its taps drawn | `sim_record` itself, on 2026-09-29 with Xcode 27.0 and an iPhone 18 Pro simulator on iOS 27.0: an agent started a GIF recording with the demo status bar, tapped through Settings with `sim_act`, and stopped it; the file is as `sim_record stop` kept it, 600 px wide |
| `settings-panel.png` | The settings panel's Server tab | A screenshot of the panel in Chrome, taken later on 2026-09-16 with Xcode 27.0 and an iOS 27.0 simulator, from a daemon started with `PHONESIMULATOR_SERVER_PORT=7491` -- which is why the port shows as locked |
