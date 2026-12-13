# Continuum

A personal agent you message from your phone (iMessage via Photon) or the web. It does a multi-step browser
chore end to end, **proves** the result by re-reading the page, and reports back with evidence. The first time it
sees a task type it explores and you guide it once; then it **writes code for the process** (a skill), so the next
run is faster, cheaper and needs no help. When the site changes, it repairs the broken step and patches its own code.

> Work in progress — built at the YC Personal Agents Hackathon (Notte × Smol Machines × TraceRoot), 2026-12-13.

## Learning ladder

| Level | Name | Who drives | Typical cost |
|---|---|---|---|
| L0 | Explore | The model, every step (observe → act) | Slow; may ask you |
| L1 | Guided | The model, plus your guidance, which is saved | You help once |
| L2 | Compiled | Generated `skill.py`; the model is used only to repair | Fast; no help needed |
| L3 | Trusted | L2 after 2 consecutive verified runs with no help and no repairs | Fast; asks only when policy requires |

## Run locally

```bash
cp .env.example .env   # fill in keys
uv sync
uv run playwright install chromium   # only for CONTINUUM_BROWSER=local
uv run uvicorn continuum.main:app --port 8000
uv run pytest -q                     # AC1-AC3 need no network
```
