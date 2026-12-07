"""Friday's voice.

Every spoken line comes from a pool, so she sounds alive instead of like a
recorded announcement. :meth:`Voice.pick` remembers the recent choices and
refuses to repeat a line until the rest of the pool has been used.

The pools and the language-model system prompt live in one editable JSON file,
``%APPDATA%\\Friday\\personality.json``. A copy is seeded from the bundled
profile the first time she runs, and the file is re-read whenever the settings
dialog reloads her personality.
"""
from __future__ import annotations

import copy
import json
import random
import shutil
import threading
from pathlib import Path
from typing import Any

from . import paths

BUNDLED_PROFILE = paths.resource_dir() / "personality.json"
LANGS = ("en", "fa")


class PersonalityError(RuntimeError):
    pass


def ensure_user_profile() -> Path:
    """Copy the bundled profile to the user's config folder once."""
    target = paths.personality_file()
    if target.is_file():
        return target
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BUNDLED_PROFILE, target)
    except OSError:
        return BUNDLED_PROFILE
    return target


class Voice:
    """Picks bilingual lines without repeating itself."""

    def __init__(self, profile_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._recent: dict[tuple[str, str], list[str]] = {}
        self._profile: dict[str, Any] = {}
        self.profile_path = Path(profile_path) if profile_path else ensure_user_profile()
        self.last_error = ""
        self.reload()

    # ------------------------------------------------------------- profile
    def reload(self) -> None:
        """Load the user's profile and safely merge in new Friday defaults."""
        with self._lock:
            try:
                defaults = json.loads(BUNDLED_PROFILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                defaults = {"version": 2, "pools": {"en": {}, "fa": {}}, "style": {}}
            loaded = None
            source = self.profile_path
            for candidate in (self.profile_path, BUNDLED_PROFILE):
                try:
                    candidate_data = json.loads(Path(candidate).read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    self.last_error = f"Could not read personality profile: {exc}"
                    continue
                if isinstance(candidate_data, dict) and isinstance(candidate_data.get("pools"), dict):
                    loaded = candidate_data
                    source = Path(candidate)
                    break
            if loaded is None:
                self._profile = copy.deepcopy(defaults)
                self.last_error = self.last_error or "Personality profile is empty."
                return

            merged = copy.deepcopy(defaults)
            loaded_version = int(loaded.get("version", 1) or 1)
            # Keep custom user values but fill newly introduced pools and defaults.
            for key, value in loaded.items():
                if key not in ("pools", "jokes", "system_prompt", "style"):
                    merged[key] = value
            for section in ("pools", "jokes"):
                user_section = loaded.get(section, {})
                default_section = defaults.get(section, {})
                if not isinstance(user_section, dict):
                    user_section = {}
                merged_section = copy.deepcopy(default_section)
                for lang, items in user_section.items():
                    if not isinstance(items, dict):
                        merged_section[lang] = items
                        continue
                    target = merged_section.setdefault(lang, {})
                    for pool_name, pool_values in items.items():
                        if isinstance(pool_values, list) and isinstance(target.get(pool_name), list):
                            if loaded_version < 2:
                                # One-time upgrade: retain old phrases and add new bundled
                                # defaults. Version-2 custom pools are intentional overrides.
                                target[pool_name] = list(dict.fromkeys([*pool_values, *target[pool_name]]))
                            else:
                                target[pool_name] = list(pool_values)
                        else:
                            target[pool_name] = pool_values
                merged[section] = merged_section
            prompts = copy.deepcopy(defaults.get("system_prompt", {}))
            if isinstance(loaded.get("system_prompt"), dict):
                prompts.update(loaded["system_prompt"])
            merged["system_prompt"] = prompts
            style = copy.deepcopy(defaults.get("style", {}))
            if isinstance(loaded.get("style"), dict):
                style.update(loaded["style"])
            merged["style"] = style
            merged["version"] = 2
            self._profile = merged
            self._recent.clear()
            self.last_error = ""
            # Persist the migration once, preserving custom pools and prompts.
            if source == self.profile_path and self.profile_path != BUNDLED_PROFILE and loaded.get("version", 1) < 2:
                try:
                    self.profile_path.parent.mkdir(parents=True, exist_ok=True)
                    self.profile_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                except OSError as exc:
                    self.last_error = f"Profile loaded, but the updated defaults could not be saved: {exc}"

    @property
    def profile(self) -> dict[str, Any]:
        return self._profile

    def languages(self) -> list[str]:
        pools = self._profile.get("pools", {})
        return [lang for lang in LANGS if pools.get(lang)]

    def keys(self, lang: str = "en") -> list[str]:
        pools = self._profile.get("pools", {})
        return sorted(pools.get(lang, {}).keys())

    def _pool(self, key: str, lang: str) -> list[str]:
        pools = self._profile.get("pools", {})
        pool = pools.get(lang, {}).get(key)
        if not pool:
            pool = pools.get("en", {}).get(key)
        if not pool:
            return []
        return [str(line) for line in pool if str(line).strip()]

    # --------------------------------------------------------------- lines
    def pick(self, key: str, lang: str = "en", **fields: Any) -> str:
        """Return a varied line for ``key``, formatted with ``fields``."""
        language = lang if lang in LANGS else "en"
        fields.setdefault("t", self._profile.get("title") or "sir")
        with self._lock:
            pool = self._pool(key, language)
            if not pool:
                pool = self._pool(key, "en")
            if not pool:
                return ""
            bucket = (language, key)
            used = self._recent.setdefault(bucket, [])
            fresh = [line for line in pool if line not in used]
            if not fresh:
                used.clear()
                fresh = list(pool)
            choice = random.choice(fresh)
            used.append(choice)
            keep = max(1, min(3, len(pool) - 1))
            del used[:-keep]
        return _safe_format(choice, fields)

    def has(self, key: str) -> bool:
        return bool(self._pool(key, "en") or self._pool(key, "fa"))

    def joke(self, lang: str = "en") -> str:
        language = lang if lang in LANGS else "en"
        jokes = self._profile.get("jokes", {}).get(language) or self._profile.get(
            "jokes", {}
        ).get("en") or []
        if not jokes:
            return ""
        with self._lock:
            bucket = (language, "__joke__")
            used = self._recent.setdefault(bucket, [])
            fresh = [j for j in jokes if j not in used]
            if not fresh:
                used.clear()
                fresh = list(jokes)
            chosen = random.choice(fresh)
            used.append(chosen)
            if len(used) > max(1, len(jokes) // 2):
                del used[:-3]
        intro = self.pick("joke_intro", language)
        tail = self.pick("joke_tail", language) if random.random() < 0.3 else ""
        parts = [intro, chosen, tail]
        return " ".join(part for part in parts if part)

    def system_prompt(self, lang: str = "en") -> str:
        prompts = self._profile.get("system_prompt", {})
        language = lang if lang in LANGS else "en"
        prompt = str(prompts.get(language) or prompts.get("en") or "")
        style = self._profile.get("style", {}) if isinstance(self._profile.get("style"), dict) else {}
        wit = max(0, min(100, int(style.get("wit", 78) or 0)))
        warmth = max(0, min(100, int(style.get("warmth", 72) or 0)))
        detail = max(0, min(100, int(style.get("detail", 35) or 0)))
        title = str(self._profile.get("title") or "").strip()
        wit_note = "very restrained" if wit < 30 else "light and understated" if wit < 70 else "noticeably dry and witty, never rude"
        warmth_note = "calm and professional" if warmth < 30 else "warm but composed" if warmth < 70 else "warm, attentive and reassuring"
        detail_note = "brief: one or two sentences" if detail < 35 else "balanced: a few useful sentences" if detail < 70 else "detailed when the task genuinely needs it"
        title_note = f"The user's preferred form of address is '{title}'; use it sparingly, never in every reply." if title else "Do not use a form of address or title unless asked."
        contract = (
            "\n\nPERSONA TUNING: "
            f"Humour: {wit_note}. Warmth: {warmth_note}. Detail: {detail_note}. "
            f"{title_note} "
            "For typed messages, reply in the language of that message unless the user explicitly "
            "requests another language. The microphone recognizer accepts English speech only; "
            "typed Persian chat is supported and may be spoken aloud using the Persian TTS voice. "
            "Never imply that spoken Persian is supported."
        )
        return prompt + contract

    def spoken_name(self) -> str:
        return str(self._profile.get("spoken_name") or "Friday")


def _safe_format(template: str, fields: dict[str, Any]) -> str:
    """Format without exploding on a hand-edited profile with a bad placeholder."""
    if not fields:
        return template
    try:
        return template.format(**fields)
    except (KeyError, IndexError, ValueError):
        return template
