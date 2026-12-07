# Third-party notices

F.R.I.D.A.Y. itself is provided as source for your own use. The application
depends on the following third-party components. Their licences apply to those
components; nothing here relicenses them.

## Runtime libraries

| Component | Version | Licence | Used for |
| --- | --- | --- | --- |
| PySide6 (Qt for Python) | 6.7+ | LGPL-3.0 (Qt) / LGPL-3.0 (PySide6) | Window, tray, settings, painting |
| faster-whisper | 1.0+ | MIT | Speech recognition |
| CTranslate2 | 4.x | MIT | Inference backend for Whisper |
| onnxruntime | 1.x | MIT | ONNX inference (wake word, optional) |
| sounddevice | 0.4.6+ | MIT | Microphone capture (via PortAudio) |
| PortAudio | bundled with sounddevice | MIT-like | Audio I/O |
| numpy | 1.26+ | BSD-3-Clause | Audio buffers |
| psutil | 5.9+ | BSD-3-Clause | CPU/RAM/battery metrics (optional) |
| pywin32 | 306+ | PSF-2.0 | Windows COM helpers (optional) |
| openWakeWord | 0.4+ | Apache-2.0 | Local wake-word engine (optional) |
| Piper (`piper-tts`) | 1.9.0 | GPL-3.0-or-later | Python TTS engine bundled with Friday; each downloaded voice has separate terms in its `MODEL_CARD` |

PySide6 is used under the LGPL: it is loaded as an unmodified shared library.
If you redistribute a frozen build, keep the Qt licence files shipped by
PyInstaller with it and make the corresponding source available as the LGPL
requires.

## Optional models and voices (downloaded, never bundled)

| Resource | Source | Licence |
| --- | --- | --- |
| Whisper models (Systran/faster-whisper-*) | huggingface.co/Systran | MIT (conversion of OpenAI Whisper, MIT) |
| Piper voices (rhasspy/piper-voices) | huggingface.co/rhasspy/piper-voices | Per voice; see each `MODEL_CARD` |
| Ollama models (llama3.2, qwen2.5) | ollama.com/library | Per model (Llama 3.2 Community Licence, Apache-2.0) |
| Ollama runtime | ollama.com | MIT |

## Windows components used through documented APIs

* System.Speech (SAPI) through PowerShell - built into Windows.
* Core Audio (`IAudioEndpointVolume`) - documented COM API.
* WMI (`WmiMonitorBrightnessMethods`, GPU performance counters) - documented.
* PDH performance counters - documented.
* GDI screen capture - documented.
* `ms-settings:` URIs - documented Windows settings launchers.

No third-party code was copied into this project from the previous Friday
prototype; the SAPI worker protocol was re-implemented for this application.
