# F.R.I.D.A.Y. 1.0.3 — Voice and Wake reliability

This source release prioritizes the microphone / speech lifecycle.

## Wake-word and capture

- Wake detector releases its PortAudio stream when paused; the assistant waits for confirmed release before opening the recorder.
- Wake handoff runs off the detector callback thread, waits for microphone release before greeting, then waits for all output audio and an acoustic tail before recording.
- Manual push-to-talk cancels a pending wake greeting before waiting for the input device.
- If a wake-triggered microphone release cannot be confirmed even after stopping the listener, Friday fails closed: it does not play the greeting or start a competing recorder.
- Wake stream open/read failures retry with a delay rather than spinning or leaving a competing stream alive.
- Wake model loading selects ONNX or TFLite based on the imported file extension.

## Listening and recognition

- Recorder uses supported native input rates and resamples for Whisper.
- Recorder waits for the final PortAudio callback before collecting samples, preserving the last audio block; concurrent start/stop is serialised and failed partial streams are closed.
- Speech onset uses hysteresis and does not learn a spoken first word as background noise during calibration.
- No-speech and post-speech silence timeouts are separate.
- Auto/Persian recognition refuses English-only Whisper checkpoints and selects/requires a multilingual model.
- Cached transcriber reloads when model, language, precision or CPU thread settings change.

## Speaking

- Piper synthesis itself remains in the speaking state until WAV playback ends; wake handoff cannot race against synthesis.
- Persian passages route to the Persian Piper voice; English passages route to the configured Windows SAPI voice. Mixed passages are played in order.
- Piper errors remain visible instead of silently routing Persian to an English voice.
- SAPI worker startup/voice-selection failures are surfaced promptly.

## Controls and validation

- Global `Ctrl+Alt+Space` is connected to start a voice turn. The on-screen microphone button remains hold-to-talk.
- Automated release validation: 160 passed; 5 optional Qt UI tests skipped in the headless environment without PySide6.
- Real microphone, wake-model accuracy, Windows SAPI playback and speaker output still require testing on the target Windows computer.

No EXE, installer, downloaded Whisper model, wake model or Piper voice weights are included. Existing assets in `%LOCALAPPDATA%\Friday\Assets` are reused.
