# modelscope-h3-image

An Agent Skill for ModelScope-hosted `MiniMax/MiniMax-H3-Image`: text-to-image and single-reference editing.
Version 0.7.1 · macOS / Linux / Windows · Python 3.9+ · standard library only.

**North star:** one submission per call, verified results, recoverable failures — never turn one failure into two charges.
See [POSITIONING.md](POSITIONING.md) (Chinese) for principles, non-goals and admission test.

## Install & use

Clone this repository into your Agent's skills directory (the folder should be named `modelscope-h3-image`).
Read [SKILL.md](SKILL.md) for the full Agent contract.

```bash
python3 scripts/ms_image.py auth status
python3 scripts/ms_image.py auth set
python3 scripts/ms_image.py generate \
  --prompt "A golden British Shorthair cat on a wooden table, soft window light, photorealistic" \
  --size 1536x1024 --seed 42 --out ./cat.png
# long prompts: --prompt-file prompt.txt (UTF-8, mutually exclusive with --prompt)
# resume without re-submitting: wait --task-id "<id>" --out /absolute/path/out.png
# edit: python3 scripts/ms_image.py edit --reference source.png --prompt "Edit <Picture 1>. ..." --out edited.png
```

For `edit`, omitting `--size` now defaults the request size to the reference image dimensions (when within
64–2048 px). The real API otherwise falls back to 760x1280 even for a square reference. Editing is not
mask/inpainting: composition and background details can drift, so inspect the result before reporting.

After generation, the Agent **must inspect the saved image** (read it with an available image viewer tool),
check subject/edits/kept attributes, and report absolute path, format, dimensions and sha256 before saying it
matches the prompt. `ok:true` only means the download was a valid image. Never auto-resubmit a paid generation
after a failure; use `wait` with the existing `task_id`.

## Guarantees

- stdout is one JSON object for successes, expected errors and unexpected internal errors (`--help/--version` are text).
- Downloads are validated by magic bytes (PNG/JPEG/WebP/GIF) and size-capped (64 MiB) before atomic save.
- One POST per call; polling GETs and downloads retry a bounded number of times; outputs are not overwritten unless `--overwrite`.
- `MODELSCOPE_API_BASE` must be HTTPS (loopback HTTP allowed for tests only); invalid values fail before any request.
- Token: environment first (`MODELSCOPE_API_TOKEN`, plus two compat names) then `<skill>/.env` (0600 on POSIX). `auth status --check` exits 3 when unconfigured.

Details: [references/errors.md](references/errors.md) · [references/credentials.md](references/credentials.md) · [CHANGELOG.md](CHANGELOG.md).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

All tests are offline (loopback mock API; no ModelScope calls, no credits consumed). CI runs them on
Ubuntu/macOS/Windows with Python 3.9 and 3.12.

Not for: multiple references, masks/inpainting, batch queues, video, local inference, exact typography or
licensing clearance. API availability, pricing and quotas belong to ModelScope.

MIT © 2026 Aetherionax.
