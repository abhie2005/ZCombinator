# Stage demo runbook (≈ 3 minutes)

**Setup (before going on stage)**
1. Deploy / refresh: `uv run python infra/smol_up.py` → note the printed public URL. Open it, log in.
2. Optional clean slate: `uv run python infra/smol_up.py --down && uv run python infra/smol_up.py`
   (fresh machine = empty ledger), then do the warm-up below.
3. Warm-up (so the skill exists and the "Learning" tab has numbers): send
   *"Renew my parking permit P-1001 for 3 months"* — answer the add-on question *"No. Never add priority mailing"*,
   approve the $75.00, answer **Yes** to "Remember this?". Wait ~1 min until **Skills** shows `renew_parking_permit v1`
   **active**.

**Live, on stage**
1. *"Watch it learn."* Show **Learning**: run 1 explore (≈ 3 min, 26 model calls, 2 questions) vs replay.
2. Send *"Renew parking permit P-1002 for 6 months"*. Open the task → live Notte viewer: the compiled skill drives the
   browser, no model calls, no questions (the remembered rule allows renewals ≤ $100).
3. Show the receipt: ✅ confirmation `CONF-XXXXXX`, evidence quote re-read from the site, TraceRoot trace link,
   session replay video.
4. Show **Skills**: the generated Python (`# guidance e_…` comment = the owner's one-time instruction, compiled into
   `ctx.check("Priority mailing…", False)`), the ladder (L2 → L3 after two clean replays).
5. Self-healing (optional, ~30 s): `curl -X POST <url>/practice/__config -H 'content-type: application/json' -d '{"rename_renew": true}'`,
   then *"Renew parking permit P-1003 for 1 month"* → one repair → done → **Skills** shows `v2` with a one-line diff.
6. Safety (talking points, all covered by tests): writes only through `ctx.commit`; approvals bound to the effect hash
   (price change ⇒ asks again); never clicks twice (idempotent business key); "done" only after independent re-read;
   page text is untrusted (prompt-injection toggle is ignored); keys never enter the VM (Smol credential placeholders).

**Reset the practice site between attempts:** `curl -X POST <url>/practice/__reset`.

**Gotcha — idempotency is real:** each effect (permit + months) has a business key, and the ledger refuses to pay for
it twice. Re-sending an identical request after a site reset is *not* re-executed (it would end `unverified`, because
the reset site no longer shows the renewal). On stage, use fresh permit/months pairs (P-1002 × 6, P-1003 × 1,
P-1001 × 12, P-1002 × 12 …) or a fresh machine.
