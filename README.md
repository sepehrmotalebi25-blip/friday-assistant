# F.R.I.D.A.Y.

A local-first voice assistant for Windows: a dark HUD with an animated orb,
push-to-talk, real system controls, live CPU/RAM/GPU/battery monitoring, optional
local or cloud AI, and an built-in download manager for the models and voices
you choose.

Everything that can run on your machine does. Nothing is sent anywhere unless
you explicitly switch on cloud answers, and no language model can execute
anything: every capability is one of 17 allowlisted actions with validated
parameters.

---

## 1. What is in this folder

```
FRIDAY-New/
├─ main.py                  entry point (python main.py)
├─ start_friday.bat         launcher that finds a usable Python
├─ start_friday_console.bat launcher with a console, for troubleshooting
├─ run_tests.bat            run the regression suite in the detected Python
├─ requirements.txt         runtime dependencies
├─ README.md                this file
├─ TROUBLESHOOTING.md       problems and fixes
├─ THIRD-PARTY-LICENSES.md  licences of everything used
├─ friday/                  the application (v1.0.4 Linux-inspired HUD refresh)
│  ├─ app.py                bootstrap: single instance, DPI, services, event loop
│  ├─ assistant.py          hearing → thinking → acting → speaking
│  ├─ intents.py            English/Persian command parser
│  ├─ personality.py        varied, non-repeating spoken lines
│  ├─ personality.json      the one editable personality file
│  ├─ config.py             settings (%APPDATA%\Friday\settings.json)
│  ├─ credentials.py        API keys, encrypted with Windows DPAPI
│  ├─ discovery.py          finds models already on the PC
│  ├─ autostart.py          per-user Windows startup entry
│  ├─ actions/              the allowlist and every system control
│  ├─ monitoring/           CPU/RAM/battery/disk, GPU counters, alerts
│  ├─ speech/               Whisper, SAPI worker, Piper, wake word
│  ├─ ai/                   Ollama and OpenAI-compatible clients
│  ├─ downloads/            component catalogue + resumable download manager
│  └─ ui/                   window, orb, HUD, chat, settings, downloads page
├─ tests/                   107 headless unit tests
├─ build/                   PyInstaller spec + build script
└─ installer/               Inno Setup script
```

---

## 2. Requirements

| Item | Requirement |
| --- | --- |
| Windows | **Windows 11 x64** or **Windows 10 22H2 (build 19045)** |
| Python | 3.11 – 3.13 (developed and tested against 3.13.2) |
| Disk | ~150 MB for the app and dependencies; models are extra |
| Audio | Any Windows input device for speech; speakers for her voice |
| GPU | **Not required.** Basic operation is CPU-only |

> The machine this was built for reports Windows build **18362 (version 1903)**,
> which is *older* than the supported target. It is treated as a development
> test environment only; see section 11.

---

## 3. Install

### 3a. Reusing an existing environment (recommended on this PC)

The existing environment already has `faster-whisper`, `ctranslate2`, `av`,
`sounddevice`, `numpy`, `onnxruntime` and `pywin32`. Two packages are missing:
**PySide6** and **psutil**.

Nothing has been installed for you. Run exactly this (it asks for your approval
by being your command):

```bat
C:\friday\friday\.venv\Scripts\python.exe -m pip install "PySide6>=6.7,<7" "psutil>=5.9"
```

That is the only install step. Existing models, the existing virtual
environment and the existing packages are reused, not replaced.

### 3b. A fresh environment (portable install, any PC)

```bat
cd /d C:\friday\FRIDAY-New
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3c. Getting the files to `C:\friday\FRIDAY-New`

From wherever you extracted the archive (adjust the source path):

```bat
mkdir "C:\friday\FRIDAY-New"
robocopy "C:\Users\mark\Downloads\FRIDAY-New" "C:\friday\FRIDAY-New" /E /XD __pycache__ .venv build\Friday dist
```

`robocopy` exit codes 0–7 mean success. Or simply copy the folder in Explorer.

---

## 4. Run

```bat
cd /d C:\friday\FRIDAY-New
C:\friday\friday\.venv\Scripts\python.exe main.py
```

or double-click **`start_friday.bat`** (no console) /
**`start_friday_console.bat`** (shows messages).

The 1.0.1 visual refresh uses a unified midnight/teal design across the main HUD
and Settings pages. Settings → General includes **Speak a short greeting when
Friday starts** (enabled by default). Friday now speaks the startup greeting after
the window appears; if the voice backend cannot start, the error is shown in the
conversation instead of leaving the status stuck on SPEAKING.

First start creates:

| Path | Contents |
| --- | --- |
| `%APPDATA%\Friday\settings.json` | all settings |
| `%APPDATA%\Friday\personality.json` | her voice — edit freely |
| `%APPDATA%\Friday\credentials.dat` | DPAPI-encrypted API key (only if you add one) |
| `%LOCALAPPDATA%\Friday\Assets` | downloaded models and voices |
| `%LOCALAPPDATA%\Friday\Logs\friday.log` | log |

---

## 5. First-run guide

1. **Settings → Voice and Speech.** Pick your microphone. Pick a recognition
   model — if `C:\friday\friday\models\faster-whisper-small.en` or the Hugging
   Face cache exists it is already listed; otherwise install one from
   **Downloads and Components**. Press **Test voice** to check the output.
2. **Hold the button** (or press `Ctrl+Alt+Space` anywhere) and say something:
   *"system status"*, *"open notepad"*, *"volume 40"*.
3. **Settings → AI Provider** if you want conversation. Without a model she
   still controls the system and speaks; she just says her model isn't running
   instead of inventing an answer.
4. **Settings → Downloads and Components** for anything optional.
5. Close the window: she keeps running in the tray. Quit from the tray menu.

Quick controls under the orb: Screenshot, Mute, Wi-Fi, Bluetooth.
Tray menu: Show, Start listening, Compact window, Settings, Quit.

---

## 6. What she can do (the whole allowlist)

| English | Persian | Action |
| --- | --- | --- |
| open / launch / start *app* | «*app* را باز کن» | `app.launch` |
| close / quit *app* (asks first) | «*app* را ببند» | `app.close` |
| is *app* running | «آیا *app* باز است» | `app.status` |
| volume up / down / 35 / mute / what's the volume | «صدا را زیاد/کم کن»، «صدا ۴۰»، «قطع کن» | `volume.*` |
| brightness 60 / brighter / dim | «روشنایی ۷۰» | `brightness.*` |
| turn on/off wi-fi, wifi status | «وای فای را خاموش کن» | `wifi.*` |
| turn on/off bluetooth | «بلوتوث را روشن کن» | `bluetooth.*` |
| take a screenshot | «اسکرین شات بگیر» | `screenshot.capture` |
| google *topic* / search for *topic* | «*topic* را جستجو کن» | `web.search` |
| camera / microphone / location settings | «تنظیمات دوربین» | `device.info`, `settings.open` |
| battery | «باتری» | `battery.report` |
| system status / cpu / ram / gpu | «وضعیت سیستم» | `system.report` |
| joke, hello, who are you, help, thanks, bye | «لطیفه»، «سلام»، «تو کی هستی» | conversation pools |

Anything else goes to the language model (local, or cloud if you enabled it).
Friday processes microphone input as English commands. `.en` checkpoints are forced
to English; multilingual checkpoints can auto-detect language, but Persian transcripts
are rejected by the assistant instead of being treated as commands. Persian remains
available through typed chat and the selected spoken-reply voice.
Screenshots are saved to `Pictures\Friday` (configurable) and never uploaded.

Deliberately **not** implemented: shutdown/restart, file deletion, registry
edits, timers, reminders, notebooks, arbitrary PowerShell, arbitrary URLs.

---

## 7. Speech

**Recognition** — `faster-whisper`, CPU, `int8` by default, one model instance
reused, `local_files_only=True` so nothing is fetched behind your back.
The microphone workflow processes English commands only. `.en` checkpoints
are forced to English; multilingual checkpoints use automatic language detection,
but Persian transcripts are rejected by Friday's command pipeline. Use `tiny.en`
on older CPUs, `base.en` for a balance, or `small.en` for higher accuracy. Persian
remains supported in typed chat and spoken replies.

**Voice** — two categories, kept honestly separate:
* *Windows SAPI voices* — whatever Windows has installed, listed with their
  language, with rate/volume. Speaking runs in a long-lived PowerShell worker.
* *Downloaded Piper voices* — neural voices used through the Piper engine. A
  downloaded `.onnx` file is never described as a Windows voice.

**Wake word** — uses openWakeWord, a low-power detector rather than speech
transcription. Import a compatible `.onnx` classifier in Settings → Wake Word.
ONNX detection also needs the `melspectrogram.onnx` and `embedding_model.onnx`
feature files. Friday reuses these from the installed openWakeWord package or its
own asset folder; otherwise install **OpenWakeWord ONNX feature models** from
Settings → Downloads. Always-listening is off by default. The custom Friday model
is user-supplied; its recognition accuracy depends on the model and microphone.

---

## 8. Downloads (Settings → Downloads and Components)

Every URL below was checked against the publisher's server. Sizes are
approximate; the exact byte count comes from the server when the transfer starts
and is what the file is verified against.

| Component | Language | Approx. | Source |
| --- | --- | --- | --- |
| Whisper Tiny | English | 76 MB | `huggingface.co/Systran/faster-whisper-tiny.en` |
| Whisper Small | English | 484 MB | `huggingface.co/Systran/faster-whisper-small.en` |
| Whisper Base | English-balanced checkpoint | 148 MB | `huggingface.co/Systran/faster-whisper-base.en` |
| Whisper Small | English | 484 MB | `huggingface.co/Systran/faster-whisper-small.en` |
| Piper engine | — | 22 MB | `github.com/rhasspy/piper/releases/tag/2023.11.14-2` |
| Lessac | English | 63 MB | `huggingface.co/rhasspy/piper-voices` |
| Amy (low) | English | small | `huggingface.co/rhasspy/piper-voices` |
| امیر (Amir) | Persian | medium | `huggingface.co/rhasspy/piper-voices` |
| openWakeWord engine | — | pip | `github.com/dscripka/openWakeWord` (command shown, never run for you) |
| Ollama | — | link | `ollama.com/download/windows` (official installer page) |
| llama3.2:3b, qwen2.5:3b | Multilingual | ~2 GB | via `ollama pull` |

Every row shows name, description, language, size, live progress, speed, state,
and offers Download / Cancel / Retry / Remove / Use, plus **existing resource
detection**: Friday looks in her own asset folder, your configured folders, a
`models` folder next to the app, the developer paths *if they exist*, and the
Hugging Face cache. Duplicate downloads are refused; a cancelled transfer keeps
its `.part` file so Retry resumes with a range request. File downloads now try
the official source first, then configured mirrors (`hf-mirror.com`, ModelScope
for Whisper Tiny English, and a compatible public mirror). Failed sources are
skipped automatically; partial transfers resume when the next server supports
HTTP Range. Tiny English's model weights are SHA-256 checked before acceptance.

---

## 9. AI providers

* **Local (default)** — Ollama at `http://127.0.0.1:11434`. Detects the service,
  lists pulled models, selects one, never downloads a model by itself.
* **Cloud** — any OpenAI-compatible endpoint: base URL, key, model name. The key
  is encrypted with **DPAPI** for your Windows user and never appears in the
  source, the installer or the log. Nothing is transmitted until you tick the
  consent box *and* select the cloud provider.

`ai.temperature`, `max_tokens` and `history_turns` are honoured. A failed
provider is reported in one sentence, and system controls still work.

---

## 10. Monitoring and alerts

CPU (psutil, or `GetSystemTimes` when psutil is absent), RAM
(`GlobalMemoryStatusEx`), battery (`GetSystemPowerStatus`), disk
(`GetDiskFreeSpaceEx`), GPU utilisation and dedicated memory through the Windows
PDH counters (`GPU Engine`, `GPU Adapter Memory`) — Intel, AMD and NVIDIA alike.
There is no fabricated number: if a counter is unavailable the card says
**Unavailable**.

Refresh: CPU/RAM every 2 s, GPU every 3 s, connectivity every 20 s.

Alerts: low battery 20 %, critical 10 %, charging connected, CPU ≥ 90 % sustained
60 s, RAM ≥ 90 %, free disk ≤ 10 %, internet lost/restored. All thresholds and
the cooldown (default 900 s) are editable, alerts are de-duplicated, delivered as
Windows notifications, and spoken when she is idle. Temperature is only used if a
real sensor reading exists.

---

## 11. Windows compatibility (read this)

| | Status |
| --- | --- |
| Windows 11 x64 | Supported target |
| Windows 10 22H2 (19045) | Supported target |
| Windows 10 1903 (18362) — this PC | Development test environment only |
| Older than 1809 | Not supported, not claimed |

What may differ on build 18362: GPU performance counters, some `ms-settings:`
pages, and `netsh`/PnP behaviour around radios. Friday checks the result of every
change and tells you what actually happened.

---

## 12. Privacy and security

* Local speech recognition, local TTS, local monitoring. No telemetry, no
  accounts, no analytics.
* Microphone state is always visible; always-listening is off until you enable a
  wake model yourself.
* Screenshots are written to your own folder only.
* API keys: Windows DPAPI (`CryptProtectData`) bound to your user account. If
  DPAPI is unavailable the key is *not* written to disk at all.
* No shell execution from text: `friday/actions/` is a fixed allowlist; the
  parser only produces a named action with typed, range-checked parameters. Any
  PowerShell Friday runs is a constant string from this project (or contains only
  a validated integer / PnP identifier).
* Destructive or ambiguous actions (`app.close`) ask before running.
* Protected Windows processes are refused outright.

See Settings → Privacy for the live list of everything she can do.

---

## 13. Performance

Idle cost is a 33 ms repaint of one small widget, a 2 s metric sample and a 3 s
GPU counter read. Whisper loads only when you speak and is reused afterwards.
Piper and SAPI engines start on first use. Nothing polls the disk or the network
in a loop except the 20 s connectivity probe (disable it in Settings).

---

## 14. Build a Windows installer

```bat
cd /d C:\friday\FRIDAY-New
python -m pip install pyinstaller
build\build_exe.bat
```

That produces `dist\Friday\Friday.exe` (one-folder build, fastest start).
Then, with [Inno Setup 6](https://jrsoftware.org/isdl.php) installed:

```bat
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\friday.iss
```

→ `dist\installer\FRIDAY-Setup-1.0.1.exe` (per-user install, no admin prompt).

The installer contains the application and its Python dependencies only. Models
and voices stay optional downloads, so the installer stays small. Nothing in the
build references a personal folder.

---

## 15. Tests

```bat
cd /d C:\friday\FRIDAY-New
C:\friday\friday\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite is headless — no Qt, no microphone, no model download — and covers:
settings persistence, the personality pools, 60+ bilingual command parses, the
action allowlist and its validation, real HTTP downloads (resume, truncation,
cancel, duplicate prevention, safe removal), model discovery in four locations,
alert thresholds and cooldowns, the PNG encoder, system/GPU monitor shape, and
the assistant's chat/action/confirmation/consent paths with a fake provider.

---

## 16. Still needs testing on real hardware

The code for these is complete and statically checked, but only a real Windows
session can prove them:

1. Microphone capture and Whisper transcription quality.
2. SAPI voice playback through the PowerShell worker (voice list is live).
3. Piper engine + downloaded voice playback.
4. Wake word with an imported model.
5. Wi-Fi and Bluetooth toggling (admin prompt, actual radio state).
6. Brightness on the internal panel; the external-monitor fallback message.
7. Core Audio volume set/mute read-back.
8. Screenshot of the real desktop (this build only proves the encoder).
9. GPU counters on the Intel HD 5500 / Radeon R5 M255 pair.
10. Battery alerts on a real battery.
11. App launch/close against your installed Start Menu shortcuts.
12. Windows notifications from the tray.
13. The PyInstaller build and the Inno Setup installer.
14. Startup-with-Windows entry after a sign-out/sign-in cycle.

---

## 17. Licence

Application source: yours to use and modify. Third-party components keep their
own licences — see `THIRD-PARTY-LICENSES.md`. Models and voices are downloaded
separately and carry the licences of their publishers.
