# Continuum

**A personal agent that does real browser chores end to end, proves it did them, and turns your one-time guidance
into code — so the next run is faster, cheaper, and needs no help.**

You message it (web UI, or iMessage via Photon). It runs the chore in a live cloud browser (Notte), stops at the one
irreversible step to check your rules, re-reads the site to **prove** the result (confirmation number + the exact page
text as evidence), and reports back. The first time it sees a kind of task, it explores and asks you about anything
ambiguous. Then it **compiles what happened into a Python skill**, validates it with a dry run, and promotes it. Next
time the skill replays with zero model calls. When the site changes, it repairs the broken step and patches its own code.

Built at the YC Personal Agents Hackathon (Notte × Smol Machines × TraceRoot), 2026-12-13.

## Measured learning curve (from the `runs` table; also in TraceRoot)

Same chore — renew a parking permit on the practice site — first run vs. the compiled skill on different parameters:

| Run | Browser | Mode | Seconds | Model calls | Questions to owner | Cost |
|---|---|---|---:|---:|---:|---:|
| 1 — "Renew P-1001 for 3 months" | Notte cloud (Smol deploy) | Explore + guided | 193.2 | 26 | 2 | $0.044 |
| 2 — "Renew P-1002 for 6 months" | Notte cloud (Smol deploy) | Replay `v1` | **23.7** | **0** | **0** | **$0.000** |
| 1 — same task | local Chromium | Explore + guided | 38.1 | 13 | 2 | $0.020 |
| 2 — same task | local Chromium | Replay `v1` | **0.51** | **0** | **0** | **$0.000** |
| 3 — site renamed "Renew" → "Extend" | local Chromium | Replay + 1 repair → `v2` | 4.5 | 1 | 0 | $0.001 |

Every row ended `done` with an independently verified receipt (`CONF-XXXXXX` + evidence quote). Run 3's drift was
repaired at runtime and the learner promoted `v2`, whose diff against `v1` is exactly the one broken line.

## The learning ladder

| Level | Name | Who drives | Typical cost |
|---|---|---|---|
| L0 | Explore | The model, every step (observe → act) | Slow; may ask you |
| L1 | Guided | The model, plus your guidance, which is saved | You help once |
| L2 | Compiled | Generated `skill.py`; the model is used only to repair | Fast; no help needed |
| L3 | Trusted | L2 after 2 consecutive verified runs with no help and no repairs | Fast; asks only when policy requires |

## Architecture

```
 iMessage (Photon) ─┐                     ┌──────────── LEDGER (SQLite, sole writer) ────────────┐
 Web UI ────────────┼─► FRONT BRAIN ─────►│ tasks · events(L2) · items(L1) · skills · questions ·   │
                    │   route · status ·   │ commits · runs · kv                                    │
                    │   Needs-you · report └───────────────────────▲──────────────────────────────┘
                    │                          BACK BRAIN (runner) │
                    │      router: skill match? ─yes─► REPLAYER (skills/<name>/vN.py) ─drift─┐
                    │                     │no                 │                              ▼
                    │                     └────────────► NAVIGATOR (LLM loop) ◄──── repair one step
                    │                                        │
                    │                           ctx API + GATE (only door to the browser)
                    │                                        │
                    │                           BrowserPort → Notte session (1 per task attempt)
                    │                                        │           viewer_url · replay.mp4
                    │                           VERIFIER (independent re-read, grounded) → receipt
                    └──────────── report ◄───────────────────┤
                                                             ▼
        LEARNER: trace (TraceRoot) + step log + guidance → compile vN.py → lint → dry-run validate → promote
        TELEMETRY: TraceRoot spans on everything · evals for skill versions
        HOST: everything runs in one Smol Cloud microVM
```

### What makes it trustworthy

- **One door to the world.** Navigator and compiled skills both act only through `ctx` (`continuum/ctx.py`). Clicks on
  anything that looks like a write ("Pay", "Submit", "Cancel subscription"…) are blocked; the only way to change state
  is `ctx.commit(effect, …)`.
- **Policy before every write.** `commit` checks the declared effect against your rules (deny > allow > ask). Approvals
  are bound to a hash of the exact effect: if the total changes after you approved, the old approval stops working and
  the agent asks again.
- **Never pays twice.** Each effect has a business key; the commit is reserved before the click, the click happens at
  most once, and an uncertain click (timeout) is resolved by re-reading the site, never by clicking again.
- **"Done" means proven.** The verifier re-navigates and re-reads the page; the confirmation number in your report is
  inserted by code from that receipt, and the report is checked so no other confirmation can appear.
- **Learning changes how, never what is allowed.** Skills and site notes are learned automatically; a new permission is
  only ever created when you answer "Remember this? → Yes".
- **Generated code is sandboxed.** Skills must pass an AST allowlist lint (only `ctx.*` calls, no imports, exactly one
  commit, no hard-coded values from the source run) and a dry-run validation before promotion.
- **Page text is data, never instructions.** Observations are wrapped as untrusted; a prompt-injection toggle on the
  practice site is part of the test suite.

### Code map

| Module | Role |
|---|---|
| `continuum/front.py` | Router, Needs-you cards, status (code-only), reports, "Remember this?" |
| `continuum/runner.py` | Task attempts: explore or replay → verify → receipt → learn |
| `continuum/navigator.py` | Explore and repair loops (structured `NavAction`s) |
| `continuum/ctx.py` | The ctx API: gate, commit idempotency, approvals, drift → repair, step log |
| `continuum/verify.py` | Independent, grounded verification |
| `continuum/policy.py` | Rules → allow / deny / ask |
| `continuum/learn.py` | Collect trace → compile skill → lint → dry-run validate → promote; patch after repairs; L3 |
| `continuum/skills.py`, `skill_lint.py` | Skill runtime (restricted exec) and AST lint |
| `continuum/memory.py` | L0/L1/L2 memory, trust tiers, deterministic FTS recall gate, context compiler |
| `continuum/telemetry.py` | TraceRoot spans, trace fetch, eval hooks |
| `continuum/browser/` | `BrowserPort`: Notte (cloud) and local Playwright backends |
| `continuum/channels/` | Web, Photon (iMessage), Primitive (email) |
| `continuum/practice/` | Deterministic practice site with drift / price-change / slow-confirm / injection toggles |
| `continuum/ui/` | Single-page web UI: chat, live tasks + viewer, skills ladder + diffs, learning curve |
| `verticals/<name>/` | Everything vertical-specific: sites, policy, eval cases, copy |

## Run locally

```bash
cp .env.example .env          # fill in the keys you have; everything degrades cleanly without the optional ones
uv sync
uv run playwright install chromium            # only for CONTINUUM_BROWSER=local
CONTINUUM_BROWSER=local uv run uvicorn continuum.main:app --port 8000
open http://127.0.0.1:8000                     # log in with CONTINUUM_UI_PASSWORD
```

Drive the whole learning loop through the API (acts as the owner and answers cards the way a human would):

```bash
uv run python scripts/e2e.py --reset "Renew my parking permit P-1001 for 3 months"   # run 1: explore, guided once
uv run python scripts/e2e.py "Renew parking permit P-1002 for 6 months"              # run 2: compiled replay
uv run python scripts/e2e.py "Renew parking permit P-1003 for 1 month" --config '{"rename_renew": true}'  # drift → repair → v2
uv run python scripts/demo_numbers.py                                                # run 1 vs run N
```

With `CONTINUUM_BROWSER=notte` the cloud browser must reach the app, so use the Smol deploy below (or a tunnel:
`make -f infra/Makefile tunnel`).

## Deploy (Smol Cloud, no Docker needed)

```bash
uv run python infra/smol_up.py            # boots python:3.12-slim, ships `git archive HEAD`, pip installs, starts uvicorn
uv run python infra/smol_up.py --down     # delete the machine
```

API keys are attached as Smol **credentials**: the VM only ever sees a placeholder and the host substitutes the real
key into HTTPS headers for the listed API hosts. Only committed files are shipped. A Dockerfile path also exists
(`make -f infra/Makefile image smol-image`).

## Tests

```bash
uv run pytest -q -m "not network"     # ledger, gate, commit idempotency, lint, policy, verify, memory, navigator,
                                      # runner, front/API, learner, practice site — no keys needed
```

## Stack

Notte (cloud browser, live viewer, session replay) · Smol Machines (microVM host + credential substitution) ·
TraceRoot (traces on every task and model call; skill evals) · OpenAI (structured outputs; a smart model for routing,
compiling and risky steps, a fast model for navigation) · Photon (iMessage front door) · SQLite + FTS5.
