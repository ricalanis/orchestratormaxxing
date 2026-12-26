#!/usr/bin/env python3
"""Print a single-use dashboard sign-in link valid for ten minutes."""
import hashlib
import hmac
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard.db import dashboard_url


def login_base():
    """Allow a one-time code over HTTP only for the local dashboard."""
    base = dashboard_url()
    try:
        url = urlsplit(base)
        url.port  # Reject malformed or out-of-range ports.
        local_http = url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1', 'localhost')
        if (url.hostname and (url.scheme == 'https' or local_http)
                and url.username is None and not any(c in base for c in '?#\\')
                and not any(c.isspace() or ord(c) < 32 for c in base)):
            return base
    except ValueError:
        pass
    raise SystemExit('Set DASHBOARD_URL to an HTTPS dashboard or a local loopback URL')


def main():
    base = login_base()
    token = (Path.home() / '.config/orchestratormaxxing/dashboard-token').read_text().strip()
    if not token:
        raise SystemExit('Dashboard token is not configured')
    key = hmac.new(token.encode(), b'hermes-login-v1', hashlib.sha256).digest()
    payload = f'{int(time.time()) + 600}.{secrets.token_hex(16)}'
    signature = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
    print(f'{base}/login?code={payload}.{signature}')


if __name__ == '__main__':
    main()
