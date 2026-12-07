"""Bilingual command parsing."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday import intents


class EnglishIntentTests(unittest.TestCase):
    def check(self, text: str, name: str, params: dict | None = None) -> None:
        intent = intents.parse(text)
        self.assertTrue(intent.is_action, f"{text!r} did not become an action: {intents.describe(intent)}")
        self.assertEqual(intent.action.name, name, text)
        if params is not None:
            self.assertEqual(dict(intent.action.params), params, text)

    def test_launch(self) -> None:
        self.check("open notepad", "app.launch", {"app": "notepad"})
        self.check("Launch Spotify", "app.launch", {"app": "spotify"})
        self.check("start visual studio code", "app.launch", {"app": "visual studio code"})

    def test_close(self) -> None:
        self.check("close chrome", "app.close", {"app": "chrome", "force": False})

    def test_status(self) -> None:
        self.check("is notepad running", "app.status", {"app": "notepad"})
        self.check("check if spotify is open", "app.status", {"app": "spotify"})

    def test_volume(self) -> None:
        self.check("volume up", "volume.adjust", {"delta": 10})
        self.check("turn it down", "volume.adjust", {"delta": -10})
        self.check("set volume to 35", "volume.set", {"percent": 35})
        self.check("volume 40%", "volume.set", {"percent": 40})
        self.check("mute", "volume.mute", {"muted": True})
        self.check("unmute", "volume.mute", {"muted": False})
        self.check("what's the volume", "volume.get", {})

    def test_brightness(self) -> None:
        self.check("brightness 60", "brightness.set", {"percent": 60})
        self.check("brighter", "brightness.adjust", {"delta": 10})
        self.check("dim the screen", "brightness.adjust", {"delta": -10})

    def test_radios(self) -> None:
        self.check("turn off wifi", "wifi.set", {"enabled": False})
        self.check("enable wi-fi", "wifi.set", {"enabled": True})
        self.check("wifi status", "wifi.status", {})
        self.check("is wifi on?", "wifi.status", {})
        self.check("disable bluetooth", "bluetooth.set", {"enabled": False})
        self.check("bluetooth on", "bluetooth.set", {"enabled": True})
        self.check("open wifi settings", "settings.open", {"page": "wifi"})

    def test_screenshot_and_search(self) -> None:
        self.check("take a screenshot", "screenshot.capture", {})
        self.check("google the weather in london", "web.search", {"query": "the weather in london"})
        self.check("search for python tutorials", "web.search", {"query": "python tutorials"})

    def test_reports(self) -> None:
        self.check("battery", "battery.report", {})
        self.check("how much battery is left", "battery.report", {})
        self.check("system status", "system.report", {})
        self.check("how's the cpu doing", "system.report", {})

    def test_devices(self) -> None:
        self.check("camera settings", "device.info", {"device": "camera"})
        self.check("microphone permissions", "device.info", {"device": "microphone"})
        self.check("location settings", "device.info", {"device": "location"})

    def test_smalltalk_and_chat(self) -> None:
        hello = intents.parse("hello")
        self.assertEqual(hello.kind, "smalltalk")
        self.assertEqual(hello.key, "greeting")
        self.assertEqual(intents.parse("tell me a joke").key, "joke")
        self.assertEqual(intents.parse("who are you").key, "who_are_you")

        chat = intents.parse("explain the difference between TCP and UDP")
        self.assertEqual(chat.kind, "chat")
        self.assertEqual(chat.language, "en")

    def test_addresses_never_become_url_actions(self) -> None:
        # An address is only ever treated as an application name to look up; the
        # parser has no way to turn text into a URL that gets opened.
        intent = intents.parse("open https://example.com/evil.exe")
        self.assertTrue(intent.is_action)
        self.assertEqual(intent.action.name, "app.launch")
        self.assertEqual(intents.parse("go to https://example.com").kind, "chat")

    def test_yes_and_no(self) -> None:
        for word in ("yes", "yeah", "بله", "آره"):
            self.assertTrue(intents.is_yes(word), word)
        for word in ("no", "nope", "نه"):
            self.assertTrue(intents.is_no(word), word)


class PersianIntentTests(unittest.TestCase):
    def check(self, text: str, name: str, params: dict | None = None) -> None:
        intent = intents.parse(text)
        self.assertTrue(intent.is_action, f"{text!r} -> {intents.describe(intent)}")
        self.assertEqual(intent.action.name, name, text)
        if params is not None:
            self.assertEqual(dict(intent.action.params), params, text)

    def test_language_detection(self) -> None:
        self.assertEqual(intents.detect_language("سلام فرایدی"), "fa")
        self.assertEqual(intents.detect_language("hello"), "en")

    def test_open_and_close(self) -> None:
        self.check("اسپاتیفای را باز کن", "app.launch", {"app": "اسپاتیفای"})
        self.check("نوت پد را باز کن", "app.launch", {"app": "نوت پد"})
        self.check("کروم را ببند", "app.close", {"app": "کروم", "force": False})

    def test_volume(self) -> None:
        self.check("صدا را زیاد کن", "volume.adjust", {"delta": 10})
        self.check("صدا را کم کن", "volume.adjust", {"delta": -10})
        self.check("صدا ۴۰", "volume.set", {"percent": 40})
        self.check("صدا را قطع کن", "volume.mute", {"muted": True})

    def test_brightness_and_radios(self) -> None:
        self.check("روشنایی ۷۰", "brightness.set", {"percent": 70})
        self.check("وای فای را خاموش کن", "wifi.set", {"enabled": False})
        self.check("بلوتوث را روشن کن", "bluetooth.set", {"enabled": True})

    def test_search(self) -> None:
        self.check("هواشناسی را جستجو کن", "web.search", {"query": "هواشناسی"})
        self.check("جستجو کن پایتون", "web.search", {"query": "پایتون"})

    def test_screenshot_and_reports(self) -> None:
        self.check("اسکرین شات بگیر", "screenshot.capture", {})
        self.check("وضعیت سیستم", "system.report", {})
        self.check("باتری", "battery.report", {})

    def test_greeting(self) -> None:
        intent = intents.parse("سلام")
        self.assertEqual(intent.kind, "smalltalk")
        self.assertEqual(intent.key, "greeting")


class NormalisationTests(unittest.TestCase):
    def test_persian_digits_and_letters(self) -> None:
        self.assertEqual(intents.normalize("۴۲"), "42")
        self.assertEqual(intents.normalize("بازكن"), "بازکن")

    def test_zero_width_non_joiner(self) -> None:
        self.assertNotIn("\u200c", intents.normalize("می\u200cخواهم"))


if __name__ == "__main__":
    unittest.main()
