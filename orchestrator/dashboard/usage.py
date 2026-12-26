"""
Hermes Orchestrator Dashboard — Usage tracking layer (real data).

- **Claude Max**: aggregated from the local Claude Code transcripts
  (~/.claude/projects/*/*.jsonl) — every assistant message carries a `usage`
  blob (input/output/cache tokens + model). This is real consumption, no API
  needed. We also show an "API-equivalent" cost so the Max subscription's value
  is legible.
- **Ollama Cloud**: account quota and 24-hour usage from Ollama, with local
  worker and Hermes history and the live model catalog.
Local aggregates are cached briefly.
"""
import json
import os
import time
import datetime
from pathlib import Path
from typing import Optional

from . import ollama_account

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

AUTH_FILE = Path.home() / ".local" / "share" / "opencode" / "auth.json"
CLAUDE_JSON = Path.home() / ".claude.json"
CLAUDE_CREDS = Path.home() / ".claude" / ".credentials.json"
CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
OLL_USAGE_LOG = Path.home() / ".local" / "share" / "orchestratormaxxing" / "oll-usage.jsonl"
HERMES_STATE_DB = Path.home() / ".hermes" / "state.db"
OLLAMA_BASE = "https://ollama.com/v1"
# Legacy settings-export reader for offline inspection.
OLLAMA_SCRAPE_FILE = Path.home() / ".local" / "share" / "orchestratormaxxing" / "ollama-usage.json"
OLLAMA_SCRAPE_TTL = 6 * 3600
# Claude Code's own usage endpoint — the REAL rolling-window numbers (the same
# ones the TUI /usage screen shows): five_hour + seven_day utilization + reset
# times. Authenticated with the local OAuth access token.
CLAUDE_USAGE_API = "https://api.anthropic.com/api/oauth/usage"

# Rough API-equivalent $/million tokens, to make Max consumption legible.
# (in, out) — cache reads billed ~= 0.1x input. Best-effort, clearly labeled est.
CLAUDE_RATES = {
    "opus":   (15.0, 75.0),
    "sonnet": (3.0, 15.0),
    "haiku":  (0.80, 4.0),
    "fable":  (5.0, 25.0),
    "mythos": (5.0, 25.0),
    "_default": (5.0, 25.0),
}

_CACHE = {"claude": (0.0, None), "ollama": (0.0, None)}
_TTL = 120

# --- Capacity budgets (the "what % of my plan have I used?" numbers) ---
# Claude Max/Pro enforce weekly + rolling limits SERVER-SIDE; the quota is not
# written to any local file (~/.claude.json only carries the plan *tier*). So we
# estimate a weekly token ceiling per tier to turn raw consumption into a
# percentage + progress bar. These are deliberately rough and clearly labeled
# "est." in the UI, and are overridable via env so the operator can calibrate them
# to what he actually observes hitting a wall at.
#   HERMES_CLAUDE_WEEKLY_TOKEN_BUDGET  — override the weekly ceiling (tokens)
#   HERMES_CLAUDE_HOURLY_TOKEN_BUDGET  — override the hourly (rolling 60m) ceiling
# Tokens counted include cache reads (they dominate), so ceilings are large.
_WEEKLY_BUDGET_BY_TIER = {
    "default_claude_max_20x": 7_000_000_000,   # Max 20x — the top tier
    "claude_max_20x":         7_000_000_000,
    "default_claude_max_5x":  1_750_000_000,    # 5x ≈ a quarter of 20x
    "claude_max_5x":          1_750_000_000,
    "default_claude_pro":       350_000_000,
    "claude_pro":               350_000_000,
    "_default":               3_000_000_000,
}


def _weekly_budget(tier: str) -> int:
    env = os.environ.get("HERMES_CLAUDE_WEEKLY_TOKEN_BUDGET")
    if env and env.strip().isdigit():
        return int(env.strip())
    return _WEEKLY_BUDGET_BY_TIER.get(tier or "", _WEEKLY_BUDGET_BY_TIER["_default"])


def _session_budget(weekly: int) -> int:
    # Claude's real limit is a 5-HOUR rolling session window (not an hourly cap).
    # This estimated ceiling is only a FALLBACK for when the live usage API is
    # unavailable; normally the real percent comes straight from the API.
    env = os.environ.get("HERMES_CLAUDE_SESSION_TOKEN_BUDGET")
    if env and env.strip().isdigit():
        return int(env.strip())
    return max(1, round(weekly / 10))


def _pct(used: int, limit: int) -> float:
    if not limit:
        return 0.0
    return round(min(100.0, used / limit * 100), 1)


def get_ollama_scraped() -> Optional[dict]:
    """Return the latest successful settings scrape, including a preserved
    last-good reading when the most recent attempt failed."""
    attempt = load_json(OLLAMA_SCRAPE_FILE, {})
    if not attempt:
        return None
    d = attempt if attempt.get("ok") else attempt.get("last_good")
    if not isinstance(d, dict) or not d.get("ok"):
        return None
    age = time.time() - (d.get("scraped_at") or 0)
    d = dict(d)
    d["age_seconds"] = int(age)
    d["stale"] = age > OLLAMA_SCRAPE_TTL
    if not attempt.get("ok"):
        d["refresh_error"] = attempt.get("reason") or "latest scrape failed"
        d["last_attempt_at"] = attempt.get("scraped_at")
    return d


def get_ollama_scrape_meta() -> dict:
    """Inspect the legacy settings export and its last attempt offline."""
    d = load_json(OLLAMA_SCRAPE_FILE, {})
    if not d:
        return {"attempted": False, "ok": False, "last_scrape_at": None,
                "age_seconds": None, "stale": None, "reason": "never scraped"}
    using_last_good = not d.get("ok") and isinstance(d.get("last_good"), dict)
    good = d.get("last_good") if using_last_good else d
    scraped_at = good.get("scraped_at") or 0
    age = int(time.time() - scraped_at) if scraped_at else None
    return {
        "attempted": True,
        "ok": bool(d.get("ok")),
        "last_scrape_at": scraped_at or None,
        "last_attempt_at": d.get("scraped_at") or None,
        "age_seconds": age,
        "stale": (age is not None and age > OLLAMA_SCRAPE_TTL),
        "reason": d.get("reason"),
        "using_last_good": using_last_good,
    }


_LIVE_LIMITS_CACHE = {"ts": 0.0, "data": None}
_LIVE_LIMITS_TTL = 90


def get_claude_live_limits() -> dict:
    """The REAL Claude plan limits from Claude Code's own usage endpoint —
    `five_hour` (the rolling session window) and `seven_day` (weekly), each with a
    true utilization percent and reset time. This is the exact data the TUI
    `/usage` screen shows; no estimation. Authenticated with the local OAuth
    access token (~/.claude/.credentials.json). Returns {available: False} if the
    token is missing/expired or the call fails, so callers can fall back."""
    now = time.time()
    if _LIVE_LIMITS_CACHE["data"] is not None and now - _LIVE_LIMITS_CACHE["ts"] < _LIVE_LIMITS_TTL:
        return _LIVE_LIMITS_CACHE["data"]

    out = {"available": False}
    creds = load_json(CLAUDE_CREDS, {})
    oauth = creds.get("claudeAiOauth") or {}
    token = oauth.get("accessToken")
    if token:
        # stdlib urllib (no `requests` dependency — the dashboard venv lacks it).
        import urllib.request
        import urllib.error
        req = urllib.request.Request(CLAUDE_USAGE_API, headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "anthropic-version": "2023-06-01",
        })
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))

            def win(key):
                w = data.get(key) or {}
                return {
                    "pct": round(float(w.get("utilization") or 0), 1),
                    "resets_at": w.get("resets_at"),
                }

            out = {
                "available": True,
                "five_hour": win("five_hour"),
                "seven_day": win("seven_day"),
                "limits": data.get("limits") or [],
                "source": "live",
            }
        except urllib.error.HTTPError as e:
            # 401 = token expired (Claude Code refreshes it on next run) → fall back.
            out = {"available": False, "http_status": e.code}
        except Exception as e:  # network / parse failure → caller falls back
            out = {"available": False, "error": str(e)[:120]}

    _LIVE_LIMITS_CACHE["ts"] = now
    _LIVE_LIMITS_CACHE["data"] = out
    return out


def load_json(path: Path, default=None):
    if not path.exists():
        return default if default is not None else {}
    try:
        return json.loads(path.read_text())
    except Exception:
        return default if default is not None else {}


# ---- Ollama Cloud ----

def get_ollama_cloud_key() -> Optional[str]:
    env_key = os.environ.get("OLLAMA_API_KEY", "").strip()
    if env_key:
        return env_key
    data = load_json(AUTH_FILE, {})
    provider = data.get("ollama-cloud") if isinstance(data, dict) else None
    key = provider.get("key") if isinstance(provider, dict) else None
    return (key.strip() or None) if isinstance(key, str) else None


def get_ollama_models() -> list:
    if requests is None:
        return []
    try:
        headers = {"Accept": "application/json"}
        k = get_ollama_cloud_key()
        if k:
            headers["Authorization"] = f"Bearer {k}"
        resp = requests.get(f"{OLLAMA_BASE}/models", headers=headers, timeout=8)
        resp.raise_for_status()
        return resp.json().get("data", [])
    except Exception:
        return []


def invalidate_ollama_cache() -> None:
    """Drop the memoized Ollama history and model catalog."""
    _CACHE["ollama"] = (0.0, None)


def invalidate_claude_cache() -> None:
    """Drop BOTH the memoized Claude usage and the live-limits cache (90s TTL), so
    the next read re-hits Claude Code's usage API with the current OAuth token.
    Used by the manual-refresh endpoint to reflect a freshly-refreshed token
    (or a still-expired one) immediately."""
    _CACHE["claude"] = (0.0, None)
    _LIVE_LIMITS_CACHE["ts"] = 0.0
    _LIVE_LIMITS_CACHE["data"] = None


def _merge_model_counts(by_model, model, calls, prompt_tokens, completion_tokens, total_tokens):
    m = model or "unknown"
    bm = by_model.setdefault(m, {"model": m, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    bm["calls"] += calls
    bm["prompt_tokens"] += prompt_tokens
    bm["completion_tokens"] += completion_tokens
    bm["total_tokens"] += total_tokens


def get_ollama_history() -> dict:
    """Aggregate local Ollama Cloud history from the bridge log and Hermes."""
    now = time.time()
    ts, cached = _CACHE["ollama"]
    if cached is not None and now - ts < _TTL:
        return cached

    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
    by_model = {}
    by_day = {}
    recent = []
    session_cut = now - 5 * 3600       # Ollama's window shape mirrors Claude's
    week_cut = now - 7 * 86400
    session_tokens = 0
    week_tokens = 0

    # Source 1: per-call log from the `oll` bridge
    if OLL_USAGE_LOG.exists():
        try:
            lines = OLL_USAGE_LOG.read_text().strip().split("\n")
        except Exception:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            pt = r.get("prompt_tokens", 0) or 0
            ct = r.get("completion_tokens", 0) or 0
            tt = r.get("total_tokens", 0) or (pt + ct)
            totals["prompt_tokens"] += pt
            totals["completion_tokens"] += ct
            totals["total_tokens"] += tt
            totals["calls"] += 1
            m = r.get("model", "unknown")
            _merge_model_counts(by_model, m, 1, pt, ct, tt)
            if r.get("ts"):
                day = datetime.datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d")
                by_day[day] = by_day.get(day, 0) + tt
                if r["ts"] > session_cut:
                    session_tokens += tt
                if r["ts"] > week_cut:
                    week_tokens += tt
        recent = [json.loads(l) for l in lines[-8:] if l.strip()][::-1]

    # Source 2: per-session cumulative totals from every Hermes conversation using Ollama Cloud
    try:
        import sqlite3
        if HERMES_STATE_DB.exists():
            conn = sqlite3.connect(HERMES_STATE_DB)
            cur = conn.execute(
                """
                SELECT model, input_tokens, output_tokens, api_call_count, started_at
                FROM sessions
                WHERE billing_provider LIKE '%ollama%'
                """
            )
            for row in cur.fetchall():
                model, input_tokens, output_tokens, api_call_count, started_at = row
                pt = input_tokens or 0
                ct = output_tokens or 0
                tt = pt + ct
                calls = api_call_count or 0
                totals["prompt_tokens"] += pt
                totals["completion_tokens"] += ct
                totals["total_tokens"] += tt
                totals["calls"] += calls
                _merge_model_counts(by_model, model, calls, pt, ct, tt)
                if started_at:
                    day = datetime.datetime.fromtimestamp(started_at).strftime("%Y-%m-%d")
                    by_day[day] = by_day.get(day, 0) + tt
                    if started_at > session_cut:
                        session_tokens += tt
                    if started_at > week_cut:
                        week_tokens += tt
            conn.close()
    except Exception:
        pass

    # Compare today's locally recorded activity with the recent average and peak.
    days14 = _last_days(by_day, 14)
    today_key = datetime.date.today().strftime("%Y-%m-%d")
    today_tokens = by_day.get(today_key, 0)
    active = [d["tokens"] for d in days14 if d["tokens"] > 0]
    avg_per_day = round(sum(active) / len(active)) if active else 0
    peak_day = max((d["tokens"] for d in days14), default=0)
    relative = {
        "today_tokens": today_tokens,
        "avg_per_day": avg_per_day,
        "peak_day": peak_day,
        # % of an average day (100 = a typical day; >100 = running hotter).
        "pct_of_avg": _pct(today_tokens, avg_per_day) if avg_per_day else 0.0,
        # % of the busiest day in the window — a soft "headroom vs your own peak".
        "pct_of_peak": _pct(today_tokens, peak_day) if peak_day else 0.0,
        "has_baseline": avg_per_day > 0,
    }

    result = {
        "provider": "ollama",
        "label": "Ollama Cloud",
        "available": True,
        "totals": totals,
        # Normalized fields for the unified cross-provider roll-up:
        "grand_total_tokens": totals["total_tokens"],
        "today_tokens": relative.get("today_tokens", 0),
        "week_tokens": week_tokens,
        "session_tokens": session_tokens,
        "cost_est_usd": 0.0,  # No per-token cost is available.
        "by_model": sorted(by_model.values(), key=lambda x: -x["total_tokens"]),
        "by_day": days14,
        "relative": relative,
        "recent": recent,
        "models": get_ollama_models(),
        "log_present": OLL_USAGE_LOG.exists(),
    }
    _CACHE["ollama"] = (now, result)
    return result


def get_ollama_usage() -> dict:
    """Overlay account usage on the independently cached local history."""
    history = get_ollama_history()
    key_present = get_ollama_cloud_key() is not None
    account = ollama_account.cloud_snapshot()
    balance = account.get("balance") or {}
    source = "ollama_api" if balance else "unavailable"
    tier = balance.get("tier")
    capacity = {"source": source, "tier": tier if tier in ("free", "pro", "max") else None}
    for name, window_label in (("session", "5h rolling"), ("weekly", "7 days")):
        window = balance.get(name) or {}
        capacity[name] = {
            "pct": window.get("pct"),
            "resets_at": window.get("resets_at"),
            "window": window_label,
        }

    unavailable = "Ollama balance unavailable" if key_present else "Ollama API key is not configured"
    result = {
        **history,
        "key_present": key_present,
        "capacity": capacity,
        "health": {
            "healthy": bool(balance),
            "source": source,
            "reason": "Ollama Cloud API" if balance else account.get("balance_error") or unavailable,
        },
    }
    if "usage_24h" in account:
        result["usage_24h"] = account["usage_24h"]
    else:
        result["usage_24h_error"] = account.get("usage_24h_error") or "Ollama 24-hour usage unavailable"
    return result


def log_ollama_completion(model: str, usage: dict, metadata: dict = None) -> dict:
    """Back-compat: append a usage record from the API endpoint."""
    try:
        OLL_USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": int(time.time()),
            "model": model,
            "prompt_tokens": (usage or {}).get("prompt_tokens", 0),
            "completion_tokens": (usage or {}).get("completion_tokens", 0),
            "total_tokens": (usage or {}).get("total_tokens", 0),
        }
        with open(OLL_USAGE_LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")
        _CACHE["ollama"] = (0.0, None)  # invalidate
        return rec
    except Exception as e:
        return {"error": str(e)}


# ---- Claude Max (from local transcripts) ----

def _model_family(model: str) -> str:
    m = (model or "").lower()
    for fam in ("opus", "sonnet", "haiku", "fable", "mythos"):
        if fam in m:
            return fam
    return "other"


def _rate(model: str):
    return CLAUDE_RATES.get(_model_family(model), CLAUDE_RATES["_default"])


def _last_days(by_day: dict, n: int) -> list:
    """Return [{day,label,tokens}] for the last n calendar days, oldest→newest."""
    today = datetime.date.today()
    out = []
    for i in range(n - 1, -1, -1):
        d = today - datetime.timedelta(days=i)
        key = d.strftime("%Y-%m-%d")
        out.append({"day": key, "label": d.strftime("%b %-d"), "tokens": by_day.get(key, 0)})
    return out


def get_claude_usage() -> dict:
    """Aggregate real Claude Code token usage from local transcripts."""
    now = time.time()
    ts, cached = _CACHE["claude"]
    if cached is not None and now - ts < _TTL:
        return cached

    totals = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "messages": 0}
    by_model = {}
    by_day = {}
    by_project = {}
    cost_est = 0.0
    today_key = datetime.date.today().strftime("%Y-%m-%d")
    week_cut = time.time() - 7 * 86400
    session_cut = time.time() - 5 * 3600   # Claude's real window is 5h rolling
    today_tokens = 0
    week_tokens = 0
    session_tokens = 0

    if CLAUDE_PROJECTS.exists():
        cutoff = time.time() - 30 * 86400  # only scan the last 30 days of files
        files = [f for f in CLAUDE_PROJECTS.glob("*/*.jsonl")
                 if f.stat().st_mtime > cutoff]
        for f in files:
            home_slug = str(Path.home()).replace("/", "-") + "-"
            proj = f.parent.name.replace(home_slug, "").replace("-", "/")
            try:
                fh = open(f, "r", encoding="utf-8", errors="ignore")
            except Exception:
                continue
            with fh:
                for line in fh:
                    if '"output_tokens"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    msg = d.get("message") or {}
                    u = msg.get("usage")
                    if not isinstance(u, dict):
                        continue
                    model = msg.get("model", "")
                    i_tok = u.get("input_tokens", 0) or 0
                    o_tok = u.get("output_tokens", 0) or 0
                    cr = u.get("cache_read_input_tokens", 0) or 0
                    cc = u.get("cache_creation_input_tokens", 0) or 0
                    totals["input"] += i_tok
                    totals["output"] += o_tok
                    totals["cache_read"] += cr
                    totals["cache_creation"] += cc
                    totals["messages"] += 1
                    tok = i_tok + o_tok + cr + cc

                    fam = _model_family(model) if model else "other"
                    bm = by_model.setdefault(fam, {"model": fam, "input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "messages": 0, "cost_est": 0.0})
                    bm["input"] += i_tok; bm["output"] += o_tok
                    bm["cache_read"] += cr; bm["cache_creation"] += cc
                    bm["messages"] += 1

                    r_in, r_out = _rate(model)
                    c = (i_tok + cc) / 1e6 * r_in + cr / 1e6 * (r_in * 0.1) + o_tok / 1e6 * r_out
                    cost_est += c
                    bm["cost_est"] += c

                    by_project[proj] = by_project.get(proj, 0) + tok

                    ts_iso = d.get("timestamp")
                    if ts_iso:
                        try:
                            dt = datetime.datetime.fromisoformat(ts_iso.replace("Z", "+00:00")).astimezone()
                            dk = dt.strftime("%Y-%m-%d")
                            by_day[dk] = by_day.get(dk, 0) + tok
                            if dk == today_key:
                                today_tokens += tok
                            if dt.timestamp() > week_cut:
                                week_tokens += tok
                            if dt.timestamp() > session_cut:
                                session_tokens += tok
                        except Exception:
                            pass

    top_projects = sorted(
        ({"project": k, "tokens": v} for k, v in by_project.items()),
        key=lambda x: -x["tokens"])[:8]

    sub = get_claude_subscription_info()
    tier = sub.get("rate_limit_tier") or ""
    plan = sub.get("plan") or _plan_label(sub.get("organization_type"), tier)

    # Prefer the REAL rolling-window numbers from Claude Code's usage API
    # (five_hour session + seven_day weekly, true % + reset time). Only if that's
    # unavailable do we fall back to an estimated ceiling over local tokens.
    live = get_claude_live_limits()
    if live.get("available"):
        limits = {
            "session": {                       # the 5-hour rolling window
                "pct": live["five_hour"]["pct"],
                "resets_at": live["five_hour"]["resets_at"],
                "window": "5h rolling",
            },
            "weekly": {
                "pct": live["seven_day"]["pct"],
                "resets_at": live["seven_day"]["resets_at"],
                "window": "7 days",
            },
            "raw": live.get("limits", []),     # per-scope limits (opus/weekly/etc.)
            "tier": tier,
            "plan": plan,
            "source": "live",                  # real numbers from Claude's usage API
        }
    else:
        weekly_budget = _weekly_budget(tier)
        session_budget = _session_budget(weekly_budget)
        est_source = "manual" if os.environ.get("HERMES_CLAUDE_WEEKLY_TOKEN_BUDGET") else "estimate"
        limits = {
            "session": {
                "used": session_tokens, "limit": session_budget,
                "pct": _pct(session_tokens, session_budget),
                "remaining": max(0, session_budget - session_tokens),
                "window": "5h rolling",
            },
            "weekly": {
                "used": week_tokens, "limit": weekly_budget,
                "pct": _pct(week_tokens, weekly_budget),
                "remaining": max(0, weekly_budget - week_tokens),
                "window": "7 days",
            },
            "tier": tier,
            "plan": plan,
            "source": est_source,              # 'estimate' | 'manual' — live API unavailable
            # Surface WHY the live API is unavailable so the UI can warn instead
            # of silently showing estimates. 401 → the OAuth token expired (Claude
            # Code refreshes it on its next run).
            "live_unavailable": True,
            "live_http_status": live.get("http_status"),
            "live_error": live.get("error"),
            "token_expired": live.get("http_status") == 401,
        }

    result = {
        "provider": "claude",
        "label": "Claude Max",
        "available": True,
        "subscription": sub,
        "limits": limits,
        "totals": totals,
        "grand_total_tokens": totals["input"] + totals["output"] + totals["cache_read"] + totals["cache_creation"],
        "today_tokens": today_tokens,
        "week_tokens": week_tokens,
        "session_tokens": session_tokens,
        "cost_est_usd": round(cost_est, 2),
        "by_model": sorted(by_model.values(), key=lambda x: -(x["input"] + x["output"] + x["cache_read"] + x["cache_creation"])),
        "by_day": _last_days(by_day, 14),
        "top_projects": top_projects,
    }
    _CACHE["claude"] = (now, result)
    return result


def _plan_label(org_type: str, tier: str) -> str:
    """Human-readable plan name from the config's org type + rate-limit tier."""
    t = (tier or "").lower()
    if "20x" in t:
        return "Claude Max 20×"
    if "5x" in t:
        return "Claude Max 5×"
    o = (org_type or "").lower()
    if "max" in o:
        return "Claude Max"
    if "pro" in o:
        return "Claude Pro"
    return org_type or "Claude"


def get_claude_subscription_info() -> dict:
    data = load_json(CLAUDE_JSON, {})
    oauth = data.get("oauthAccount", {})
    if not oauth:
        return {"available": False}
    tier = oauth.get("organizationRateLimitTier") or oauth.get("userRateLimitTier") or "unknown"
    org_type = oauth.get("organizationType")
    return {
        "available": True,
        "email": oauth.get("emailAddress"),
        "display_name": oauth.get("displayName"),
        "organization": oauth.get("organizationName"),
        "organization_type": org_type,
        "rate_limit_tier": tier,
        "plan": _plan_label(org_type, tier),
        "has_extra_usage": oauth.get("hasExtraUsageEnabled", False),
    }


def get_usage_summary(limit: int = 100, *, include_unified: bool = False) -> dict:
    """Backward-compatible summary: {claude: ..., ollama: ..., fetched_at: ...}.

    Still returns the per-provider dicts at the top level (the dashboard
    template and MCP tool read data.claude / data.ollama). When requested, the
    unified roll-up supplies those same fields without another provider fetch.
    """
    if include_unified:
        unified = _providers.get_unified_summary()
        return {
            "claude": unified["providers"].get("claude", {}),
            "ollama": unified["providers"].get("ollama", {}),
            "fetched_at": unified["fetched_at"],
            "unified": unified,
        }
    return {
        "claude": get_claude_usage(),
        "ollama": get_ollama_usage(),
        "fetched_at": int(time.time()),
    }


# ---------------------------------------------------------------------------
# Provider adapter wrappers — wire existing functions into the registry.
# This lets providers.get_unified_summary() produce cross-provider roll-ups
# without duplicating any aggregation logic. New providers just need a new
# adapter class + register_adapter() call.
# ---------------------------------------------------------------------------

from . import providers as _providers  # noqa: E402


class ClaudeAdapter(_providers.ProviderAdapter):
    """Claude Max usage — aggregated from local Claude Code transcripts."""

    name = "claude"
    label = "Claude Max"

    def fetch(self) -> dict:
        return get_claude_usage()

    def invalidate_cache(self) -> None:
        invalidate_claude_cache()


class OllamaAdapter(_providers.ProviderAdapter):
    """Ollama Cloud account usage and locally aggregated history."""

    name = "ollama"
    label = "Ollama Cloud"

    def fetch(self) -> dict:
        return get_ollama_usage()

    def invalidate_cache(self) -> None:
        invalidate_ollama_cache()


# Register adapters on import (idempotent — registry is a dict keyed by name).
_providers.register_adapter(ClaudeAdapter())
_providers.register_adapter(OllamaAdapter())
