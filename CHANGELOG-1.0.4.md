# F.R.I.D.A.Y. 1.0.4 — Linux-inspired HUD, personality and English ears

## Visual and settings refresh
- Main window follows the Linux HUD hierarchy: TRANSCRIPT rail, animated CORE, SYSTEM telemetry, and command footer.
- Midnight/teal instrument styling, grid and corner-marked panels are consistent across the main window and settings.
- Settings use a dedicated SYSTEM CONFIGURATION shell with category navigation and controls grouped by purpose; dialog sizing adapts to laptop screens.
- Chat cards use the sharper HUD geometry. Persian messages are right-to-left in the chat composer/transcript without changing microphone language.

## Personality
- British, composed, dry-witted persona with brief, varied acknowledgements and a configurable form of address.
- Wit, warmth and answer-detail controls feed the assistant prompt. Phrase pools avoid immediate repetition.
- Existing user profiles are migrated without discarding custom phrases.

## Language contract
- Microphone recognition is always forced to English (`en`).
- Persian typed chat remains supported; replies may be spoken through the configured Persian Piper voice.
- Multilingual Whisper checkpoints are removed from the selectable/downloadable microphone catalog; only `.en` models are offered.

## Wake-word and microphone reliability
- Wake detection acknowledges a pause only after its PortAudio input stream has actually closed.
- Push-to-talk pauses the wake listener before opening the recorder.
- After transcription, processing and any spoken reply, the wake listener resumes when the assistant is idle; its lifetime is independent of the recorder stop flag.
- Recorder start/stop serialization and final callback draining are covered by regression tests.

## Additional fixes
- Removed duplicate insertion of Downloads component rows.
- Reused the user's existing sibling Python environment through relative launcher discovery; no personal absolute path is hard-coded.
- Settings window adapts to common laptop screen sizes.

## Validation
- Python compile check successful.
- 163 automated tests pass.
- 5 GUI tests are skipped in this build environment because PySide6 is not installed here; run them on the Windows environment that has the project dependencies.
- Audio capture, physical wake model and voice playback still require final verification on the target Windows laptop.
