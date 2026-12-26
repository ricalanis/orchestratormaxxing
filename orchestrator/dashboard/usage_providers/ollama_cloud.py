"""Expose Ollama Cloud account readings and local history through the provider interface."""
from __future__ import annotations

from typing import Optional

from .base import UsageEvent, UsageSnapshot


class OllamaCloudProvider:
    name = "ollama_cloud"

    def _raw(self) -> dict:
        from .. import usage
        return usage.get_ollama_usage()

    def _snapshot(self) -> UsageSnapshot:
        r = self._raw()
        cap = r.get("capacity", {}) or {}
        health = r.get("health", {}) or {}
        session = cap.get("session") or {}
        weekly = cap.get("weekly") or {}
        return UsageSnapshot(
            provider=self.name,
            healthy=bool(health.get("healthy")),
            session_pct=session.get("pct"),
            weekly_pct=weekly.get("pct"),
            tier=cap.get("tier"),
            source=health.get("source") or cap.get("source"),
            reason=health.get("reason"),
            detail={
                "key_present": r.get("key_present"),
                "totals": r.get("totals"),
                "session_resets_at": session.get("resets_at"),
                "weekly_resets_at": weekly.get("resets_at"),
                "usage_24h": r.get("usage_24h"),
                "usage_24h_error": r.get("usage_24h_error"),
                "log_present": r.get("log_present"),
            },
        )

    # Both windows are supplied by the same account balance endpoint.
    def get_session_usage(self) -> Optional[UsageSnapshot]:
        return self._snapshot()

    def get_period_usage(self) -> Optional[UsageSnapshot]:
        return self._snapshot()

    def get_history(self, limit: int = 100) -> list[UsageEvent]:
        from .. import usage
        r = usage.get_ollama_history()
        out = []
        for e in (r.get("recent") or [])[:limit]:
            out.append(UsageEvent(
                ts=int(e.get("ts") or 0),
                provider=self.name,
                model=e.get("model") or "unknown",
                total_tokens=int(e.get("total_tokens") or 0),
            ))
        return out

    def is_healthy(self) -> bool:
        return bool(self._raw().get("health", {}).get("healthy"))
