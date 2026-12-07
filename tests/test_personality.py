"""Personality pools, variation and the editable profile."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday import personality
from friday.personality import Voice


class PersonalityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.voice = Voice(profile_path=personality.BUNDLED_PROFILE)

    def test_both_languages_have_core_pools(self) -> None:
        for key in ("startup", "wake", "greeting", "thanks", "alert_low_battery", "joke_intro"):
            self.assertTrue(self.voice.pick(key, "en"), key)
            self.assertTrue(self.voice.pick(key, "fa"), key)

    def test_system_prompt_in_both_languages(self) -> None:
        self.assertIn("F.R.I.D.A.Y.", self.voice.system_prompt("en"))
        self.assertTrue(self.voice.system_prompt("fa"))

    def test_no_immediate_repeats(self) -> None:
        picks = [self.voice.pick("ack", "en") for _ in range(12)]
        for previous, current in zip(picks, picks[1:]):
            self.assertNotEqual(previous, current)
        self.assertGreater(len(set(picks)), 3)

    def test_language_fallback(self) -> None:
        # Persian has no "surprise" pool, so the English text is used if present,
        # otherwise an empty string - never a crash.
        text = self.voice.pick("surprise", "fa")
        self.assertIsInstance(text, str)

    def test_fields_are_substituted(self) -> None:
        text = self.voice.pick("unknown_app", "en", name="Blender")
        self.assertIn("Blender", text)
        self.assertNotIn("{name}", text)

    def test_missing_placeholder_does_not_raise(self) -> None:
        text = self.voice.pick("volume_set", "en")
        self.assertIn("{percent}", text)  # safe fallback returns the template

    def test_joke_is_non_empty(self) -> None:
        self.assertTrue(self.voice.joke("en"))
        self.assertTrue(self.voice.joke("fa"))

    def test_unknown_key_returns_empty(self) -> None:
        self.assertEqual(self.voice.pick("no_such_key", "en"), "")

    def test_editable_profile_is_honoured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = json.loads(personality.BUNDLED_PROFILE.read_text(encoding="utf-8"))
            profile["pools"]["en"]["ack"] = ["Custom acknowledgement."]
            profile["system_prompt"]["en"] = "Custom prompt."
            path = Path(tmp) / "personality.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            voice = Voice(profile_path=path)
            self.assertEqual(voice.pick("ack", "en"), "Custom acknowledgement.")
            prompt = voice.system_prompt("en")
            self.assertTrue(prompt.startswith("Custom prompt."))
            self.assertIn("microphone recognizer accepts English speech only", prompt)
            self.assertIn("typed Persian chat is supported", prompt)


if __name__ == "__main__":
    unittest.main()
