"""Runtime configuration, read once from the environment.

NCBI's E-utilities require you to identify yourself with an email address and
will throttle (or block) anonymous high-frequency traffic. An API key is
optional but raises the rate limit from 3 to 10 requests/second.
"""

from __future__ import annotations

import os

# Load a local .env if python-dotenv is available. It ships as a transitive
# dependency of the mcp SDK, but we guard the import so the server still starts
# without it.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


NCBI_EMAIL: str = os.environ.get("NCBI_EMAIL", "").strip()
NCBI_API_KEY: str | None = os.environ.get("NCBI_API_KEY", "").strip() or None
NCBI_TOOL: str = os.environ.get("NCBI_TOOL", "bio-mcp").strip() or "bio-mcp"

ENSEMBL_BASE: str = "https://rest.ensembl.org"

# Network timeout (seconds) applied to outbound HTTP calls.
HTTP_TIMEOUT: float = float(os.environ.get("BIO_MCP_HTTP_TIMEOUT", "30"))
