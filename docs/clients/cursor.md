# Cursor

Add PhoneSimulator to your project's `.cursor/mcp.json`:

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

and enable the server in Cursor's MCP settings.

- **Which project**: `phonesimulator mcp` uses the folder it starts in. If the tools act on the wrong project, append
  `"--scope", "my-app", "--root", "/absolute/path/to/my-app"` to `args`.
- **Watch**: `phonesimulator open` in the same folder.

[examples/cursor](../../examples/cursor/) holds the same configuration, running the repository's default branch instead of
a pinned release.

Install the matching [four workflow skills](skills.md) into your app project's `.agents/skills` for interaction,
setup/recovery, builds/tests and evidence capture. MCP configuration alone does not install them.
