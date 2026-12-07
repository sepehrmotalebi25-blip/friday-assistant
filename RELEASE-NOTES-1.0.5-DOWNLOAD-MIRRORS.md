# F.R.I.D.A.Y. 1.0.5 — resilient model downloads

## Download fallback

- Download files try the official source first and then per-file HTTPS mirrors.
- Whisper files fall back to `hf-mirror.com`; `tiny.en` also has a ModelScope
  candidate (`gpustack/faster-whisper-tiny.en`) and a compatible public mirror.
- Piper voice files also have alternate Hugging Face-compatible mirror URLs.
- The active source and fallback attempts are visible in the Downloads status.
- Partial `.part` files remain resumable across sources when the mirror supports
  HTTP Range. If a server ignores Range, the current file restarts cleanly.
- Tiny English's `model.bin` is checked against the upstream SHA-256 before a
  source is accepted; a checksum mismatch automatically advances to the next
  mirror instead of installing an untrusted file.

## Validation

- Unit tests cover a primary HTTP failure followed by mirror success.
- Unit tests cover a primary source returning the wrong bytes, SHA-256 rejection,
  and successful download from the next mirror.
- Existing resume, cancellation, truncation, duplicate-start, safe-removal, and
  catalogue checks remain in place.

ModelScope's raw-file URL format follows its SDK's documented
`api/v1/models/.../repo` endpoint. The ModelScope candidate is configured only
for the published `gpustack/faster-whisper-tiny.en` conversion; other repositories
fall back to Hugging Face mirror hosts rather than guessing ModelScope model IDs.
