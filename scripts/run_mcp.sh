#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
if [ ! -x "$PROJECT_DIR/.venv/bin/conversation-skills-mcp" ]; then
  echo "Run uv sync --frozen --python 3.12 in the project before starting the MCP." >&2
  exit 1
fi
exec "$PROJECT_DIR/.venv/bin/conversation-skills-mcp"
