# Troubleshooting

Logs: `%LOCALAPPDATA%\Friday\Logs\friday.log`
Settings: `%APPDATA%\Friday\settings.json`
Personality: `%APPDATA%\Friday\personality.json`
Downloads: `%LOCALAPPDATA%\Friday\Assets` (or the folder chosen in Settings)

Run `start_friday_console.bat` to see messages in a console window.

## "PySide6 is required to run Friday's interface"

The environment is missing the GUI toolkit. Install it in the interpreter you
run Friday with:

```
python -m pip install "PySide6>=6.7,<7"
```

Friday prints this message instead of crashing, so nothing else is broken.

## No microphone / "Could not open the microphone"

1. Windows Settings → Privacy → Microphone: allow desktop apps.
2. Settings → Voice and Speech: pick the right input device.
3. Close other programs that hold the device exclusively (some conferencing apps do).
4. Check `python -m sounddevice` lists an input device.

## Voice input does nothing / cuts off

* Ctrl+Alt+Space toggles listening; the on-screen button is hold-to-talk.
* Settings → INSTALL NEEDED → "Install recommended" installs sounddevice, faster-whisper and the light English Tiny model.
* Friday processes microphone input as English commands. Multilingual Whisper models can auto-detect other languages, but Persian transcripts are rejected; Persian remains available in typed chat and spoken replies.
* See `%LOCALAPPDATA%\\Friday\\Logs\\friday.log` for lines starting with `heard (` to see what was recognised.

## "No speech recognition model is installed"

Open Settings → Downloads and Components and install one (for example
*Whisper Small (English)*), or point Settings → Voice and Speech → Model folder
at an existing faster-whisper folder that contains `model.bin` and `config.json`.

Friday processes microphone input as English commands. `.en` models are forced
to English; multilingual models use automatic language detection, but Persian
transcripts are rejected by the assistant. On older CPUs, start with a smaller model.

## Wake word says feature files are missing

An ONNX wake-word classifier needs both `melspectrogram.onnx` and
`embedding_model.onnx` in addition to the `openwakeword` Python package and the
classifier model you imported. Friday first checks its own asset folder and then
the active openWakeWord package resources. If neither contains both feature files,
open Settings → Downloads and install **OpenWakeWord ONNX feature models**.

Then open Settings → Wake Word, press Refresh, select your imported classifier,
and enable listening. If the feature files already exist in your Python
environment but Friday still reports them missing, make sure you launch Friday
with that same Python environment or update to a build that includes package
resource discovery.

## Voice does not play

* Windows SAPI: check that at least one voice exists (Settings → Voice and
  Speech lists them) and that the output device is not muted.
* Piper: the selected engine must be available and the selected voice must have
  both `name.onnx` and `name.onnx.json` in `%LOCALAPPDATA%\Friday\Assets\tts`.
  Friday first checks the active Python environment for `piper.exe` (useful when
  `piper-tts` was installed in the same virtual environment), then its downloaded
  engine folder.
* When Piper is selected, Friday no longer silently switches to the Windows voice.
  The Test voice action reports the actual Piper error so a missing executable,
  model/config file, espeak data folder, failed synthesis, or WAV playback issue
  can be diagnosed instead of being mistaken for a successful test.
* Check `%LOCALAPPDATA%\Friday\Logs\friday.log` for details. Use
  `start_friday_console.bat` to keep runtime messages visible.

## "Windows wants an administrator" for Wi-Fi or Bluetooth

Enabling/disabling a radio changes a system device, which Windows restricts.
Approve the elevation prompt when asked, or change it manually in Windows
Settings. Friday verifies the state afterwards and says so if it did not change.

## Brightness says unsupported

Windows only exposes brightness control for internal laptop panels. External
monitors usually have no software brightness control; use the monitor's own
buttons or Windows Settings → Display.

## GPU shows "Unavailable"

GPU utilisation comes from the Windows performance counters
(`GPU Engine`, `GPU Adapter Memory`), which need Windows 10 1709 or newer and a
WDDM 2.0 driver. Remote sessions and some virtual machines do not expose them.
Friday shows "Unavailable" rather than a made-up number.

## Ollama not detected

* Install Ollama and start it once; it listens on `http://127.0.0.1:11434`.
* Check the address in Settings → AI Provider and press "Check now".
* `ollama list` in a terminal should show at least one model. System controls
  and speech keep working with no model installed.

## Downloads fail or stall

* A cancelled transfer keeps its `.part` file; press Retry to resume.
* File downloads try the official source first, then configured mirrors. Whisper
  downloads can fall back to `hf-mirror.com`, ModelScope (Tiny English), and a
  compatible public mirror. The status line shows which source is being tried.
* If every source fails, press Retry later; partial data is kept when possible.
* Corporate proxies and TLS-inspecting firewalls can break Hugging Face, mirror,
  ModelScope, or GitHub connections. A mirror is a fallback, not a guarantee.
* Check free space in the asset folder. `Whisper Medium` is about 1.5 GB.

## "Friday is already running"

Only one instance is allowed. Use the tray icon to bring the window back. If
the window is truly gone, end `Friday.exe` (or `python.exe` when running from
source) in Task Manager and start again.

## Reset everything

Close Friday, then delete:

```
%APPDATA%\Friday
%LOCALAPPDATA%\Friday
```

That removes settings, stored API keys, logs and downloaded models.

## This machine is older than the supported target

The project targets Windows 11 x64 and Windows 10 22H2 (build 19045). The
development machine reports build 18362 (1903), which is older: some GPU
counters and newer `ms-settings:` pages may behave differently there. Nothing
older than Windows 10 1809 is claimed to work.


The standard and console launchers prefer the project's own `.venv`. For the
`C:\friday\FRIDAY-New` development checkout, they also reuse the adjacent
`C:\friday\friday\.venv` environment before falling back to Python on `PATH`.
This keeps the launcher on the same Python environment that contains Piper.
