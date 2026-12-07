"""Bilingual (English/Persian) command understanding.

The parser turns *spoken text* into either one validated action request or a
chat turn. It never builds commands: it only picks a name from the action
allowlist and fills declared parameters, so nothing a language model produces
can reach Windows as code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .actions.base import ActionRequest

PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")

ACTIONS = {
    "open": "app.launch",
    "close": "app.close",
    "status": "app.status",
    "vol_up": "volume.adjust",
    "vol_down": "volume.adjust",
    "vol_set": "volume.set",
    "vol_mute": "volume.mute",
    "vol_get": "volume.get",
    "bright_up": "brightness.adjust",
    "bright_down": "brightness.adjust",
    "bright_set": "brightness.set",
    "bright_get": "brightness.get",
    "wifi": "wifi.set",
    "wifi_status": "wifi.status",
    "bt": "bluetooth.set",
    "bt_status": "bluetooth.status",
    "screenshot": "screenshot.capture",
    "search": "web.search",
    "settings": "settings.open",
    "device": "device.info",
    "battery": "battery.report",
    "system": "system.report",
}

VOLUME_STEP = 10
BRIGHTNESS_STEP = 10

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_WIFI_WORDS = r"(?:wi[\s-]?fi|wifi|wireless|وای[\s-]?فای|وایفای|وایرلس)"
_BLUETOOTH_WORDS = r"(?:blue[\s-]?tooth|بلوتوث)"
_VOLUME_WORDS = r"(?:volume|sound|audio|صدا|ولوم|بلندی صدا)"
_BRIGHTNESS_WORDS = r"(?:brightness|screen brightness|display brightness|روشنایی|نور صفحه|نور نمایشگر)"
_ON_WORDS = ("on", "enable", "enabled", "activate", "turn on", "روشن", "وصل", "فعال")
_OFF_WORDS = ("off", "disable", "disabled", "deactivate", "turn off", "خاموش", "قطع", "غیرفعال")


@dataclass
class Intent:
    kind: str  # action | chat | smalltalk
    language: str = "en"
    action: ActionRequest | None = None
    key: str = ""
    text: str = ""
    raw: str = ""
    confidence: float = 1.0

    @property
    def is_action(self) -> bool:
        return self.kind == "action" and self.action is not None


def detect_language(text: str) -> str:
    return "fa" if PERSIAN_RE.search(text or "") else "en"


def normalize(text: str) -> str:
    """Fold Persian variants, digits and whitespace for matching."""
    value = (text or "").replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    value = value.translate(_DIGITS)
    value = value.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه")
    value = value.replace("أ", "ا").replace("إ", "ا")
    value = re.sub(r"[«»\"“”]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _lower(text: str) -> str:
    return normalize(text).lower()


def _clean_name(value: str) -> str:
    name = normalize(value)
    name = re.sub(r"^(?:the|a|an|my)\s+", "", name, flags=re.IGNORECASE)
    name = re.sub(r"^(?:برنامه|اپلیکیشن|نرم افزار|اپ)\s+", "", name)
    name = re.sub(r"\s+(?:app|application|program|برنامه|اپلیکیشن|نرم افزار|اپ)$", "", name, flags=re.IGNORECASE)
    name = name.strip(" .!?،,;:")
    return name.strip()


def _has_any(text: str, words: tuple[str, ...]) -> bool:
    """Word-aware match for ASCII tokens, substring match for Persian words."""
    for word in words:
        if word.isascii():
            if re.search(rf"\b{re.escape(word)}\b", text):
                return True
        elif word in text:
            return True
    return False


_FA_LETTERS = "\u0600-\u06FF"


def _has_token(text: str, words: tuple[str, ...]) -> bool:
    """Whole-word match for ASCII *and* Persian words.

    Substring matching is wrong for short words: "ram" is inside "Telegram" and
    "program", and the Persian "رم" is inside many longer words.
    """
    for word in words:
        if word.isascii():
            pattern = rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])"
        else:
            pattern = rf"(?<![{_FA_LETTERS}]){re.escape(word)}(?![{_FA_LETTERS}])"
        if re.search(pattern, text):
            return True
    return False


# Speech-to-text adds punctuation ("Open Chrome.", "کروم را باز کن.") and polite filler
# that typed commands never have. These are removed before pattern matching.
_WAKE_NAME = r"(?:friday|fri\s*day|فرایدی|فرای\s*دی|فرایدی|فرای\s*دی|فراید[یی])"
_LEADING_NOISE = re.compile(
    rf"^(?:(?:hey|hi|hello|ok|okay|yo)\s+)?{_WAKE_NAME}\s*(?:جان)?\s*[,،:!.]*\s*",
    re.IGNORECASE,
)
_LEADING_POLITE = re.compile(
    r"^(?:(?:please|pls|kindly|could you|can you|would you|will you|i want you to|i need you to|"
    r"i want to|i would like to|لطفا|لطفاً|خواهش میکنم|میشه|می شه|میتونی|می تونی|میتوانی|می توانی|"
    r"ممکنه|یه لحظه)\s+)+",
    re.IGNORECASE,
)
_TRAILING_POLITE = re.compile(
    r"\s+(?:please|pls|for me|now|لطفا|لطفاً|ممنون|مرسی|خواهش میکنم|جان|ایشالا)$", re.IGNORECASE
)
_TRAILING_PUNCT = re.compile(r"[\s.!?؟،,;؛:…\"'«»]+$")


def clean_utterance(text: str) -> str:
    """Normalise a spoken or typed utterance for matching (never changes its meaning)."""
    value = normalize(text)
    for _ in range(3):
        before = value
        value = _TRAILING_PUNCT.sub("", value)
        value = _LEADING_NOISE.sub("", value, count=1)
        value = _LEADING_POLITE.sub("", value, count=1)
        value = _TRAILING_POLITE.sub("", value, count=1)
        if value == before:
            break
    return value.strip()


def _number(text: str) -> int | None:
    match = re.search(r"(\d{1,3})", text)
    if not match:
        return None
    try:
        value = int(match.group(1))
    except ValueError:
        return None
    return max(0, min(100, value))


_YES_WORDS = frozenset({
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "affirmative", "go", "do",
    "بله", "آره", "اره", "باشه", "حتما", "حتماً", "انجام", "اوکی", "تایید", "درسته", "بزن",
})
_NO_WORDS = frozenset({
    "no", "nope", "nah", "cancel", "stop", "don't", "dont", "do", "never",
    "نه", "خیر", "لغو", "نمیخوام", "نخیر", "بیخیال",
})


def _answer_words(text: str) -> list[str]:
    cleaned = clean_utterance(text).lower()
    return [word for word in re.split(r"\s+", cleaned) if word]


def is_yes(text: str) -> bool:
    words = _answer_words(text)
    if not words or len(words) > 4:
        return False
    if words[0] in {"no", "nope", "nah", "cancel", "don't", "dont", "نه", "خیر", "لغو"}:
        return False
    if words[0] in {"do", "go"}:
        return len(words) >= 2 and words[1] in {"it", "ahead"}
    return words[0] in _YES_WORDS


def is_no(text: str) -> bool:
    words = _answer_words(text)
    if not words or len(words) > 4:
        return False
    if words[0] == "do":
        return len(words) >= 2 and words[1] in {"not", "n't"}
    if words[0] == "بی" and len(words) >= 2 and words[1] == "خیال":
        return True
    return words[0] in _NO_WORDS and words[0] != "do"


def parse(text: str) -> Intent:
    raw = (text or "").strip()
    asked = raw.rstrip().endswith(("?", "؟"))
    normalized = clean_utterance(raw)
    lowered = normalized.lower()
    language = detect_language(raw)
    if not normalized:
        if normalize(raw):  # only the assistant's name was said ("Friday?", "فرایدی")
            greeted = re.search(r"\b(?:hi|hello|hey|yo)\b|سلام|درود|های", raw.lower())
            return Intent("smalltalk", language, key="greeting" if greeted else "wake", raw=raw)
        return Intent("chat", language, text="", raw=raw)

    intent = _radios(lowered, language, asked)
    if intent:
        return intent

    intent = _devices(lowered, language)
    if intent:
        return intent

    intent = _volume(lowered, language)
    if intent:
        return intent

    intent = _brightness(lowered, language)
    if intent:
        return intent

    intent = _screenshot(lowered, language)
    if intent:
        return intent

    intent = _search(normalized, lowered, language)
    if intent:
        return intent

    intent = _reports(lowered, language)
    if intent:
        return intent

    intent = _app_status(lowered, language)
    if intent:
        return intent

    intent = _open_close(lowered, language)
    if intent:
        return intent

    intent = _smalltalk(lowered, language)
    if intent:
        return intent

    return Intent("chat", language, text=normalized, raw=raw)


# --------------------------------------------------------------------- radios
_STATE_QUESTION_ENDINGS = (
    "روشنه", "خاموشه", "روشن است", "روشن هست", "خاموش است", "خاموش هست", "وصله", "وصل است",
    "وصل هست", "فعاله", "فعال است", "فعال هست", "قطعه", "قطع است", "قطع هست",
)


def _radios(lowered: str, language: str, asked: bool = False) -> Intent | None:
    for radio, pattern, action_prefix in (
        ("wifi", _WIFI_WORDS, "wifi"),
        ("bluetooth", _BLUETOOTH_WORDS, "bluetooth"),
    ):
        if not re.search(pattern, lowered):
            continue
        if any(word in lowered for word in ("settings", "setting", "تنظیمات", "permission", "دسترسی")):
            return Intent(
                "action",
                language,
                ActionRequest("settings.open", {"page": radio}),
                raw=lowered,
            )
        asking = (
            asked
            or lowered.startswith(("is ", "are ", "check ", "does ", "what ", "how ", "whether "))
            or "?" in lowered
            or "؟" in lowered
            or lowered.startswith(("آیا", "وضعیت"))
            or lowered.endswith(_STATE_QUESTION_ENDINGS)
            or lowered.endswith((" status", " state", "وضعیت"))
        )
        if asking:
            return Intent("action", language, ActionRequest(f"{action_prefix}.status"), raw=lowered)
        if _has_any(lowered, _OFF_WORDS):
            return Intent(
                "action",
                language,
                ActionRequest(f"{action_prefix}.set", {"enabled": False}),
                raw=lowered,
            )
        if _has_any(lowered, _ON_WORDS):
            return Intent(
                "action",
                language,
                ActionRequest(f"{action_prefix}.set", {"enabled": True}),
                raw=lowered,
            )
        return Intent("action", language, ActionRequest(f"{action_prefix}.status"), raw=lowered)
    return None


# -------------------------------------------------------------------- devices
def _devices(lowered: str, language: str) -> Intent | None:
    for device, words in (
        ("camera", ("camera", "webcam", "دوربین")),
        ("microphone", ("microphone", "mic ", "میکروفون", "میکروفن")),
        ("location", ("location", "gps", "موقعیت مکانی", "لوکیشن", "مکان")),
    ):
        if not any(word in lowered for word in words):
            continue
        if not any(
            keyword in lowered
            for keyword in ("settings", "permission", "privacy", "turn", "disable", "enable",
                            "تنظیمات", "دسترسی", "حریم", "روشن", "خاموش")
        ):
            continue
        return Intent("action", language, ActionRequest("device.info", {"device": device}), raw=lowered)
    return None


# --------------------------------------------------------------- relative levels
_UP_WORDS = ("up", "louder", "increase", "raise", "higher", "زیاد", "بالا", "بلندتر", "بیشتر", "زیادتر")
_DOWN_WORDS = ("down", "quieter", "decrease", "lower", "reduce", "softer", "کم", "پایین", "آرام", "کمتر", "ملایم")
_SET_MARKERS = (" to ", "set ", "%", "percent", "درصد", "روی", "برسون", "بذار", "بزار", "تنظیم")


def _direction(lowered: str) -> int:
    """+1 for up/more, -1 for down/less, 0 when unclear."""
    up = _has_any(lowered, _UP_WORDS)
    down = _has_any(lowered, _DOWN_WORDS)
    if up and not down:
        return 1
    if down and not up:
        return -1
    if up and down:
        # "turn the volume up, not down": the first one mentioned wins.
        first_up = min((lowered.find(w) for w in _UP_WORDS if lowered.find(w) >= 0), default=10**6)
        first_down = min((lowered.find(w) for w in _DOWN_WORDS if lowered.find(w) >= 0), default=10**6)
        return 1 if first_up <= first_down else -1
    return 0


def _level_request(lowered: str, language: str, set_name: str, adjust_name: str, step: int) -> Intent | None:
    """Shared by volume and brightness: absolute value, relative step or relative amount."""
    number = _number(lowered)
    direction = _direction(lowered)
    explicit_set = any(marker in f" {lowered} " for marker in _SET_MARKERS)
    amount_phrase = bool(
        re.search(r"\bby\b", lowered)
        or "اندازه" in lowered
        or re.search(r"\d+\s*(?:درصد|percent|%)?\s*(?:تا\s*)?(?:زیاد|کم|بالا|پایین|بیشتر|کمتر)", lowered)
    )
    if number is not None:
        # "increase the volume by 20" / "volume up 20" are relative; "volume 40", "set
        # volume to 40" and "turn it up to 80" are absolute.
        if direction != 0 and (amount_phrase or not explicit_set) and not (
            explicit_set and not amount_phrase
        ):
            return Intent(
                "action", language, ActionRequest(adjust_name, {"delta": direction * max(1, number)}),
                raw=lowered,
            )
        return Intent("action", language, ActionRequest(set_name, {"percent": number}), raw=lowered)
    if direction != 0:
        return Intent("action", language, ActionRequest(adjust_name, {"delta": direction * step}), raw=lowered)
    return None


# --------------------------------------------------------------------- volume
def _volume(lowered: str, language: str) -> Intent | None:
    mentions_volume = bool(re.search(_VOLUME_WORDS, lowered)) or _has_any(
        lowered, ("mute", "unmute", "silence", "louder", "quieter")
    )
    explicit = _has_any(lowered, ("louder", "quieter")) or bool(
        re.match(r"^(?:turn|make) it (?:up|down|louder|quieter)\b", lowered)
    )
    if not mentions_volume and not explicit:
        return None
    wants_get = any(
        phrase in lowered
        for phrase in ("what's the volume", "what is the volume", "volume level", "current volume",
                       "how loud", "صدا چند", "صدا چقدر", "ولوم چند", "ولوم چقدر", "میزان صدا")
    )
    if wants_get:
        return Intent("action", language, ActionRequest("volume.get"), raw=lowered)

    unmute_phrases = ("unmute", "صدا را وصل", "صدا رو وصل", "صدا وصل", "صدا رو باز", "صدا را باز", "برگردون")
    if any(word in lowered for word in unmute_phrases):
        return Intent("action", language, ActionRequest("volume.mute", {"muted": False}), raw=lowered)
    mute_phrases = ("mute", "silence", "قطع کن", "قطع", "بی صدا", "بیصدا", "ساکت")
    if any(word in lowered for word in mute_phrases):
        return Intent("action", language, ActionRequest("volume.mute", {"muted": True}), raw=lowered)
    # "turn the sound off / on"
    if _has_any(lowered, ("off", "خاموش")) and not _number(lowered):
        return Intent("action", language, ActionRequest("volume.mute", {"muted": True}), raw=lowered)
    if _has_any(lowered, ("on", "روشن")) and not _number(lowered) and _direction(lowered) == 0:
        return Intent("action", language, ActionRequest("volume.mute", {"muted": False}), raw=lowered)

    return _level_request(lowered, language, "volume.set", "volume.adjust", VOLUME_STEP)


# ----------------------------------------------------------------- brightness
def _brightness(lowered: str, language: str) -> Intent | None:
    if not re.search(_BRIGHTNESS_WORDS, lowered) and not _has_any(
        lowered, ("brighter", "dimmer", "dim")
    ):
        return None
    if _has_any(lowered, ("brighter",)):
        lowered_dir = lowered + " up"
    elif _has_any(lowered, ("dimmer", "dim")):
        lowered_dir = lowered + " down"
    else:
        lowered_dir = lowered
    intent = _level_request(lowered_dir, language, "brightness.set", "brightness.adjust", BRIGHTNESS_STEP)
    if intent is not None:
        return Intent(intent.kind, language, intent.action, raw=lowered)
    return Intent("action", language, ActionRequest("brightness.get"), raw=lowered)


# ----------------------------------------------------------------- screenshot
def _screenshot(lowered: str, language: str) -> Intent | None:
    phrases = (
        "screenshot", "screen shot", "screengrab", "capture the screen", "capture screen",
        "take a picture of the screen", "اسکرین شات", "اسکرینشات", "عکس از صفحه",
        "عکس صفحه", "تصویر صفحه", "اسکرین", "از صفحه عکس", "از صفحه نمایش", "از صفحه تصویر",
        "از صفحه اسکرین", "عکس از میز کار", "عکس از دسکتاپ",
    )
    if any(phrase in lowered for phrase in phrases):
        return Intent("action", language, ActionRequest("screenshot.capture"), raw=lowered)
    return None


# --------------------------------------------------------------------- search
def _clean_query(value: str) -> str:
    """Queries keep their articles: "the weather in London" stays intact."""
    text = normalize(value)
    return text.strip(" .!?،,;:\"'")


_SEARCH_VERB_FA = r"(?:جستجو|جست\s*و\s*جو|سرچ|گوگل)"
_DO_FA = r"(?:کن(?:ید|ی)?|بکن(?:ید)?|بزن|انجام\s*بده)"


def _search(normalized: str, lowered: str, language: str) -> Intent | None:
    patterns = (
        r"^(?:google|search the web for|search google for|search the internet for|search for|search|look up|find out about|find)\s+(?P<q>.+)$",
        rf"^(?:در\s+گوگل\s+|توی\s+گوگل\s+)?{_SEARCH_VERB_FA}\s*{_DO_FA}?\s*(?:برای|درباره|در\s+مورد|درمورد)?\s*(?P<q>.+)$",
        rf"^(?:در\s+گوگل\s+|توی\s+گوگل\s+)?(?:برای|درباره|در\s+مورد|درمورد)\s+(?P<q>.+?)\s+(?:را\s+|رو\s+)?{_SEARCH_VERB_FA}\s*{_DO_FA}?$",
        rf"^(?:در\s+گوگل\s+|توی\s+گوگل\s+)?(?P<q>.+?)\s+(?:را\s+|رو\s+)?{_SEARCH_VERB_FA}\s*{_DO_FA}?$",
    )
    for pattern in patterns:
        match = re.match(pattern, normalized, flags=re.IGNORECASE)
        if not match:
            continue
        query = _clean_query(match.group("q"))
        query = re.sub(r"^(?:for|about)\s+", "", query, flags=re.IGNORECASE)
        query = re.sub(r"\s+(?:on|in|using)\s+google$", "", query, flags=re.IGNORECASE)
        query = re.sub(r"\s+را$", "", query)
        query = re.sub(r"\s+رو$", "", query)
        if not query:
            continue
        return Intent("action", language, ActionRequest("web.search", {"query": query[:200]}), raw=lowered)
    return None


# -------------------------------------------------------------------- reports
_BATTERY_TOKENS = ("battery", "charge level", "charging", "شارژ", "باتری")
_SYSTEM_TOKENS = (
    "system status", "system report", "system info", "cpu", "ram", "memory usage", "gpu",
    "how's the system", "how is the system", "وضعیت سیستم", "پردازنده", "رم", "حافظه", "گرافیک",
    "سی پی یو", "جی پی یو", "مصرف رم", "مصرف پردازنده",
)


def _reports(lowered: str, language: str) -> Intent | None:
    # Whole-word matching: "ram" must not fire inside "Telegram" or "program".
    if _has_token(lowered, _BATTERY_TOKENS):
        return Intent("action", language, ActionRequest("battery.report"), raw=lowered)
    if _has_token(lowered, _SYSTEM_TOKENS):
        return Intent("action", language, ActionRequest("system.report"), raw=lowered)
    return None


# ---------------------------------------------------------------- application
_APP_STATUS_FA_TAIL = r"(?:باز\s*(?:است|هست|ه)|در\s+حال\s+اجرا(?:ست|\s+است|\s+هست)?|اجرا\s*(?:است|هست|ه)|روشن\s*(?:است|هست|ه))"


def _app_status(lowered: str, language: str) -> Intent | None:
    patterns = (
        r"^(?:is|check if|see if|whether|check whether)\s+(?:the\s+)?(?P<app>.+?)(?:\s+(?:is|are))?\s+(?:running|open|opened|up)$",
        r"^(?:is)\s+(?P<app>.+?)\s+(?:running|open)$",
        r"^(?P<app>.+?)\s+(?:is|are)\s+(?:running|open|opened)$",
        rf"^آیا\s+(?P<app>.+?)\s*{_APP_STATUS_FA_TAIL}$",
        rf"^(?P<app>.+?)\s+{_APP_STATUS_FA_TAIL}$",
        r"^آیا\s+(?P<app>.+?)\s+(?:باز|اجرا)$",
    )
    for pattern in patterns:
        match = re.match(pattern, lowered)
        if match:
            app = _clean_name(match.group("app"))
            if app:
                return Intent("action", language, ActionRequest("app.status", {"app": app}), raw=lowered)
    return None


_OPEN_FA = r"(?:باز|اجرا|استارت|راه\s*اندازی|بالا\s*بیار)\s*(?:کن(?:ید|ی)?|بکن(?:ید)?|کردن|بزن|کنین)?"
_OPEN_FA_VERB_FIRST = r"(?:باز|اجرا|استارت)\s*(?:کن(?:ید|ی)?|بکن(?:ید)?|کنین)?"
_CLOSE_FA = r"(?:ببند(?:ش|یش|ید|ین)?|بسته\s*کن(?:ید|ین)?|ببندش|ببندید|ببند|خارج\s*شو|کلوز\s*کن|بکش\s*بیرون)"


def _open_close(lowered: str, language: str) -> Intent | None:
    open_patterns = (
        r"^(?:could you\s+|can you\s+|would you\s+)?(?:open up|open|launch|start up|start|run|fire up|bring up)\s+(?P<app>.+)$",
        rf"^(?P<app>.+?)\s+(?:را|رو)\s+{_OPEN_FA}$",
        rf"^{_OPEN_FA_VERB_FIRST}\s+(?P<app>.+)$",
        rf"^(?P<app>.+?)\s+{_OPEN_FA}$",
        r"^(?:برو|برویم|بریم)\s+(?:به|توی|تو)\s+(?P<app>.+)$",
    )
    close_patterns = (
        r"^(?:could you\s+|can you\s+|would you\s+)?(?:close|quit|exit|shut down|shut|kill|end)\s+(?P<app>.+)$",
        rf"^(?P<app>.+?)\s+(?:را|رو)\s+{_CLOSE_FA}$",
        rf"^{_CLOSE_FA}\s+(?P<app>.+)$",
        rf"^(?P<app>.+?)\s+{_CLOSE_FA}$",
    )
    for pattern in close_patterns:
        match = re.match(pattern, lowered)
        if match:
            app = _clean_name(match.group("app"))
            if app:
                return Intent(
                    "action", language, ActionRequest("app.close", {"app": app, "force": False}), raw=lowered
                )
    for pattern in open_patterns:
        match = re.match(pattern, lowered)
        if match:
            app = _clean_name(match.group("app"))
            if app and not _is_stop_word(app):
                return Intent("action", language, ActionRequest("app.launch", {"app": app}), raw=lowered)
    return None


_STOP_NAMES = frozenset({"it", "that", "this", "up", "آن", "این", "اون", "اینو", "اونو"})


def _is_stop_word(name: str) -> bool:
    return name.strip().lower() in _STOP_NAMES


# ------------------------------------------------------------------ smalltalk
_SMALLTALK: tuple[tuple[tuple[str, ...], str, int], ...] = (
    # (phrases, key, maximum words in the whole utterance)
    (("joke", "make me laugh", "funny", "لطیفه", "جوک", "بامزه"), "joke", 8),
    (("who are you", "your name", "what are you", "تو کی هستی", "کی هستی", "تو کی", "اسمت", "اسم تو"), "who_are_you", 7),
    (("how are you", "how's it going", "how are things", "چطوری", "حالت چطوره", "حالت چطور", "خوبی"), "how_are_you", 6),
    (("what can you do", "help", "capabilities", "commands", "چه کار", "چه کاری", "کمک", "دستورات", "راهنما"), "capabilities", 5),
    (("thank", "thanks", "thank you", "ممنون", "مرسی", "سپاس", "دستت درد نکنه"), "thanks", 5),
    (("goodbye", "bye", "see you", "خداحافظ", "بای", "فعلا"), "farewell", 5),
    (("good morning", "صبح بخیر"), "wake_morning", 4),
    (("good evening", "عصر بخیر", "شب بخیر"), "wake_evening", 4),
)


def _smalltalk(lowered: str, language: str) -> Intent | None:
    text = lowered.strip(" .!?،؟")
    word_count = len(text.split())
    # Smalltalk only for short utterances. A long question that merely contains "help"
    # ("can you help me write an email about...") belongs to the language model.
    for phrases, key, limit in _SMALLTALK:
        if word_count <= limit and _has_token(text, phrases):
            return Intent("smalltalk", language, key=key, raw=lowered)
    greetings = {"hi", "hello", "hey", "yo", "hiya", "سلام", "درود", "سلام علیکم", "های", "هلو"}
    if word_count <= 4 and (
        text in greetings or any(text.startswith(greeting + " ") for greeting in greetings)
    ):
        return Intent("smalltalk", language, key="greeting", raw=lowered)
    return None


def describe(intent: Intent) -> str:  # pragma: no cover - debugging aid
    if intent.is_action and intent.action is not None:
        return f"{intent.kind}:{intent.action.name}({dict(intent.action.params)})"
    return f"{intent.kind}:{intent.key or intent.text}"


def action_catalog() -> dict[str, Any]:  # pragma: no cover - documentation helper
    return dict(ACTIONS)
