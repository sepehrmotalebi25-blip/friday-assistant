"""The action allowlist and its parameter validation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.actions import ActionContext, ActionRequest, ActionResult, build_registry
from friday.actions import web
from friday.actions.base import ActionRejected, ActionRegistry, ActionSpec, Param


def _context() -> ActionContext:
    return ActionContext(
        settings=None,
        snapshot_provider=lambda: {
            "cpu_percent": 12.4,
            "ram_percent": 48.0,
            "ram_used_gb": 7.7,
            "ram_total_gb": 16.0,
            "gpu_percent": None,
            "gpu_name": "Intel(R) HD Graphics 5500",
            "battery_percent": 72,
            "battery_charging": True,
        },
    )


class AllowlistTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = build_registry(_context())

    def test_expected_actions_are_registered(self) -> None:
        names = set(self.registry.names())
        for expected in (
            "app.launch",
            "app.close",
            "app.status",
            "volume.set",
            "volume.adjust",
            "volume.mute",
            "brightness.set",
            "wifi.set",
            "bluetooth.set",
            "screenshot.capture",
            "web.search",
            "settings.open",
            "device.info",
            "system.report",
            "battery.report",
        ):
            self.assertIn(expected, names)

    def test_unknown_action_is_blocked(self) -> None:
        result = self.registry.dispatch(ActionRequest("shell.exec", {"command": "format c:"}))
        self.assertFalse(result.ok)
        self.assertIn("Blocked", result.detail)

    def test_out_of_range_is_rejected(self) -> None:
        result = self.registry.dispatch(ActionRequest("volume.set", {"percent": 150}))
        self.assertFalse(result.ok)
        self.assertIn("at most 100", result.detail)

    def test_unknown_parameter_is_rejected(self) -> None:
        result = self.registry.dispatch(
            ActionRequest("volume.set", {"percent": 20, "device": "speakers"})
        )
        self.assertFalse(result.ok)
        self.assertIn("Unexpected parameter", result.detail)

    def test_empty_required_text_is_rejected(self) -> None:
        result = self.registry.dispatch(ActionRequest("app.launch", {"app": "   "}))
        self.assertFalse(result.ok)

    def test_choice_parameter_is_enforced(self) -> None:
        result = self.registry.dispatch(ActionRequest("settings.open", {"page": "cmd"}))
        self.assertFalse(result.ok)
        self.assertIn("must be one of", result.detail)

    def test_real_report_reads_the_snapshot(self) -> None:
        result = self.registry.dispatch(ActionRequest("system.report"))
        self.assertTrue(result.ok)
        self.assertIn("CPU 12%", result.detail)
        self.assertIn("unavailable", result.detail)  # GPU with no reading

    def test_battery_report_marks_charging(self) -> None:
        result = self.registry.dispatch(ActionRequest("battery.report"))
        self.assertTrue(result.ok)
        self.assertTrue(result.data["charging"])
        self.assertEqual(result.data["percent"], 72)

    def test_describe_covers_every_action(self) -> None:
        described = self.registry.describe()
        self.assertEqual(len(described), len(self.registry.names()))
        self.assertTrue(all("name" in row and "summary" in row for row in described))

    def test_sensitive_actions_are_flagged(self) -> None:
        described = {row["name"]: row for row in self.registry.describe()}
        self.assertTrue(described["app.close"]["sensitive"])
        self.assertTrue(described["wifi.set"]["sensitive"])


class HandlerTests(unittest.TestCase):
    def test_handler_exception_becomes_a_failed_result(self) -> None:
        registry = ActionRegistry()

        def boom(_params):
            raise RuntimeError("hardware said no")

        registry.register(ActionSpec("test.boom", "explodes", boom))
        result = registry.dispatch(ActionRequest("test.boom"))
        self.assertFalse(result.ok)
        self.assertIn("hardware said no", result.detail)

    def test_invalid_handler_return_is_rejected(self) -> None:
        registry = ActionRegistry()
        registry.register(ActionSpec("test.bad", "returns junk", lambda _p: "done"))
        result = registry.dispatch(ActionRequest("test.bad"))
        self.assertFalse(result.ok)
        self.assertIn("invalid result", result.detail)

    def test_rejected_handler_returns_failure(self) -> None:
        registry = ActionRegistry()

        def reject(_params):
            raise ActionRejected("nope")

        registry.register(ActionSpec("test.reject", "rejects", reject))
        self.assertFalse(registry.dispatch(ActionRequest("test.reject")).ok)

    def test_integer_parameter_parses_strings(self) -> None:
        registry = ActionRegistry()
        captured = {}
        registry.register(
            ActionSpec(
                "test.int",
                "ints",
                lambda params: ActionResult(ok=True, data=dict(params)),
                {"value": Param("int", minimum=0, maximum=10)},
            )
        )
        result = registry.dispatch(ActionRequest("test.int", {"value": "7"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.data["value"], 7)

    def test_duplicate_registration_is_refused(self) -> None:
        registry = ActionRegistry()
        spec = ActionSpec("test.dup", "one", lambda _p: ActionResult(ok=True))
        registry.register(spec)
        with self.assertRaises(ValueError):
            registry.register(spec)


class WebTests(unittest.TestCase):
    def test_search_url_is_escaped(self) -> None:
        url = web.google_search_url("cats & dogs?")
        self.assertTrue(url.startswith("https://www.google.com/search?q="))
        self.assertIn("cats+%26+dogs%3F", url)

    def test_empty_query_rejected(self) -> None:
        with self.assertRaises(ActionRejected):
            web.google_search_url("   ")

    def test_settings_pages_are_allowlisted(self) -> None:
        self.assertIn("camera", web.SETTINGS_PAGES)
        self.assertTrue(web.SETTINGS_PAGES["camera"][0].startswith("ms-settings:"))

    def test_unknown_page_rejected(self) -> None:
        with self.assertRaises(ActionRejected):
            web.open_settings("shell:startup")


if __name__ == "__main__":
    unittest.main()
