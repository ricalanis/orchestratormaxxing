"""Ollama account readings, local activity and legacy store compatibility."""

import io
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from dashboard import ollama_account
from dashboard import scrape_ollama_usage as scraper
from dashboard import usage


class OllamaScrapeStore(unittest.TestCase):
    def test_failed_attempt_preserves_last_good_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "ollama-usage.json"
            good = {
                "ok": True,
                "scraped_at": int(time.time()) - 60,
                "session_pct": 2.5,
                "weekly_pct": 1.2,
                "tier": "max",
            }
            with mock.patch.object(scraper, "STORE", store):
                scraper._write(good)
                scraper._write({
                    "ok": False,
                    "reason": "page still loading",
                    "scraped_at": int(time.time()),
                })

            saved = json.loads(store.read_text())
            self.assertFalse(saved["ok"])
            self.assertEqual(saved["last_good"]["tier"], "max")
            self.assertEqual(saved["last_good"]["weekly_pct"], 1.2)

            with mock.patch.object(usage, "OLLAMA_SCRAPE_FILE", store):
                reading = usage.get_ollama_scraped()
                meta = usage.get_ollama_scrape_meta()

            self.assertEqual(reading["tier"], "max")
            self.assertEqual(reading["session_pct"], 2.5)
            self.assertEqual(reading["refresh_error"], "page still loading")
            self.assertFalse(meta["ok"])
            self.assertTrue(meta["using_last_good"])


class OllamaCapacityFallback(unittest.TestCase):
    def test_missing_real_scrape_never_fabricates_free_100_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                key: value for key, value in os.environ.items()
                if not key.startswith("HERMES_OLLAMA_")
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(usage, "OLLAMA_SCRAPE_FILE", root / "missing.json"),
                mock.patch.object(usage, "OLL_USAGE_LOG", root / "missing.jsonl"),
                mock.patch.object(usage, "HERMES_STATE_DB", root / "missing.db"),
                mock.patch.object(usage, "get_ollama_models", return_value=[]),
                mock.patch.dict(os.environ, HOME=tmp),
                mock.patch.object(usage, "AUTH_FILE", root / "missing-auth.json"),
            ):
                os.environ.pop("OLLAMA_API_KEY", None)
                usage.invalidate_ollama_cache()
                result = usage.get_ollama_usage()
                usage.invalidate_ollama_cache()

            capacity = result["capacity"]
            self.assertEqual(capacity["source"], "unavailable")
            self.assertIsNone(capacity["tier"])
            self.assertIsNone(capacity["session"]["pct"])
            self.assertIsNone(capacity["weekly"]["pct"])


class OllamaAccount(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(mock.patch.dict(os.environ, HOME=str(home), OLLAMA_API_KEY="fixture-key"))
        for name in list(os.environ):
            if name.startswith("HERMES_OLLAMA_"):
                os.environ.pop(name)
        stack.enter_context(mock.patch.multiple(
            usage, OLL_USAGE_LOG=home / "calls.jsonl", HERMES_STATE_DB=home / "absent.db",
            AUTH_FILE=home / ".local/share/opencode/auth.json",
            OLLAMA_SCRAPE_FILE=home / "legacy.json", get_ollama_models=lambda: [],
            get_claude_usage=lambda: {"provider": "claude", "grand_total_tokens": 0},
        ))
        usage.invalidate_ollama_cache()
        stack.callback(usage.invalidate_ollama_cache)
        self.balance = {"included": {
            "weekly": {"remaining_percent": 99.3, "resets_at": "2027-01-01T08:30:00Z"},
            "session": {"remaining_percent": 100},
        }}
        self.activity = {"totals": {"request_count": 19, "input_tokens": 586, "raw": "private"}}
        self.http = stack.enter_context(mock.patch("urllib.request.urlopen", side_effect=self.respond))

    def respond(self, req, timeout):
        self.assertTrue(0 < timeout <= 5)
        self.assertEqual(req.get_header("Authorization"), "Bearer " + os.environ["OLLAMA_API_KEY"])
        reply = {"https://ollama.com/api/balance": self.balance,
                 "https://ollama.com/api/usage?range=24h": self.activity}[req.full_url]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())

    def test_real_window_units_and_separate_local_history(self):
        usage.OLL_USAGE_LOG.write_text(json.dumps({"ts": time.time(), "model": "mock", "total_tokens": 23}))
        got = usage.get_ollama_usage()
        cap = got["capacity"]
        self.assertEqual(cap["source"], "ollama_api")
        self.assertEqual(cap["session"]["pct"], 0)
        self.assertEqual(cap["weekly"]["pct"], 0.7)
        self.assertEqual(cap["weekly"]["resets_at"], "2027-01-01T08:30:00Z")
        self.assertEqual(got["usage_24h"], {"request_count": 19, "input_tokens": 586})
        self.assertEqual((got["totals"]["calls"], got["grand_total_tokens"]), (1, 23))
        self.assertNotIn("fixture-key", json.dumps(got))
        os.environ["OLLAMA_API_KEY"] = "another-account"
        self.balance["included"]["session"]["remaining_percent"] = 0
        self.assertEqual(usage.get_ollama_usage()["capacity"]["session"]["pct"], 100)
        self.assertEqual(cap["session"]["pct"], 0)

    def test_no_credential_or_failed_balance_never_uses_legacy_reading(self):
        usage.OLLAMA_SCRAPE_FILE.write_text(json.dumps({
            "ok": True, "scraped_at": time.time(), "session_pct": 71, "weekly_pct": 99}))
        os.environ.pop("OLLAMA_API_KEY")
        self.assertEqual(usage.get_ollama_usage()["capacity"]["source"], "unavailable")
        self.http.assert_not_called()
        for case, broken in enumerate(({"included": {}}, TimeoutError("private"))):
            os.environ["OLLAMA_API_KEY"] = f"fixture-key-{case}"
            self.balance = broken
            got = usage.get_ollama_usage()
            self.assertFalse(got["health"]["healthy"])
            self.assertIsNone(got["capacity"]["session"]["pct"])
            self.assertIsNone(got["capacity"]["weekly"]["pct"])
            self.assertEqual(got["usage_24h"]["request_count"], 19)
            self.assertNotIn("private", json.dumps(got))

    def test_on_demand_coalesces_reads_and_observes_retry_after(self):
        self.activity = HTTPError("https://ollama.com/api/usage", 429, "private", {"Retry-After": "120"}, None)
        with mock.patch("time.time", return_value=1000):
            with ThreadPoolExecutor(4) as pool:
                snapshots = list(pool.map(lambda _: ollama_account.cloud_snapshot(), range(4)))
        self.assertTrue(all(s["usage_24h_error"] == "HTTP 429" and "balance" in s for s in snapshots))
        with mock.patch("time.time", return_value=1091):
            self.assertEqual(ollama_account.cloud_snapshot()["usage_24h_error"], "HTTP 429")
        self.assertEqual(self.http.call_count, 2)
        self.activity = {"totals": {"request_count": 0}}
        with mock.patch("time.time", return_value=1121):
            self.assertEqual(ollama_account.cloud_snapshot()["usage_24h"], {"request_count": 0})
        self.assertEqual(self.http.call_count, 4)

    def test_get_and_authorized_refresh_use_the_same_account_without_scraping(self):
        from starlette.testclient import TestClient
        with mock.patch("dashboard.migrations.runner.run"):
            from dashboard import api
        with (mock.patch.dict(os.environ, TESTING=""),
              mock.patch.object(api, "_DASH_TOKEN", "test-dashboard"),
              mock.patch("subprocess.run", side_effect=AssertionError("unexpected subprocess")),
              TestClient(api.app) as client):
            os.environ.pop("TESTING", None)
            path = "/api/usage/refresh-ollama"
            self.assertEqual(client.post(path).status_code, 401)
            summary = client.get("/api/usage").json()
            self.assertEqual(summary["ollama"], summary["unified"]["providers"]["ollama"])
            self.assertEqual(summary["ollama"]["usage_24h"]["request_count"], 19)
            auth = {"Authorization": "Bearer test-dashboard"}
            result = client.post(path, headers=auth).json()
            self.assertTrue(result["ok"])
            self.assertEqual(result["usage"]["ollama"]["capacity"], summary["ollama"]["capacity"])
            self.assertEqual(self.http.call_count, 2)
            os.environ["OLLAMA_API_KEY"] = "different-fixture"
            self.balance = TimeoutError("private")
            result = client.post(path, headers=auth).json()
            self.assertFalse(result["ok"])
            self.assertIsNone(result["usage"]["ollama"]["capacity"]["weekly"]["pct"])
            self.assertNotIn("private", json.dumps(result))


if __name__ == "__main__":
    unittest.main(verbosity=2)
