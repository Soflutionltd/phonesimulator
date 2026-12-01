# OpenAI Codex

Add PhoneSimulator to `~/.codex/config.toml`:

```toml
[mcp_servers.phonesimulator]
command = "uvx"
args = ["--from", "phonesimulator==3.13.0", "phonesimulator", "mcp"]
tool_timeout_sec = 900
```

- **Which project**: `phonesimulator mcp` uses the folder Codex starts in -- its scope's own simulator, and that folder as
  the only place installs and builds may reach. Append `"--scope", "my-app", "--root", "/path/to/my-app"` to `args`
  to pin one.
- **Timeouts**: `sim_build_run` and `sim_test` can take minutes when build tools are on; PhoneSimulator bounds each tool
  itself, and a long build answers with a `build_id` to wait on.
- **Watch**: `phonesimulator open` in the same folder.

[examples/codex](../../examples/codex/) holds the same configuration, running the repository's default branch instead of
a pinned release.

Install the matching [four workflow skills](skills.md) into your app project's `.agents/skills` for interaction,
setup/recovery, builds/tests and evidence capture. MCP configuration alone does not install them.
