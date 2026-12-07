# F.R.I.D.A.Y. 1.0.2 — speech, commands and Install Needed fixes

Nothing here was run on Windows (the review environment is Linux). Unit tests cover the portable
logic; the Windows-only parts (PowerShell speech worker, WinRT radios, registry lookups, audio)
must be confirmed on your PC.

## Speech output
- `tts_worker.ps1` rewritten. The old `SpeakCompleted` handler could never run while the script
  waited in `ReadLine()`, so "END" never arrived and Friday stayed in SPEAKING for up to a minute
  (blocking alerts and the wake word). stdin is now read on a .NET thread and the synthesizer state
  is polled. Output is written without a UTF-8 byte-order mark; the BOM made `READY` unreadable.
- A worker that dies or never becomes ready now reports a real reason and is cleaned up.
- Persian text with the SAPI engine is routed to an installed Persian Piper voice automatically;
  if no Persian voice exists the error says so instead of staying silent.
- A Piper utterance replaced by a newer one is no longer reported as "Voice output is unavailable".

## Speech input
- The global shortcut (Ctrl+Alt+Space) was registered but never connected. It now toggles listening.
- Silence used to be counted from the moment recording started, so recording could stop before you
  began to speak. Silence now counts only after speech was heard; there is an 8 s no-speech timeout.
- The speech threshold adapts to the microphone's noise floor (quiet microphones work).
- The hold-to-talk buttons are true push-to-talk (no auto-stop); hotkey/tray/wake word auto-stop.
- Friday stops talking before listening, and the wake-word acknowledgement finishes first.
- With Language set to Auto/Persian, an installed multilingual Whisper model is chosen automatically
  (English-only `.en` models cannot transcribe Persian). In auto mode only English/Persian are
  considered, which fixes short commands being detected as other languages.
- A completely silent microphone now gets a specific message.

## Commands / tasks
- Whisper punctuation and filler ("Open Chrome.", "لطفا کروم رو باز کن.", "Friday, ...") are removed
  before matching. Previously most Persian commands failed because of the trailing full stop.
- "ram" matched inside "Telegram"/"program": "open Telegram" produced a system report. Fixed (whole-word).
- Relative amounts ("volume up by 20") no longer become absolute values; more Persian phrasings.
- Short smalltalk only: long questions containing "help"/"کمک" now reach the language model.
- Yes/No confirmation accepts "Yes, please", "بله،", etc.
- Application matching is strict: "photoshop" no longer opens PowerShell; near-misses are fuzzy-matched.
- Apps are found through the registry's App Paths (Chrome, Word...), Windows Settings/Camera open through
  their protocol, and a failed shortcut falls back to other methods.
- Closing works for apps that keep background processes (Chrome, Spotify) and for Store apps.
- Wi-Fi and Bluetooth use the Windows radio API first (no administrator rights needed), with the
  previous netsh / PnP methods as fallback.

## Install Needed / Downloads
- Python packages (numpy, sounddevice, faster-whisper, psutil, openWakeWord) can now be installed
  from the tab with pip; they work without restarting Friday.
- Rows update live (progress used to freeze), keep a stable order, and "Install recommended" queues
  the essentials for Persian + English.
- Piper engine was never detected after install (zip contains a `piper` folder). Fixed.
- Removing one voice deleted the whole `tts` folder. Fixed.
- Ollama is found even when PATH is not updated; `ollama list` no longer blocks the interface.
- Whisper large models also download `preprocessor_config.json`.
- Fixed the wrong speed readout and the "More voices" button opening the Wake tab.
