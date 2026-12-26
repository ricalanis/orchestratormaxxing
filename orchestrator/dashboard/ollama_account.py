"""Read Ollama Cloud account limits and 24-hour activity on demand.

Reuse the same provider, account-scoped cache and Retry-After policy as
bin/capacity. Its CLI queries this dashboard, so only load the provider
function from the checkout. Never run the CLI or search PATH for code.
"""

import logging
import runpy
import threading
from functools import lru_cache
from pathlib import Path

_CAPACITY = Path(__file__).resolve().parents[2] / "bin" / "capacity"
_lock = threading.Lock()
_log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _reader():
    return runpy.run_path(str(_CAPACITY))["_cloud_snapshot"]


def cloud_snapshot() -> dict:
    """The shared adapter returns only validated account metrics and safe errors."""
    # The usage tab, the refresh button and MCP can all miss the cache at once.
    # Serialize the check and fetch, leaving expiration and key rotation to capacity.
    with _lock:
        try:
            return _reader()(timeout=4.0)
        except Exception as exc:
            # Standalone installs may omit the harness. Never echo provider
            # exceptions, headers or paths through the usage endpoint.
            _log.warning("Ollama account data unavailable (%s)", type(exc).__name__)
            return {"balance_error": "Ollama Cloud unavailable",
                    "usage_24h_error": "Ollama Cloud unavailable"}
