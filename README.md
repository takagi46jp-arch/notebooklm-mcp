# notebooklm-mcp

A [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that lets Claude interact with [NotebookLM](https://notebooklm.google.com) via browser automation (Playwright).

## Tools

| Tool | Description |
|------|-------------|
| `authenticate` | Open NotebookLM in Chrome and log in with Google (one-time setup) |
| `list_notebooks` | List all notebooks on the NotebookLM home screen |
| `open_notebook` | Open a notebook by title (partial match) |
| `ask_question` | Submit a question to a notebook's chat and return the answer |
| `get_page_text` | Get raw page text for debugging |

## Setup

### Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Google Chrome (recommended) or Chromium

### Install

```bash
uv sync
uv run playwright install chromium
```

### Add to Claude Code

```bash
claude mcp add notebooklm -- uv run --directory /path/to/notebooklm-mcp python server.py
```

### First run

1. Ask Claude to run the `authenticate` tool
2. Log in with your Google account in the browser window that opens
3. Login is saved to `chrome_profile/` — you only need to do this once

## Notes

- `chrome_profile/` stores your Google session cookies locally and is excluded from git
- The server reuses a single browser context across tool calls within a session
