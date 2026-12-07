# F.R.I.D.A.Y. 1.0.1 — UI and startup voice refresh

## Visual changes

- Reworked the main window into a branded top bar, system overview sidebar and conversation surface.
- Replaced the oversized glossy orb with a smaller holographic core, orbit arcs, signal markers and a quieter waveform.
- Unified the palette around midnight graphite, deep teal and soft mint.
- Applied a consistent Fusion palette to avoid Windows-native white controls leaking into dark pages.
- Fixed Settings pages and scroll-area viewports that were rendering white and hiding labels.
- Shortened Settings tab captions and added full tooltips so the navigation fits more cleanly.
- Updated chat messages into differentiated user, Friday and system message cards.

## Startup voice

- The old startup path added a greeting to the transcript but did not call text-to-speech.
- Friday now speaks a startup greeting after the main window has appeared, using a background thread so SAPI startup cannot freeze the UI.
- Added Settings → General → Greeting to enable or disable the spoken startup greeting.
- If the speech backend fails to start, Friday reports the error in the conversation and returns to the idle state.
- SAPI now starts its worker before voice, rate and volume settings are sent, fixing the first-use ordering issue.

## Bilingual speech output

- When the Persian Piper voice (for example `fa_IR-amir-medium`) is selected,
  Friday routes Persian text to Piper/Amir and English-only text to the configured
  Windows SAPI voice (for example Microsoft David).
- Added a separate Piper-only setting for users who intentionally want Piper to
  read all languages.

## Verification

- Python compileall: passed.
- Unit tests: 107 passed.
- The test suite was run in a Linux container with compatibility shims for Windows-only `ctypes.WINFUNCTYPE` and `winsound` imports. This validates portable logic, not Windows hardware behavior.
- The Qt GUI could not be rendered in the review container because PySide6 is not installed there. The new palette and layout still need visual confirmation on the user's Windows machine.
- Microphone, SAPI/Piper playback, tray behavior, hardware actions and Windows installer builds still require Windows testing.
