"""Start the DataMondo shared-chat MCP server from this plugin folder.

Claude Desktop reserves PYTHONPATH in plugin MCP settings, so the server is
started through this file instead: Python puts the folder of the script it runs
on sys.path, which makes ``dm_shared`` importable from any working directory.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dm_shared.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
