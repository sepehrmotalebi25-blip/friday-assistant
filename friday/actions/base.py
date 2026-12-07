"""Structured action requests and the explicit allowlist.

Nothing in Friday ever builds a shell command from user or model text. The
intent parser produces an :class:`ActionRequest` naming one entry in the
allowlist, every parameter is validated against a declared type and range, and
only then is the matching handler called.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

MAX_TEXT = 400


class ActionRejected(Exception):
    """The request is not allowed or its parameters are invalid."""


@dataclass(frozen=True)
class ActionRequest:
    name: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:  # pragma: no cover - debugging aid
        return f"{self.name}({dict(self.params)})"


@dataclass
class ActionResult:
    """Outcome of one action.

    ``speech_key`` is looked up in the personality profile so the reply is
    spoken in the user's language; ``detail`` is the technical line added to
    the chat transcript.
    """

    ok: bool
    speech_key: str = ""
    speech_fields: dict[str, Any] = field(default_factory=dict)
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    needs_admin: bool = False
    needs_confirmation: bool = False

    @classmethod
    def success(cls, speech_key: str = "", detail: str = "", **fields: Any) -> "ActionResult":
        return cls(ok=True, speech_key=speech_key, detail=detail, speech_fields=dict(fields))

    @classmethod
    def failure(
        cls, speech_key: str = "", detail: str = "", **fields: Any
    ) -> "ActionResult":
        return cls(ok=False, speech_key=speech_key, detail=detail, speech_fields=dict(fields))


@dataclass(frozen=True)
class Param:
    """One declared, validated parameter."""

    kind: str = "text"  # text | path | int | bool | choice
    required: bool = True
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple[str, ...] = ()
    max_length: int = MAX_TEXT
    default: Any = None

    def clean(self, name: str, value: Any) -> Any:
        if value is None:
            if self.default is not None:
                return self.default
            if self.required:
                raise ActionRejected(f"Missing parameter '{name}'.")
            return None

        if self.kind == "int":
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise ActionRejected(f"Parameter '{name}' must be a number.")
            try:
                number = int(float(value))
            except (TypeError, ValueError):
                raise ActionRejected(f"Parameter '{name}' must be a number.") from None
            if self.minimum is not None and number < self.minimum:
                raise ActionRejected(
                    f"Parameter '{name}' must be at least {self.minimum}."
                )
            if self.maximum is not None and number > self.maximum:
                raise ActionRejected(
                    f"Parameter '{name}' must be at most {self.maximum}."
                )
            return number

        if self.kind == "bool":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().lower() in {"1", "true", "yes", "on"}:
                return True
            if isinstance(value, str) and value.strip().lower() in {"0", "false", "no", "off"}:
                return False
            if isinstance(value, (int, float)):
                return bool(value)
            raise ActionRejected(f"Parameter '{name}' must be true or false.")

        if self.kind == "choice":
            text = str(value).strip()
            if text not in self.choices:
                raise ActionRejected(
                    f"Parameter '{name}' must be one of: {', '.join(self.choices)}."
                )
            return text

        if self.kind == "path":
            text = str(value).strip()
            if not text:
                raise ActionRejected(f"Parameter '{name}' must not be empty.")
            if len(text) > 1024:
                raise ActionRejected(f"Parameter '{name}' is too long.")
            return Path(text)

        text = str(value).strip()
        if not text and self.required:
            raise ActionRejected(f"Parameter '{name}' must not be empty.")
        if len(text) > self.max_length:
            raise ActionRejected(f"Parameter '{name}' is too long.")
        if "\x00" in text:
            raise ActionRejected(f"Parameter '{name}' contains invalid characters.")
        return text


Handler = Callable[[dict[str, Any]], ActionResult]


@dataclass(frozen=True)
class ActionSpec:
    name: str
    summary: str
    handler: Handler
    params: Mapping[str, Param] = field(default_factory=dict)
    category: str = "system"
    sensitive: bool = False

    def clean_params(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        allowed = set(self.params)
        extra = set(raw) - allowed
        if extra:
            raise ActionRejected(
                f"Unexpected parameter(s) for '{self.name}': {', '.join(sorted(extra))}."
            )
        cleaned: dict[str, Any] = {}
        for key, spec in self.params.items():
            cleaned[key] = spec.clean(key, raw.get(key))
        return cleaned


class ActionRegistry:
    """The complete set of things Friday is permitted to do."""

    def __init__(self) -> None:
        self._specs: dict[str, ActionSpec] = {}

    def register(self, spec: ActionSpec) -> None:
        if not spec.name or spec.name != spec.name.lower():
            raise ValueError(f"Invalid action name: {spec.name!r}")
        if spec.name in self._specs:
            raise ValueError(f"Duplicate action: {spec.name}")
        self._specs[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._specs)

    def get(self, name: str) -> ActionSpec | None:
        return self._specs.get(name)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "summary": spec.summary,
                "category": spec.category,
                "sensitive": spec.sensitive,
                "params": {
                    key: {"kind": param.kind, "required": param.required}
                    for key, param in spec.params.items()
                },
            }
            for spec in sorted(self._specs.values(), key=lambda s: (s.category, s.name))
        ]

    def dispatch(self, request: ActionRequest) -> ActionResult:
        spec = self._specs.get(request.name)
        if spec is None:
            return ActionResult.failure(
                "unsupported", detail=f"Blocked unknown action: {request.name!r}"
            )
        try:
            cleaned = spec.clean_params(request.params or {})
        except ActionRejected as exc:
            return ActionResult.failure("unsupported", detail=str(exc))
        try:
            result = spec.handler(cleaned)
        except ActionRejected as exc:
            return ActionResult.failure("unsupported", detail=str(exc))
        except Exception as exc:  # noqa: BLE001 - never let a bad action crash the app
            return ActionResult.failure(
                "unsupported", detail=f"{request.name} failed: {exc}"
            )
        if not isinstance(result, ActionResult):
            return ActionResult.failure(
                "unsupported", detail=f"{request.name} returned an invalid result."
            )
        return result
