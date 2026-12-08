"""The component catalogue.

Each component has an official source and, where configured, alternate mirror
URLs. Sizes are approximate and shown as such; exact transfer lengths are read
from server headers, and catalog SHA-256 values are checked when available. No wake-word model is listed because there is no verified, freely
licensed "Friday" model - the settings dialog lets you import a compatible one
instead of pretending one exists.
"""
from __future__ import annotations

from dataclasses import dataclass, field

HF = "https://huggingface.co"
HF_MIRROR = "https://hf-mirror.com"
HF_COMPAT_MIRROR = "https://huffingface.co"
HF_VOICES = f"{HF}/rhasspy/piper-voices/resolve/main"


@dataclass(frozen=True)
class DownloadFile:
    url: str
    filename: str
    size: int | None = None
    sha256: str = ""
    optional: bool = False
    mirrors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    description: str
    category: str
    language: str = "English"
    files: tuple[DownloadFile, ...] = ()
    install_subdir: str = ""
    kind: str = "files"  # files | zip | installer | ollama_model | instructions | link
    approx_size_mb: float | None = None
    license_note: str = ""
    homepage: str = ""
    instructions: str = ""
    marker: str = ""
    model_id: str = ""
    ollama_name: str = ""
    extra: dict = field(default_factory=dict)


def _hf_files(
    repo: str,
    names: tuple[tuple[str, bool], ...],
    *,
    modelscope_repo: str = "",
    sha256_by_name: dict[str, str] | None = None,
) -> tuple[DownloadFile, ...]:
    """Build official and fallback URLs for a Hugging Face repository."""
    from urllib.parse import quote_plus

    sha256_by_name = sha256_by_name or {}
    result: list[DownloadFile] = []
    for name, optional in names:
        mirrors = [f"{HF_MIRROR}/{repo}/resolve/main/{name}"]
        if modelscope_repo:
            # This is the documented raw-file endpoint used by the ModelScope SDK.
            mirrors.append(
                f"https://modelscope.cn/api/v1/models/{modelscope_repo}/repo"
                f"?Revision=master&FilePath={quote_plus(name)}"
            )
        mirrors.append(f"{HF_COMPAT_MIRROR}/{repo}/resolve/main/{name}")
        result.append(
            DownloadFile(
                url=f"{HF}/{repo}/resolve/main/{name}",
                filename=name,
                sha256=sha256_by_name.get(name, ""),
                optional=optional,
                mirrors=tuple(mirrors),
            )
        )
    return tuple(result)


_WHISPER_FILES = (
    ("model.bin", False),
    ("config.json", False),
    ("tokenizer.json", True),
    ("vocabulary.txt", True),
    ("vocabulary.json", True),
    # large-v3 uses 128 mel bins; without this file it is decoded with 80 and returns garbage.
    ("preprocessor_config.json", True),
)


def _whisper(
    model_id: str,
    name: str,
    description: str,
    language: str,
    size_mb: float,
) -> Component:
    repo = f"Systran/faster-whisper-{model_id}"
    # ModelScope has a public CTranslate2 Tiny English copy. Its weights are
    # SHA-256 checked against the upstream Systran model before being accepted.
    modelscope_repo = "gpustack/faster-whisper-tiny.en" if model_id == "tiny.en" else ""
    sha256_by_name = (
        {"model.bin": "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a"}
        if model_id == "tiny.en" else {}
    )
    return Component(
        id=f"stt.{model_id}",
        name=name,
        description=description,
        category="stt",
        language=language,
        files=_hf_files(
            repo, _WHISPER_FILES,
            modelscope_repo=modelscope_repo,
            sha256_by_name=sha256_by_name,
        ),
        install_subdir=f"stt/faster-whisper-{model_id}",
        approx_size_mb=size_mb,
        license_note="MIT (Systran faster-whisper conversion of OpenAI Whisper)",
        homepage=f"{HF}/{repo}",
        marker="model.bin",
        model_id=model_id,
    )


def _voice(voice_id: str, name: str, language: str, description: str, size_mb: float | None) -> Component:
    """One Piper voice: the .onnx model plus its .onnx.json config."""
    parts = _voice_path(voice_id)
    onnx = f"{voice_id}.onnx"
    official_model = f"{HF_VOICES}/{parts}/{onnx}"
    official_config = f"{HF_VOICES}/{parts}/{onnx}.json"
    huff_model = f"{HF_COMPAT_MIRROR}/rhasspy/piper-voices/resolve/main/{parts}/{onnx}"
    huff_config = f"{HF_COMPAT_MIRROR}/rhasspy/piper-voices/resolve/main/{parts}/{onnx}.json"
    hf_mirror_model = f"{HF_MIRROR}/rhasspy/piper-voices/resolve/main/{parts}/{onnx}"
    hf_mirror_config = f"{HF_MIRROR}/rhasspy/piper-voices/resolve/main/{parts}/{onnx}.json"

    if voice_id == "fa_IR-amir-medium":
        # Upstream voices.json: 63,221,984 bytes. The HF file page publishes
        # this SHA-256; the mirror claims byte-identical upstream checksums.
        model_file = DownloadFile(
            url=huff_model,
            filename=onnx,
            size=63_221_984,
            sha256="fb815380d969ea372b0b21b0de14421f58fe481047e153e69685d079b6e1a9d1",
            mirrors=(hf_mirror_model, official_model),
        )
        config_file = DownloadFile(
            url=huff_config,
            filename=f"{onnx}.json",
            size=6_067,
            mirrors=(hf_mirror_config, official_config),
        )
    else:
        model_file = DownloadFile(
            url=official_model,
            filename=onnx,
            mirrors=(hf_mirror_model, huff_model),
        )
        config_file = DownloadFile(
            url=official_config,
            filename=f"{onnx}.json",
            mirrors=(hf_mirror_config, huff_config),
        )

    return Component(
        id=f"tts.voice.{voice_id}",
        name=name,
        description=description,
        category="tts_voice",
        language=language,
        files=(model_file, config_file),
        install_subdir="tts",
        kind="files",
        approx_size_mb=size_mb,
        license_note=(
            "Piper voice models: see MODEL_CARD in the same folder on Hugging Face "
            "for the voice's own licence."
        ),
        homepage=f"{HF}/rhasspy/piper-voices/tree/main/{parts}",
        marker=onnx,
    )


def _voice_path(voice_id: str) -> str:
    """'en_US-lessac-medium' -> 'en/en_US/lessac/medium'."""
    locale, speaker, quality = voice_id.split("-")
    family = locale.split("_")[0]
    return f"{family}/{locale}/{speaker}/{quality}"


def _pip(package: str, module: str, name: str, description: str, size_mb: float, spec: str = "") -> Component:
    """A Python package installed with ``python -m pip install`` into Friday's own environment."""
    return Component(
        id=f"py.{package}",
        name=name,
        description=description,
        category="python",
        language="Python package",
        kind="pip",
        approx_size_mb=size_mb,
        license_note="Installed from PyPI (pypi.org); see the package's own licence.",
        homepage=f"https://pypi.org/project/{package}/",
        extra={"requirement": spec or package, "module": module},
    )


COMPONENTS: tuple[Component, ...] = (
    # --------------------------------------------------------- python packages
    _pip("numpy", "numpy", "numpy", "Audio buffers for the microphone and speech recognition.", 15, "numpy>=1.26"),
    _pip("sounddevice", "sounddevice", "sounddevice", "Microphone capture. Required for voice input.", 1, "sounddevice>=0.4.6"),
    _pip("faster-whisper", "faster_whisper", "faster-whisper", "Offline speech recognition engine (also installs onnxruntime).", 60, "faster-whisper>=1.0"),
    _pip("psutil", "psutil", "psutil", "CPU, RAM and battery readings for the system panel.", 1, "psutil>=5.9"),
    _pip("openwakeword", "openwakeword", "openWakeWord (optional)", "Wake-word engine. Optional; it also needs a model file.", 40),
    # ---------------------------------------------------------- recognition
    # English-only and multilingual checkpoints are both offered. Multilingual
    # models use automatic language detection for microphone input.
    _whisper(
        "tiny.en",
        "Whisper Tiny (English)",
        "Fastest English recogniser. Recommended for older or lower-power CPUs.",
        "English only",
        76,
    ),
    _whisper(
        "base.en",
        "Whisper Base (English)",
        "Balanced English recogniser. More accurate than Tiny, still suitable for older CPUs.",
        "English only",
        148,
    ),
    _whisper(
        "small.en",
        "Whisper Small (English)",
        "Higher-accuracy English recogniser. Slower on older CPUs.",
        "English only",
        484,
    ),
    _whisper(
        "tiny",
        "Whisper Tiny (Multilingual)",
        "Smallest multilingual recogniser. Can detect Persian and English; lowest accuracy of these options.",
        "Multilingual",
        75,
    ),
    _whisper(
        "base",
        "Whisper Base (Multilingual)",
        "Recommended starting point for automatic Persian and English speech recognition.",
        "Multilingual",
        145,
    ),
    _whisper(
        "small",
        "Whisper Small (Multilingual)",
        "More accurate multilingual speech recognition, but slower and more memory-intensive.",
        "Multilingual",
        484,
    ),
    # ---------------------------------------------------------- wake features
    # openWakeWord 0.6+ no longer bundles model files in its PyPI package.
    # Friday's custom .onnx wake-word classifier needs these two ONNX feature
    # extractors to turn microphone audio into the classifier's 1x16x96 input.
    Component(
        id="wake.features",
        name="OpenWakeWord ONNX feature models",
        description=(
            "Required audio feature models for imported custom ONNX wake-word "
            "models such as Friday.onnx. Download once; about 2.4 MB total."
        ),
        category="wake",
        language="Engine",
        files=(
            DownloadFile(
                url="https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx",
                filename="melspectrogram.onnx",
                size=1_087_958,
            ),
            DownloadFile(
                url="https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx",
                filename="embedding_model.onnx",
                size=1_326_578,
            ),
        ),
        install_subdir="wakeword/features",
        kind="files",
        approx_size_mb=2.4,
        license_note=(
            "The upstream license for the shared openWakeWord feature ONNX files is not "
            "explicitly clarified. Check the upstream license and issue tracker before "
            "redistribution or commercial use."
        ),
        homepage="https://github.com/dscripka/openWakeWord/releases/tag/v0.5.1",
        marker="embedding_model.onnx",
    ),
    # ------------------------------------------------------------------ TTS
    Component(
        id="tts.engine.piper",
        name="Piper speech engine (Windows)",
        description=(
            "Offline neural text-to-speech engine. Required before any downloadable "
            "voice can be used. Windows SAPI voices keep working without it."
        ),
        category="tts_engine",
        language="Engine",
        files=(
            DownloadFile(
                url=(
                    "https://github.com/rhasspy/piper/releases/download/"
                    "2023.11.14-2/piper_windows_amd64.zip"
                ),
                filename="piper_windows_amd64.zip",
            ),
        ),
        install_subdir="engines/piper",
        kind="zip",
        approx_size_mb=22,
        license_note="piper-tts 1.9.0 is GPL-3.0-or-later; see THIRD-PARTY-LICENSES.md.",
        homepage="https://github.com/rhasspy/piper/releases/tag/2023.11.14-2",
        # The release zip contains a top-level "piper" folder.
        marker="piper/piper.exe",
    ),
    _voice(
        "en_US-lessac-medium",
        "Lessac (English, medium)",
        "English",
        "Warm American English voice, medium quality. 22 kHz output.",
        63,
    ),
    _voice(
        "en_US-amy-low",
        "Amy (English, low)",
        "English",
        "Light and quick English voice; the smallest useful download.",
        None,
    ),
    _voice(
        "fa_IR-amir-medium",
        "امیر (Persian, medium)",
        "Persian",
        "Persian (fa_IR) neural voice for spoken replies to typed Persian chat. Independent of Whisper.",
        None,
    ),
    # -------------------------------------------------------------- wake word
    # -------------------------------------------------------------- local AI
    Component(
        id="ai.ollama",
        name="Ollama (local AI runtime)",
        description=(
            "Runs local language models. Download the official installer from "
            "ollama.com, run it, then pick a model below."
        ),
        category="ai",
        language="Engine",
        kind="link",
        license_note="Ollama is MIT licensed; individual models carry their own licences.",
        homepage="https://ollama.com/download/windows",
        instructions=(
            "Install Ollama from the official page, then start it once so the "
            "service is running. Friday detects it automatically at "
            "http://127.0.0.1:11434."
        ),
    ),
    Component(
        id="ai.model.llama3.2-3b",
        name="llama3.2:3b",
        description="Small, fast general-purpose local model. Fits an 8 GB machine.",
        category="ai",
        language="Multilingual",
        kind="ollama_model",
        approx_size_mb=2000,
        license_note="Llama 3.2 Community Licence (Meta).",
        homepage="https://ollama.com/library/llama3.2",
        ollama_name="llama3.2:3b",
    ),
    Component(
        id="ai.model.qwen2.5-3b",
        name="qwen2.5:3b",
        description="Compact model with strong Persian support.",
        category="ai",
        language="Multilingual (Persian included)",
        kind="ollama_model",
        approx_size_mb=1900,
        license_note="Apache-2.0 (Qwen2.5).",
        homepage="https://ollama.com/library/qwen2.5",
        ollama_name="qwen2.5:3b",
    ),
)

CATEGORY_LABELS = {
    "python": "Python packages",
    "stt": "Speech recognition",
    "tts_engine": "Text-to-speech engine",
    "tts_voice": "Downloadable voices",
    "wake": "Wake word",
    "ai": "Local AI",
}


def by_id(component_id: str) -> Component | None:
    for component in COMPONENTS:
        if component.id == component_id:
            return component
    return None
