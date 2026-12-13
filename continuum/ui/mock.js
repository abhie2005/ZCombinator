/* ==========================================================================
   Continuum UI — Mock API Fixture Module (?mock=1)
   Provides complete, interactive fixture data matching docs/CONTRACTS.md §6
   so the UI can be developed, demoed, and verified without a live backend.
   ========================================================================== */

(function () {
  var now = Date.now();
  var MIN = 60 * 1000;
  var HOUR = 60 * MIN;

  var MOCK_BROWSER_HTML = [
    '<!DOCTYPE html><html><head><meta charset="utf-8"><style>',
    'body{margin:0;font-family:-apple-system,BlinkMacSystemFont,Inter,sans-serif;background:#f8fafc;color:#0f172a;padding:24px;}',
    '.nav{display:flex;justify-content:space-between;align-items:center;padding-bottom:14px;border-bottom:1px solid #e2e8f0;margin-bottom:20px;}',
    '.logo{font-weight:700;font-size:15px;color:#1e3a8a;letter-spacing:-0.01em;}',
    '.pill{background:#dbeafe;color:#1d4ed8;font-size:11px;font-weight:600;padding:3px 9px;border-radius:999px;}',
    '.box{max-width:460px;margin:0 auto;background:#fff;border:1px solid #cbd5e1;border-radius:12px;padding:20px;box-shadow:0 4px 16px rgba(15,23,42,.06);}',
    'h1{margin:0 0 14px;font-size:20px;}',
    '.row{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid #f1f5f9;font-size:14px;}',
    '.row strong{font-family:ui-monospace,monospace;}',
    '.total{display:flex;justify-content:space-between;padding:14px 0 16px;font-size:18px;font-weight:700;color:#0f172a;}',
    '.btn{width:100%;padding:11px;border-radius:8px;border:2px solid #2563eb;background:#2563eb;color:#fff;font-weight:600;font-size:14px;position:relative;}',
    '.gate{margin-top:12px;background:#fef2f2;border:1px solid #fecaca;color:#b91c1c;border-radius:8px;padding:9px 12px;font-size:12px;font-weight:600;}',
    '</style></head><body>',
    '<div class="nav"><div class="logo">Demo City Permits</div><span class="pill">owner@demo.city</span></div>',
    '<div class="box">',
    '<h1>Review renewal</h1>',
    '<div class="row"><span>Permit</span><strong>P-1001</strong></div>',
    '<div class="row"><span>Plate</span><strong>7ABC123</strong></div>',
    '<div class="row"><span>Duration</span><strong>6 months</strong></div>',
    '<div class="row"><span>Add-ons</span><strong>None (Priority mailing unchecked)</strong></div>',
    '<div class="total"><span>Total</span><span>$150.00</span></div>',
    '<button class="btn" disabled>Pay and renew (paused at commit gate)</button>',
    '<div class="gate">⏸ Continuum Policy Gate: $150.00 exceeds $100.00 auto-allow rule. Waiting for owner approval…</div>',
    '</div></body></html>'
  ].join('');

  var MOCK_VIEWER_DATA_URL = 'data:text/html;charset=utf-8,' + encodeURIComponent(MOCK_BROWSER_HTML);

  var SKILL_V1_CODE = [
    '"""Renew a Demo City parking permit (compiled from guided run t_01J9RUN1EXPLORE)."""',
    '',
    'async def run(ctx, permit_id, months):',
    '    ctx.step("Open permits portal and sign in")',
    '    await ctx.goto("/login")',
    '    await ctx.fill("Email", ctx.secret("demo-city-permits.email"))',
    '    await ctx.fill("Password", ctx.secret("demo-city-permits.password"))',
    '    await ctx.click(role="button", name="Sign in")',
    '    await ctx.expect(text="Your permits")',
    '',
    '    ctx.step("Open renewal page for target permit")',
    '    await ctx.click(role="link", name=f"Renew {permit_id}")',
    '    await ctx.expect(text=f"Renew permit {permit_id}")',
    '',
    '    ctx.step("Select duration and remove paid add-ons")',
    '    await ctx.choose("Duration", f"{months} months")',
    '    await ctx.check("Priority mailing (+$4.99)", False)  # guidance e_01J9GUID01: never pay for priority mailing',
    '    await ctx.click(role="button", name="Continue")',
    '    await ctx.expect(text="Review renewal")',
    '',
    '    ctx.step("Commit payment and verify confirmation")',
    '    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)'
  ].join('\n');

  var SKILL_V2_CODE = [
    '"""Renew a Demo City parking permit (auto-repaired after Renew -> Extend drift)."""',
    '',
    'async def run(ctx, permit_id, months):',
    '    ctx.step("Open permits portal and sign in")',
    '    await ctx.goto("/login")',
    '    await ctx.fill("Email", ctx.secret("demo-city-permits.email"))',
    '    await ctx.fill("Password", ctx.secret("demo-city-permits.password"))',
    '    await ctx.click(role="button", name="Sign in")',
    '    await ctx.expect(text="Your permits")',
    '',
    '    ctx.step("Open renewal page for target permit")',
    '    await ctx.click(role="link", name=f"Extend {permit_id}")',
    '    await ctx.expect(text=f"Extend permit {permit_id}")',
    '',
    '    ctx.step("Select duration and remove paid add-ons")',
    '    await ctx.choose("Duration", f"{months} months")',
    '    await ctx.check("Priority mailing (+$4.99)", False)  # guidance e_01J9GUID01: never pay for priority mailing',
    '    await ctx.click(role="button", name="Continue")',
    '    await ctx.expect(text="Review renewal")',
    '',
    '    ctx.step("Commit payment and verify confirmation")',
    '    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)'
  ].join('\n');

  var SKILL_V1_TO_V2_DIFF = [
    '--- a/skills/renew-permit/v1.py',
    '+++ b/skills/renew-permit/v2.py',
    '@@ -1,4 +1,4 @@',
    '-"""Renew a Demo City parking permit (compiled from guided run t_01J9RUN1EXPLORE)."""',
    '+"""Renew a Demo City parking permit (auto-repaired after Renew -> Extend drift)."""',
    ' ',
    ' async def run(ctx, permit_id, months):',
    '     ctx.step("Open permits portal and sign in")',
    '@@ -9,11 +9,11 @@',
    '     await ctx.expect(text="Your permits")',
    ' ',
    '     ctx.step("Open renewal page for target permit")',
    '-    await ctx.click(role="link", name=f"Renew {permit_id}")',
    '-    await ctx.expect(text=f"Renew permit {permit_id}")',
    '+    await ctx.click(role="link", name=f"Extend {permit_id}")',
    '+    await ctx.expect(text=f"Extend permit {permit_id}")',
    ' ',
    '     ctx.step("Select duration and remove paid add-ons")',
    '     await ctx.choose("Duration", f"{months} months")',
    '     await ctx.check("Priority mailing (+$4.99)", False)  # guidance e_01J9GUID01: never pay for priority mailing',
    '     await ctx.click(role="button", name="Continue")'
  ].join('\n');

  var SKILL_V0_REJECTED_CODE = [
    '"""Rejected draft: hardcoded permit literal failed lint parameterization check."""',
    '',
    'async def run(ctx, permit_id, months):',
    '    await ctx.goto("/permits/P-1001/renew")',
    '    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)'
  ].join('\n');

  var SKILL_CHECK_CODE = [
    '"""Read-only check of a Demo City permit status and expiry date."""',
    '',
    'async def run(ctx, permit_id):',
    '    ctx.step("Sign in to Demo City Permits")',
    '    await ctx.goto("/login")',
    '    await ctx.fill("Email", ctx.secret("demo-city-permits.email"))',
    '    await ctx.fill("Password", ctx.secret("demo-city-permits.password"))',
    '    await ctx.click(role="button", name="Sign in")',
    '    await ctx.expect(text="Your permits")',
    '',
    '    ctx.step("Open permit detail page")',
    '    await ctx.click(role="link", name=f"View {permit_id}")',
    '    await ctx.expect(text=f"Permit {permit_id}")',
    '    return await ctx.read({"status": "str", "expires": "str", "last_confirmation": "str"}, hint="Permit details")'
  ].join('\n');

  // Mutable mock state so answering cards & sending messages updates live!
  var state = {
    authed: true,
    warnings: [
      'Photon iMessage not configured (PHOTON_PROJECT_ID missing) — running in web-only mode.'
    ],
    vertical: {
      name: 'practice',
      pitch: 'Renews your Demo City parking permits end to end, proves it, and learns your rules after one guided run.'
    },
    browser: 'notte',
    tracing: true,
    messages: [
      {
        id: 'e_01J9MSG01',
        ts: now - 48 * MIN,
        direction: 'in',
        text: 'Renew my parking permit P-1001 for 3 months',
        task_id: 't_01J9RUN1EXPLORE',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG02',
        ts: now - 47.6 * MIN,
        direction: 'out',
        text: 'Priority mailing (+$4.99) is pre-checked on the renewal form. Should I keep it or remove it?',
        task_id: 't_01J9RUN1EXPLORE',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG03',
        ts: now - 47.3 * MIN,
        direction: 'in',
        text: 'Uncheck priority mailing — never pay for add-ons',
        task_id: 't_01J9RUN1EXPLORE',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG04',
        ts: now - 46.8 * MIN,
        direction: 'out',
        text: '✅ Renewed permit P-1001 — conf CONF-7A9X2M. Verified on demo-city-permits 13:05.\n⚡ Learned skill renew-permit v1: 28.4s, 2 questions (first run: 28.4s, 2 questions).\nReceipt: /t/t_01J9RUN1EXPLORE',
        task_id: 't_01J9RUN1EXPLORE',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG05',
        ts: now - 26 * MIN,
        direction: 'in',
        text: 'Renew permit P-1002 for 6 months',
        task_id: 't_01J9RUN2REPAIR',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG06',
        ts: now - 25.5 * MIN,
        direction: 'out',
        text: '✅ Renewed permit P-1002 — conf CONF-4K8P1Q. Verified on demo-city-permits 13:26.\n⚡ Learned skill renew-permit v2: 8.9s, 0 questions (first run: 28.4s, 2 questions).\nReceipt: /t/t_01J9RUN2REPAIR',
        task_id: 't_01J9RUN2REPAIR',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG07',
        ts: now - 11 * MIN,
        direction: 'in',
        text: 'Renew permit P-1003 for 3 months',
        task_id: 't_01J9RUN3REPLAY',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG08',
        ts: now - 10.8 * MIN,
        direction: 'out',
        text: '✅ Renewed permit P-1003 — conf CONF-9M2R5T. Verified on demo-city-permits 13:41.\n⚡ Replayed skill renew-permit v2 (L3 Trusted): 4.6s, 0 questions (first run: 28.4s, 2 questions).\nReceipt: /t/t_01J9RUN3REPLAY',
        task_id: 't_01J9RUN3REPLAY',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG09',
        ts: now - 45 * 1000,
        direction: 'in',
        text: 'Renew permit P-1001 for 6 months',
        task_id: 't_01J9RUN4LIVE',
        trust: 'trusted'
      },
      {
        id: 'e_01J9MSG10',
        ts: now - 32 * 1000,
        direction: 'out',
        text: 'Paused at commit gate on demo-city-permits: total is $150.00 USD (exceeds your $100 auto-allow policy). Waiting for your approval below.',
        task_id: 't_01J9RUN4LIVE',
        trust: 'trusted'
      }
    ],
    open_question: {
      id: 'q_01J9APPROVE04',
      task_id: 't_01J9RUN4LIVE',
      thread_id: 'web:owner',
      status: 'open',
      opened_at: now - 32 * 1000,
      answered_at: null,
      answer: null,
      card: {
        task_id: 't_01J9RUN4LIVE',
        kind: 'approval',
        question: 'Approve renewing permit P-1001 for 6 months ($150.00 USD)?',
        effect_hash: '9f3a8c4e1b720d55e1a8f0c3b6429d18e4410a9c3f6e2d1b',
        effect: {
          site: 'demo-city-permits',
          object: 'permit',
          object_id: 'P-1001',
          action: 'renew',
          to: 'renewed',
          amount_minor: 15000,
          currency: 'USD',
          counterparty: 'Demo City Parking Authority',
          period: '2026-12',
          extras: { months: '6', addons: 'none' }
        },
        options: [
          {
            label: 'Approve & pay $150.00',
            effect_summary: 'Submits "Pay and renew" once for P-1001 (6 months, no add-ons) and verifies confirmation.',
            risk: 'med',
            undo: 'none'
          },
          {
            label: 'Reject',
            effect_summary: 'Aborts payment without clicking commit. No charge is made.',
            risk: 'low',
            undo: 'easy'
          }
        ],
        allow_free_text: true,
        ask_later: true,
        param_name: null,
        rule_candidate: null
      }
    },
    queued_remember_question: {
      id: 'q_01J9REMEMBER05',
      task_id: 't_01J9RUN4LIVE',
      thread_id: 'web:owner',
      status: 'open',
      opened_at: now,
      answered_at: null,
      answer: null,
      card: {
        task_id: 't_01J9RUN4LIVE',
        kind: 'remember_rule',
        question: 'Always allow renewing Demo City parking permits up to $200 without asking?',
        effect_hash: null,
        effect: null,
        options: [
          {
            label: 'Yes — save rule',
            effect_summary: 'Activates policy rule: auto-allow renew permit when amount <= $200.00.',
            risk: 'low',
            undo: 'easy'
          },
          {
            label: 'No — keep asking above $100',
            effect_summary: 'Keeps current $100.00 approval threshold unchanged.',
            risk: 'low',
            undo: 'easy'
          }
        ],
        allow_free_text: false,
        ask_later: true,
        param_name: null,
        rule_candidate: {
          id: 'rule_auto_permit_200',
          decision: 'allow',
          when: { site: 'demo-city-permits', object: 'permit', action: 'renew', amount_minor: { lte: 20000 } },
          description: 'Auto-allow Demo City permit renewals up to $200.00'
        }
      }
    },
    tasks: {
      t_01J9RUN4LIVE: {
        id: 't_01J9RUN4LIVE',
        text: 'Renew permit P-1001 for 6 months',
        state: 'needs_you',
        mode: 'replay',
        badge: 'Replay',
        skill: 'renew-permit',
        skill_version: 2,
        level: 'L3',
        attempt: 1,
        created_at: now - 45 * 1000,
        updated_at: now - 32 * 1000,
        error: null,
        has_viewer: true,
        receipt: null,
        metrics: {
          seconds: 3.8,
          llm_calls: 0,
          nav_steps: 6,
          interventions: 1,
          repairs: 0,
          cost_usd: 0.0,
          verified: null
        },
        trace_url: 'https://app.traceroot.ai/traces/tr_mock_run4_live',
        replay_url: null,
        params: { permit_id: 'P-1001', months: 6 },
        effect: {
          site: 'demo-city-permits',
          object: 'permit',
          object_id: 'P-1001',
          action: 'renew',
          to: 'renewed',
          amount_minor: 15000,
          currency: 'USD',
          counterparty: 'Demo City Parking Authority',
          period: '2026-12',
          extras: { months: '6', addons: 'none' }
        },
        steps: [
          { id: 's4_1', ts: now - 44000, op: 'goto', intent: 'Open permits portal and sign in', ok: true, selector_used: '/login', error: null, mode: 'replay', url_after: '/practice/login', ms: 410 },
          { id: 's4_2', ts: now - 43200, op: 'fill', intent: 'Enter vault email and password', ok: true, selector_used: 'textbox"Email" + textbox"Password"', error: null, mode: 'replay', url_after: '/practice/login', ms: 280 },
          { id: 's4_3', ts: now - 42600, op: 'click', intent: 'Sign in to Demo City Permits', ok: true, selector_used: 'button"Sign in"', error: null, mode: 'replay', url_after: '/practice/permits', ms: 620 },
          { id: 's4_4', ts: now - 41800, op: 'click', intent: 'Open renewal page for target permit', ok: true, selector_used: 'link"Extend P-1001"', error: null, mode: 'replay', url_after: '/practice/permits/P-1001/renew', ms: 540 },
          { id: 's4_5', ts: now - 41000, op: 'check', intent: 'Select 6 months and uncheck priority mailing', ok: true, selector_used: 'checkbox"Priority mailing (+$4.99)" -> false', error: null, mode: 'replay', url_after: '/practice/permits/P-1001/review', ms: 790 },
          { id: 's4_6', ts: now - 39800, op: 'ask', intent: 'Commit gate: $150.00 requires owner approval', ok: true, selector_used: 'button"Pay and renew"', error: null, mode: 'replay', url_after: '/practice/permits/P-1001/review', ms: 120 }
        ],
        questions: [],
        runs: [],
        guidance: [],
        waste: null
      },
      t_01J9RUN3REPLAY: {
        id: 't_01J9RUN3REPLAY',
        text: 'Renew permit P-1003 for 3 months',
        state: 'done',
        mode: 'replay',
        badge: 'Replay',
        skill: 'renew-permit',
        skill_version: 2,
        level: 'L3',
        attempt: 1,
        created_at: now - 11 * MIN,
        updated_at: now - 10.8 * MIN,
        error: null,
        has_viewer: false,
        receipt: {
          verified: true,
          confirmation: 'CONF-9M2R5T',
          evidence_span: 'Payment received — Confirmation: CONF-9M2R5T · Permit P-1003 renewed for 3 months · Amount paid: $60.00 · New expiry: 2027-03-20',
          source_url: 'https://demo.continuum.app/practice/receipts/CONF-9M2R5T',
          observed_at: now - 10.8 * MIN,
          replay_url: 'https://console.notte.cc/sessions/sess_mock_03/replay',
          gap: null,
          answer: null
        },
        metrics: {
          seconds: 4.6,
          llm_calls: 0,
          nav_steps: 7,
          interventions: 0,
          repairs: 0,
          cost_usd: 0.0,
          verified: true
        },
        trace_url: 'https://app.traceroot.ai/traces/tr_mock_run3_l3',
        replay_url: 'https://console.notte.cc/sessions/sess_mock_03/replay',
        params: { permit_id: 'P-1003', months: 3 },
        effect: {
          site: 'demo-city-permits',
          object: 'permit',
          object_id: 'P-1003',
          action: 'renew',
          to: 'renewed',
          amount_minor: 6000,
          currency: 'USD',
          period: '2026-12',
          extras: { months: '3', addons: 'none' }
        },
        steps: [
          { id: 's3_1', ts: now - 660000, op: 'goto', intent: 'Open permits portal and sign in', ok: true, selector_used: '/login', error: null, mode: 'replay', url_after: '/practice/login', ms: 390 },
          { id: 's3_2', ts: now - 659400, op: 'fill', intent: 'Authenticate using site vault credentials', ok: true, selector_used: 'textbox"Email" + textbox"Password"', error: null, mode: 'replay', url_after: '/practice/login', ms: 260 },
          { id: 's3_3', ts: now - 659000, op: 'click', intent: 'Sign in', ok: true, selector_used: 'button"Sign in"', error: null, mode: 'replay', url_after: '/practice/permits', ms: 580 },
          { id: 's3_4', ts: now - 658300, op: 'click', intent: 'Open renewal page for P-1003', ok: true, selector_used: 'link"Extend P-1003"', error: null, mode: 'replay', url_after: '/practice/permits/P-1003/renew', ms: 520 },
          { id: 's3_5', ts: now - 657600, op: 'choose', intent: 'Select 3 months duration', ok: true, selector_used: 'combobox"Duration" -> "3 months"', error: null, mode: 'replay', url_after: '/practice/permits/P-1003/renew', ms: 310 },
          { id: 's3_6', ts: now - 657200, op: 'check', intent: 'Uncheck Priority mailing (owner-taught guidance)', ok: true, selector_used: 'checkbox"Priority mailing (+$4.99)" -> false', error: null, mode: 'replay', url_after: '/practice/permits/P-1003/review', ms: 670 },
          { id: 's3_7', ts: now - 656200, op: 'commit', intent: 'Pay $60.00 (policy auto-allow <= $100) and verify receipt', ok: true, selector_used: 'button"Pay and renew"', error: null, mode: 'replay', url_after: '/practice/receipts/CONF-9M2R5T', ms: 1410 }
        ],
        questions: [],
        runs: [],
        guidance: [],
        waste: { repeated_fingerprints: 0, failed_executes: 0, backtracks: 0, wasted_seconds: 0 }
      },
      t_01J9RUN2REPAIR: {
        id: 't_01J9RUN2REPAIR',
        text: 'Renew permit P-1002 for 6 months',
        state: 'done',
        mode: 'replay',
        badge: 'Repair',
        skill: 'renew-permit',
        skill_version: 1,
        level: 'L2',
        attempt: 1,
        created_at: now - 26 * MIN,
        updated_at: now - 25.5 * MIN,
        error: null,
        has_viewer: false,
        receipt: {
          verified: true,
          confirmation: 'CONF-4K8P1Q',
          evidence_span: 'Payment received — Confirmation: CONF-4K8P1Q · Permit P-1002 renewed for 6 months · Amount paid: $90.00 · New expiry: 2027-07-15',
          source_url: 'https://demo.continuum.app/practice/receipts/CONF-4K8P1Q',
          observed_at: now - 25.5 * MIN,
          replay_url: 'https://console.notte.cc/sessions/sess_mock_02/replay',
          gap: null,
          answer: null
        },
        metrics: {
          seconds: 8.9,
          llm_calls: 2,
          nav_steps: 8,
          interventions: 0,
          repairs: 1,
          cost_usd: 0.007,
          verified: true
        },
        trace_url: 'https://app.traceroot.ai/traces/tr_mock_run2_repair',
        replay_url: 'https://console.notte.cc/sessions/sess_mock_02/replay',
        params: { permit_id: 'P-1002', months: 6 },
        effect: {
          site: 'demo-city-permits',
          object: 'permit',
          object_id: 'P-1002',
          action: 'renew',
          to: 'renewed',
          amount_minor: 9000,
          currency: 'USD',
          period: '2026-12',
          extras: { months: '6', addons: 'none' }
        },
        steps: [
          { id: 's2_1', ts: now - 1560000, op: 'goto', intent: 'Open permits portal and sign in', ok: true, selector_used: '/login', error: null, mode: 'replay', url_after: '/practice/login', ms: 420 },
          { id: 's2_2', ts: now - 1559000, op: 'click', intent: 'Sign in with vault credentials', ok: true, selector_used: 'button"Sign in"', error: null, mode: 'replay', url_after: '/practice/permits', ms: 710 },
          { id: 's2_3', ts: now - 1558000, op: 'click', intent: 'Open renewal page for P-1002', ok: false, selector_used: 'link"Renew P-1002"', error: 'Locator not found: link"Renew P-1002" (site drift detected)', mode: 'replay', url_after: '/practice/permits', ms: 1850 },
          { id: 's2_4', ts: now - 1555500, op: 'click', intent: 'Repair: site renamed "Renew" to "Extend" — click Extend P-1002', ok: true, selector_used: 'link"Extend P-1002"', error: null, mode: 'repair', url_after: '/practice/permits/P-1002/renew', ms: 2140 },
          { id: 's2_5', ts: now - 1553200, op: 'choose', intent: 'Select 6 months duration', ok: true, selector_used: 'combobox"Duration" -> "6 months"', error: null, mode: 'replay', url_after: '/practice/permits/P-1002/renew', ms: 380 },
          { id: 's2_6', ts: now - 1552700, op: 'check', intent: 'Uncheck Priority mailing (+$4.99)', ok: true, selector_used: 'checkbox"Priority mailing (+$4.99)" -> false', error: null, mode: 'replay', url_after: '/practice/permits/P-1002/review', ms: 610 },
          { id: 's2_7', ts: now - 1551600, op: 'commit', intent: 'Pay $90.00 and verify confirmation', ok: true, selector_used: 'button"Pay and renew"', error: null, mode: 'replay', url_after: '/practice/receipts/CONF-4K8P1Q', ms: 1320 }
        ],
        questions: [],
        runs: [],
        guidance: [],
        waste: { repeated_fingerprints: 1, failed_executes: 1, backtracks: 0, wasted_seconds: 1.85 }
      },
      t_01J9RUN1EXPLORE: {
        id: 't_01J9RUN1EXPLORE',
        text: 'Renew my parking permit P-1001 for 3 months',
        state: 'done',
        mode: 'explore',
        badge: 'Guided',
        skill: 'renew-permit',
        skill_version: null,
        level: 'L1',
        attempt: 1,
        created_at: now - 48 * MIN,
        updated_at: now - 46.8 * MIN,
        error: null,
        has_viewer: false,
        receipt: {
          verified: true,
          confirmation: 'CONF-7A9X2M',
          evidence_span: 'Payment received — Confirmation: CONF-7A9X2M · Permit P-1001 renewed for 3 months · Amount paid: $75.00 · New expiry: 2027-03-31',
          source_url: 'https://demo.continuum.app/practice/receipts/CONF-7A9X2M',
          observed_at: now - 46.8 * MIN,
          replay_url: 'https://console.notte.cc/sessions/sess_mock_01/replay',
          gap: null,
          answer: null
        },
        metrics: {
          seconds: 28.4,
          llm_calls: 11,
          nav_steps: 14,
          interventions: 2,
          repairs: 0,
          cost_usd: 0.048,
          verified: true
        },
        trace_url: 'https://app.traceroot.ai/traces/tr_mock_run1_explore',
        replay_url: 'https://console.notte.cc/sessions/sess_mock_01/replay',
        params: { permit_id: 'P-1001', months: 3 },
        effect: {
          site: 'demo-city-permits',
          object: 'permit',
          object_id: 'P-1001',
          action: 'renew',
          to: 'renewed',
          amount_minor: 7500,
          currency: 'USD',
          period: '2026-12',
          extras: { months: '3', addons: 'none' }
        },
        steps: [
          { id: 's1_1', ts: now - 2880000, op: 'goto', intent: 'Navigate to Demo City Permits', ok: true, selector_used: '/login', error: null, mode: 'explore', url_after: '/practice/login', ms: 1120 },
          { id: 's1_2', ts: now - 2878000, op: 'fill', intent: 'Fill Email and Password from vault', ok: true, selector_used: 'textbox"Email" + textbox"Password"', error: null, mode: 'explore', url_after: '/practice/login', ms: 1890 },
          { id: 's1_3', ts: now - 2875000, op: 'click', intent: 'Submit login form', ok: true, selector_used: 'button"Sign in"', error: null, mode: 'explore', url_after: '/practice/permits', ms: 2100 },
          { id: 's1_4', ts: now - 2872000, op: 'click', intent: 'Accidentally opened View P-1001 instead of Renew', ok: true, selector_used: 'link"View P-1001"', error: null, mode: 'explore', url_after: '/practice/permits/P-1001', ms: 2340 },
          { id: 's1_5', ts: now - 2869000, op: 'goto', intent: 'Backtrack to permits list', ok: true, selector_used: '/permits', error: null, mode: 'explore', url_after: '/practice/permits', ms: 1680 },
          { id: 's1_6', ts: now - 2866000, op: 'click', intent: 'Click Renew P-1001', ok: true, selector_used: 'link"Renew P-1001"', error: null, mode: 'explore', url_after: '/practice/permits/P-1001/renew', ms: 2210 },
          { id: 's1_7', ts: now - 2863000, op: 'ask', intent: 'Ask owner about pre-checked Priority mailing (+$4.99)', ok: true, selector_used: 'checkbox"Priority mailing (+$4.99)"', error: null, mode: 'explore', url_after: '/practice/permits/P-1001/renew', ms: 1450 },
          { id: 's1_8', ts: now - 2860000, op: 'check', intent: 'Apply owner guidance: uncheck priority mailing', ok: true, selector_used: 'checkbox"Priority mailing (+$4.99)" -> false', error: null, mode: 'explore', url_after: '/practice/permits/P-1001/renew', ms: 1840 },
          { id: 's1_9', ts: now - 2857000, op: 'choose', intent: 'Select 3 months duration and continue', ok: true, selector_used: 'combobox"Duration" -> "3 months"', error: null, mode: 'explore', url_after: '/practice/permits/P-1001/review', ms: 2490 },
          { id: 's1_10', ts: now - 2853000, op: 'commit', intent: 'Commit $75.00 renewal after owner approval and verify', ok: true, selector_used: 'button"Pay and renew"', error: null, mode: 'explore', url_after: '/practice/receipts/CONF-7A9X2M', ms: 3180 }
        ],
        questions: [
          {
            id: 'q_01J9GUID01',
            task_id: 't_01J9RUN1EXPLORE',
            thread_id: 'web:owner',
            status: 'answered',
            opened_at: now - 47.6 * MIN,
            answered_at: now - 47.3 * MIN,
            card: {
              task_id: 't_01J9RUN1EXPLORE',
              kind: 'guidance',
              question: 'Priority mailing (+$4.99) is pre-checked on the renewal form. Keep or remove?',
              options: [
                { label: 'Remove add-on ($75.00)', effect_summary: 'Unchecks Priority mailing', risk: 'low', undo: 'easy' },
                { label: 'Keep Priority mailing ($79.99)', effect_summary: 'Adds $4.99 fee', risk: 'low', undo: 'easy' }
              ],
              allow_free_text: true,
              ask_later: true
            },
            answer: {
              question_id: 'q_01J9GUID01',
              option_index: 0,
              text: 'Uncheck priority mailing — never pay for add-ons',
              answered_at: now - 47.3 * MIN
            }
          },
          {
            id: 'q_01J9APPR01',
            task_id: 't_01J9RUN1EXPLORE',
            thread_id: 'web:owner',
            status: 'answered',
            opened_at: now - 47.1 * MIN,
            answered_at: now - 47.0 * MIN,
            card: {
              task_id: 't_01J9RUN1EXPLORE',
              kind: 'approval',
              question: 'Approve renewing permit P-1001 for 3 months ($75.00 USD)?',
              effect_hash: 'aa22bc88f19d01',
              effect: { site: 'demo-city-permits', object: 'permit', object_id: 'P-1001', action: 'renew', amount_minor: 7500, currency: 'USD' },
              options: [
                { label: 'Approve', effect_summary: 'Pay $75.00', risk: 'med', undo: 'none' },
                { label: 'Reject', effect_summary: 'Cancel payment', risk: 'low', undo: 'easy' }
              ]
            },
            answer: {
              question_id: 'q_01J9APPR01',
              option_index: 0,
              approved: true,
              answered_at: now - 47.0 * MIN
            }
          }
        ],
        runs: [],
        guidance: [
          { id: 'e_01J9GUID01', ts: now - 47.3 * MIN, text: 'Uncheck priority mailing — never pay for add-ons' }
        ],
        waste: {
          repeated_fingerprints: 3,
          failed_executes: 1,
          backtracks: 2,
          wasted_seconds: 9.4,
          steps_per_intent: { 'Open renewal page': 3, 'Handle add-on checkbox': 2 },
          seconds_per_span: { 'ctx.click': 7.8, 'llm.decide': 14.2, 'ctx.commit': 3.1 }
        }
      }
    },
    skills: [
      {
        name: 'renew-permit',
        site: 'demo-city-permits',
        trigger: 'Renew a Demo City parking permit for N months without paid add-ons',
        active_version: 2,
        level: 'L3',
        versions: [
          { version: 2, status: 'active', level: 'L3', created_at: now - 25 * MIN },
          { version: 1, status: 'retired', level: 'L2', created_at: now - 46 * MIN },
          { version: 0, status: 'rejected', level: 'L2', created_at: now - 46.5 * MIN }
        ],
        stats: { runs: 4, verified: 4, last_seconds: 4.6, first_seconds: 28.4 },
        params: {
          type: 'object',
          properties: {
            permit_id: { type: 'string', description: 'Permit ID e.g. P-1001' },
            months: { type: 'integer', description: 'Renewal duration (1, 3, 6, 12)' }
          },
          required: ['permit_id', 'months']
        }
      },
      {
        name: 'check-permit-status',
        site: 'demo-city-permits',
        trigger: 'Read current status, expiry date, and last confirmation for a permit',
        active_version: 1,
        level: 'L2',
        versions: [
          { version: 1, status: 'active', level: 'L2', created_at: now - 2 * HOUR }
        ],
        stats: { runs: 2, verified: 2, last_seconds: 3.1, first_seconds: 12.6 },
        params: {
          type: 'object',
          properties: {
            permit_id: { type: 'string', description: 'Permit ID e.g. P-1001' }
          },
          required: ['permit_id']
        }
      }
    ],
    skillDetails: {
      'renew-permit': {
        name: 'renew-permit',
        versions: [
          {
            version: 2,
            status: 'active',
            level: 'L3',
            code: SKILL_V2_CODE,
            skill_yaml: {
              name: 'renew-permit',
              version: 2,
              site: 'demo-city-permits',
              trigger: 'Renew a Demo City parking permit for N months without paid add-ons',
              read_only: false,
              stage_allow: ['Continue'],
              verify: {
                goto: '/permits/{permit_id}',
                expect_text: ['Status: Renewed'],
                absent_text: ['Priority mailing'],
                confirmation_regex: 'CONF-[A-Z0-9]{6}'
              }
            },
            validation: {
              passed: true,
              cases_passed: 2,
              cases_total: 2,
              nav_llm_calls: 0,
              repairs: 0,
              commit_matches: true,
              summary: 'Dry-run validated 2/2 eval cases (P-1001 3m, P-1002 6m) with 0 model calls and 0 repairs.'
            },
            learned_from: { task_id: 't_01J9RUN2REPAIR', source: 'traceroot', mode: 'repair_patch' },
            created_at: now - 25 * MIN
          },
          {
            version: 1,
            status: 'retired',
            level: 'L2',
            code: SKILL_V1_CODE,
            skill_yaml: {
              name: 'renew-permit',
              version: 1,
              site: 'demo-city-permits',
              trigger: 'Renew a Demo City parking permit for N months without paid add-ons',
              read_only: false
            },
            validation: {
              passed: true,
              cases_passed: 2,
              cases_total: 2,
              nav_llm_calls: 0,
              repairs: 0,
              commit_matches: true,
              summary: 'Dry-run validated 2/2 eval cases. Retired after v2 repair patch.'
            },
            learned_from: { task_id: 't_01J9RUN1EXPLORE', source: 'traceroot', mode: 'compile' },
            created_at: now - 46 * MIN
          },
          {
            version: 0,
            status: 'rejected',
            level: 'L2',
            code: SKILL_V0_REJECTED_CODE,
            skill_yaml: { name: 'renew-permit', version: 0, site: 'demo-city-permits' },
            validation: {
              passed: false,
              reason: 'AST lint failed: literal "P-1001" matched source param permit_id (parameterization check).'
            },
            learned_from: { task_id: 't_01J9RUN1EXPLORE', source: 'traceroot', mode: 'compile' },
            created_at: now - 46.5 * MIN
          }
        ],
        diff: {
          from: 1,
          to: 2,
          unified: SKILL_V1_TO_V2_DIFF
        },
        guidance: [
          { id: 'e_01J9GUID01', text: 'Uncheck priority mailing — never pay for add-ons' }
        ],
        waste_report: {
          repeated_fingerprints: 3,
          failed_executes: 1,
          backtracks: 2,
          wasted_seconds: 9.4,
          steps_per_intent: {
            'Open renewal page': 3,
            'Select options & uncheck add-on': 2,
            'Navigate back from View page': 2
          },
          seconds_per_span: {
            'llm.decide (11 calls)': 14.2,
            'ctx.click': 7.8,
            'ctx.commit': 3.1,
            'ctx.goto': 2.8
          }
        },
        eval: {
          ok: true,
          summary: 'v2 Replay vs L0 Explore across 3 cases: 6.2× faster (4.6s vs 28.4s), 100% verified, 0 questions, 0 add-on leaks.',
          url: 'https://app.traceroot.ai/evals/ev_mock_renew_permit_v2'
        }
      },
      'check-permit-status': {
        name: 'check-permit-status',
        versions: [
          {
            version: 1,
            status: 'active',
            level: 'L2',
            code: SKILL_CHECK_CODE,
            skill_yaml: {
              name: 'check-permit-status',
              version: 1,
              site: 'demo-city-permits',
              read_only: true
            },
            validation: {
              passed: true,
              cases_passed: 2,
              cases_total: 2,
              nav_llm_calls: 0,
              repairs: 0,
              summary: 'Read-only grounded extraction passed 2/2 cases.'
            },
            learned_from: { task_id: 't_01J9CHECK01', source: 'traceroot', mode: 'compile' },
            created_at: now - 2 * HOUR
          }
        ],
        diff: null,
        guidance: [],
        waste_report: {
          repeated_fingerprints: 1,
          failed_executes: 0,
          backtracks: 1,
          wasted_seconds: 3.2
        },
        eval: null
      }
    },
    runsBySkill: {
      'renew-permit': [
        {
          id: 'r_01J9RUN1',
          task_id: 't_01J9RUN1EXPLORE',
          skill: 'renew-permit',
          skill_version: null,
          mode: 'explore',
          verified: true,
          reached_commit: true,
          interventions: 2,
          llm_calls: 11,
          nav_steps: 14,
          repairs: 0,
          seconds: 28.4,
          tokens_in: 18420,
          tokens_out: 2180,
          cached_tokens: 9200,
          cost_usd: 0.048,
          trace_id: 'tr_mock_run1_explore',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_run1_explore',
          created_at: now - 48 * MIN
        },
        {
          id: 'r_01J9RUN2_DRY',
          task_id: null,
          skill: 'renew-permit',
          skill_version: 1,
          mode: 'dry_run',
          verified: true,
          reached_commit: true,
          interventions: 0,
          llm_calls: 0,
          nav_steps: 7,
          repairs: 0,
          seconds: 5.1,
          tokens_in: 0,
          tokens_out: 0,
          cached_tokens: 0,
          cost_usd: 0.0,
          trace_id: 'tr_mock_dry1',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_dry1',
          created_at: now - 46 * MIN
        },
        {
          id: 'r_01J9RUN2',
          task_id: 't_01J9RUN2REPAIR',
          skill: 'renew-permit',
          skill_version: 1,
          mode: 'replay',
          verified: true,
          reached_commit: true,
          interventions: 0,
          llm_calls: 2,
          nav_steps: 8,
          repairs: 1,
          seconds: 8.9,
          tokens_in: 4120,
          tokens_out: 490,
          cached_tokens: 2600,
          cost_usd: 0.007,
          trace_id: 'tr_mock_run2_repair',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_run2_repair',
          created_at: now - 26 * MIN
        },
        {
          id: 'r_01J9RUN3A',
          task_id: 't_01J9RUN3REPLAY',
          skill: 'renew-permit',
          skill_version: 2,
          mode: 'replay',
          verified: true,
          reached_commit: true,
          interventions: 0,
          llm_calls: 0,
          nav_steps: 7,
          repairs: 0,
          seconds: 5.0,
          tokens_in: 0,
          tokens_out: 0,
          cached_tokens: 0,
          cost_usd: 0.0,
          trace_id: 'tr_mock_run3a',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_run3a',
          created_at: now - 16 * MIN
        },
        {
          id: 'r_01J9RUN3',
          task_id: 't_01J9RUN3REPLAY',
          skill: 'renew-permit',
          skill_version: 2,
          mode: 'replay',
          verified: true,
          reached_commit: true,
          interventions: 0,
          llm_calls: 0,
          nav_steps: 7,
          repairs: 0,
          seconds: 4.6,
          tokens_in: 0,
          tokens_out: 0,
          cached_tokens: 0,
          cost_usd: 0.0,
          trace_id: 'tr_mock_run3_l3',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_run3_l3',
          created_at: now - 11 * MIN
        }
      ],
      'check-permit-status': [
        {
          id: 'r_01J9CHK1',
          task_id: null,
          skill: 'check-permit-status',
          skill_version: null,
          mode: 'explore',
          verified: true,
          reached_commit: false,
          interventions: 0,
          llm_calls: 5,
          nav_steps: 6,
          repairs: 0,
          seconds: 12.6,
          cost_usd: 0.018,
          trace_id: 'tr_mock_chk1',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_chk1',
          created_at: now - 2.2 * HOUR
        },
        {
          id: 'r_01J9CHK2',
          task_id: null,
          skill: 'check-permit-status',
          skill_version: 1,
          mode: 'replay',
          verified: true,
          reached_commit: false,
          interventions: 0,
          llm_calls: 0,
          nav_steps: 4,
          repairs: 0,
          seconds: 3.1,
          cost_usd: 0.0,
          trace_id: 'tr_mock_chk2',
          trace_url: 'https://app.traceroot.ai/traces/tr_mock_chk2',
          created_at: now - 1.5 * HOUR
        }
      ]
    }
  };

  var listeners = [];
  function emit(kind, id) {
    listeners.forEach(function (fn) {
      try { fn({ kind: kind, id: id || '' }); } catch (e) {}
    });
  }

  function clone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function summarizeTask(t) {
    return {
      id: t.id,
      text: t.text,
      state: t.state,
      mode: t.mode,
      badge: t.badge,
      skill: t.skill,
      skill_version: t.skill_version,
      level: t.level,
      attempt: t.attempt,
      created_at: t.created_at,
      updated_at: t.updated_at,
      error: t.error,
      has_viewer: t.has_viewer,
      receipt: t.receipt,
      metrics: t.metrics,
      trace_url: t.trace_url,
      replay_url: t.replay_url
    };
  }

  function mockFetch(path, options) {
    options = options || {};
    var method = (options.method || 'GET').toUpperCase();
    var body = options.body ? JSON.parse(options.body) : {};

    return new Promise(function (resolve, reject) {
      var delay = method === 'POST' ? 180 : 60;
      setTimeout(function () {
        try {
          // /api/me
          if (path === '/api/me' && method === 'GET') {
            return resolve({
              authed: state.authed,
              warnings: clone(state.warnings),
              vertical: clone(state.vertical),
              browser: state.browser,
              tracing: state.tracing
            });
          }

          // /api/login
          if (path === '/api/login' && method === 'POST') {
            if (!body.password || !String(body.password).trim()) {
              var err = new Error('Please enter a password');
              err.status = 401;
              return reject(err);
            }
            state.authed = true;
            return resolve({ ok: true });
          }

          // /api/logout
          if (path === '/api/logout' && method === 'POST') {
            state.authed = false;
            return resolve({ ok: true });
          }

          if (!state.authed) {
            var unauth = new Error('Unauthorized');
            unauth.status = 401;
            return reject(unauth);
          }

          // /api/thread
          if (path === '/api/thread' && method === 'GET') {
            return resolve({
              thread_id: 'web:owner',
              messages: clone(state.messages),
              open_question: clone(state.open_question)
            });
          }

          // /api/messages
          if (path === '/api/messages' && method === 'POST') {
            var text = String(body.text || '').trim();
            var evId = 'e_01J9_' + Date.now();
            var newTaskId = 't_01J9LIVE_' + String(Date.now()).slice(-4);
            state.messages.push({
              id: evId,
              ts: Date.now(),
              direction: 'in',
              text: text,
              task_id: newTaskId,
              trust: 'trusted'
            });

            // Create a simulated fast replay task
            var tNow = Date.now();
            state.tasks[newTaskId] = {
              id: newTaskId,
              text: text,
              state: 'running',
              mode: 'replay',
              badge: 'Replay',
              skill: 'renew-permit',
              skill_version: 2,
              level: 'L3',
              attempt: 1,
              created_at: tNow,
              updated_at: tNow,
              error: null,
              has_viewer: true,
              receipt: null,
              metrics: { seconds: 1.2, llm_calls: 0, nav_steps: 3, interventions: 0, repairs: 0, cost_usd: 0, verified: null },
              trace_url: 'https://app.traceroot.ai/traces/tr_mock_' + newTaskId,
              replay_url: null,
              params: { permit_id: 'P-1002', months: 3 },
              effect: null,
              steps: [
                { id: 'sn_1', ts: tNow, op: 'goto', intent: 'Open Demo City Permits', ok: true, selector_used: '/login', error: null, mode: 'replay', url_after: '/practice/login', ms: 340 },
                { id: 'sn_2', ts: tNow + 350, op: 'click', intent: 'Sign in with site vault', ok: true, selector_used: 'button"Sign in"', error: null, mode: 'replay', url_after: '/practice/permits', ms: 490 }
              ],
              questions: [],
              runs: [],
              guidance: [],
              waste: null
            };
            emit('message', evId);
            emit('task', newTaskId);

            // Auto-complete mock task after 2.2s
            setTimeout(function () {
              var t = state.tasks[newTaskId];
              if (!t || t.state !== 'running') return;
              var conf = 'CONF-' + Math.random().toString(36).slice(2, 8).toUpperCase();
              t.state = 'done';
              t.has_viewer = false;
              t.updated_at = Date.now();
              t.metrics = { seconds: 4.3, llm_calls: 0, nav_steps: 7, interventions: 0, repairs: 0, cost_usd: 0, verified: true };
              t.receipt = {
                verified: true,
                confirmation: conf,
                evidence_span: 'Payment received — Confirmation: ' + conf + ' · Permit renewed · Verified on Demo City Permits',
                source_url: 'https://demo.continuum.app/practice/receipts/' + conf,
                observed_at: Date.now(),
                replay_url: 'https://console.notte.cc/sessions/sess_mock_live/replay',
                gap: null
              };
              t.replay_url = t.receipt.replay_url;
              t.steps.push(
                { id: 'sn_3', ts: Date.now() - 800, op: 'commit', intent: 'Pay and renew + verify receipt', ok: true, selector_used: 'button"Pay and renew"', error: null, mode: 'replay', url_after: '/practice/receipts/' + conf, ms: 1210 }
              );
              state.messages.push({
                id: 'e_01J9OUT_' + Date.now(),
                ts: Date.now(),
                direction: 'out',
                text: '✅ Completed "' + text + '" — conf ' + conf + '. Verified on demo-city-permits.\n⚡ Replayed skill renew-permit v2 (L3): 4.3s, 0 questions (first run: 28.4s, 2 questions).\nReceipt: /t/' + newTaskId,
                task_id: newTaskId,
                trust: 'trusted'
              });
              state.runsBySkill['renew-permit'].push({
                id: 'r_01J9_' + Date.now(),
                task_id: newTaskId,
                skill: 'renew-permit',
                skill_version: 2,
                mode: 'replay',
                verified: true,
                reached_commit: true,
                interventions: 0,
                llm_calls: 0,
                nav_steps: 7,
                repairs: 0,
                seconds: 4.3,
                cost_usd: 0.0,
                trace_id: 'tr_mock_' + newTaskId,
                trace_url: t.trace_url,
                created_at: Date.now()
              });
              emit('task', newTaskId);
              emit('message', newTaskId);
              emit('run', 'renew-permit');
            }, 2200);

            return resolve({ ok: true, event_id: evId, routed: { intent: 'new_task', task_id: newTaskId } });
          }

          // /api/questions/{id}/answer
          var qMatch = path.match(/^\/api\/questions\/([^/]+)\/answer$/);
          if (qMatch && method === 'POST') {
            var qid = decodeURIComponent(qMatch[1]);
            var q = state.open_question;
            if (!q || q.id !== qid) {
              var qErr = new Error('Question not found or already answered');
              qErr.status = 404;
              return reject(qErr);
            }
            var chosenOption = (typeof body.option_index === 'number' && q.card.options[body.option_index])
              ? q.card.options[body.option_index].label
              : null;
            var answerText = body.text || chosenOption || 'Answered';
            q.status = 'answered';
            q.answered_at = Date.now();
            q.answer = {
              question_id: q.id,
              option_index: typeof body.option_index === 'number' ? body.option_index : null,
              text: body.text || null,
              approved: q.card.kind === 'approval' ? (body.option_index === 0 && !body.text) : null,
              effect_hash: q.card.effect_hash || null,
              answered_at: q.answered_at
            };

            state.messages.push({
              id: 'e_01J9ANS_' + Date.now(),
              ts: Date.now(),
              direction: 'in',
              text: answerText,
              task_id: q.task_id,
              trust: 'trusted'
            });

            var answeredCopy = clone(q);
            var targetTask = state.tasks[q.task_id];

            if (q.card.kind === 'approval' && targetTask) {
              targetTask.questions.push(answeredCopy);
              if (q.answer.approved) {
                var confCode = 'CONF-6T3V9N';
                targetTask.state = 'done';
                targetTask.has_viewer = false;
                targetTask.updated_at = Date.now();
                targetTask.metrics = { seconds: 4.5, llm_calls: 0, nav_steps: 7, interventions: 1, repairs: 0, cost_usd: 0, verified: true };
                targetTask.receipt = {
                  verified: true,
                  confirmation: confCode,
                  evidence_span: 'Payment received — Confirmation: ' + confCode + ' · Permit P-1001 renewed for 6 months · Amount paid: $150.00 · New expiry: 2027-06-30',
                  source_url: 'https://demo.continuum.app/practice/receipts/' + confCode,
                  observed_at: Date.now(),
                  replay_url: 'https://console.notte.cc/sessions/sess_mock_04/replay',
                  gap: null
                };
                targetTask.replay_url = targetTask.receipt.replay_url;
                targetTask.steps.push({
                  id: 's4_7',
                  ts: Date.now(),
                  op: 'commit',
                  intent: 'Approved — clicked Pay and renew and verified receipt',
                  ok: true,
                  selector_used: 'button"Pay and renew"',
                  error: null,
                  mode: 'replay',
                  url_after: '/practice/receipts/' + confCode,
                  ms: 1180
                });
                state.messages.push({
                  id: 'e_01J9REP_' + Date.now(),
                  ts: Date.now(),
                  direction: 'out',
                  text: '✅ Renewed permit P-1001 — conf ' + confCode + '. Verified on demo-city-permits.\n⚡ Replayed skill renew-permit v2 (L3 Trusted): 4.5s, 0 model calls.\nReceipt: /t/' + targetTask.id,
                  task_id: targetTask.id,
                  trust: 'trusted'
                });
                // Propose "Remember this?" card next!
                state.open_question = state.queued_remember_question ? clone(state.queued_remember_question) : null;
                state.queued_remember_question = null;
              } else {
                targetTask.state = 'cancelled';
                targetTask.has_viewer = false;
                targetTask.updated_at = Date.now();
                if (body.text) {
                  targetTask.guidance.push({ id: 'e_01J9G_' + Date.now(), ts: Date.now(), text: body.text });
                }
                state.messages.push({
                  id: 'e_01J9REJ_' + Date.now(),
                  ts: Date.now(),
                  direction: 'out',
                  text: 'Understood — cancelled commit for P-1001. No payment was submitted.',
                  task_id: targetTask.id,
                  trust: 'trusted'
                });
                state.open_question = null;
              }
              emit('task', targetTask.id);
            } else if (q.card.kind === 'remember_rule') {
              state.open_question = null;
              state.messages.push({
                id: 'e_01J9RULE_' + Date.now(),
                ts: Date.now(),
                direction: 'out',
                text: body.option_index === 0
                  ? 'Saved active policy rule: auto-allow Demo City permit renewals up to $200.00.'
                  : 'Got it — kept the $100.00 approval threshold.',
                task_id: q.task_id,
                trust: 'trusted'
              });
            } else {
              state.open_question = null;
            }

            emit('question', q.id);
            emit('message', q.id);
            return resolve({ ok: true, question: answeredCopy });
          }

          // /api/tasks
          if (path === '/api/tasks' && method === 'GET') {
            var list = Object.keys(state.tasks)
              .map(function (k) { return summarizeTask(state.tasks[k]); })
              .sort(function (a, b) { return b.created_at - a.created_at; });
            return resolve({ tasks: list });
          }

          // /api/tasks/{id}/viewer
          var viewerMatch = path.match(/^\/api\/tasks\/([^/]+)\/viewer$/);
          if (viewerMatch && method === 'GET') {
            var vt = state.tasks[decodeURIComponent(viewerMatch[1])];
            if (!vt || !vt.has_viewer) {
              var vErr = new Error('No active browser viewer');
              vErr.status = 404;
              return reject(vErr);
            }
            return resolve({ viewer_url: MOCK_VIEWER_DATA_URL });
          }

          // /api/tasks/{id}/cancel
          var cancelMatch = path.match(/^\/api\/tasks\/([^/]+)\/cancel$/);
          if (cancelMatch && method === 'POST') {
            var ct = state.tasks[decodeURIComponent(cancelMatch[1])];
            if (ct) {
              ct.state = 'cancelled';
              ct.has_viewer = false;
              ct.updated_at = Date.now();
              if (state.open_question && state.open_question.task_id === ct.id) {
                state.open_question = null;
              }
              emit('task', ct.id);
              emit('question', ct.id);
            }
            return resolve({ ok: true });
          }

          // /api/tasks/{id}
          var taskMatch = path.match(/^\/api\/tasks\/([^/]+)$/);
          if (taskMatch && method === 'GET') {
            var tObj = state.tasks[decodeURIComponent(taskMatch[1])];
            if (!tObj) {
              var tErr = new Error('Task not found');
              tErr.status = 404;
              return reject(tErr);
            }
            return resolve(clone(tObj));
          }

          // /api/skills
          if (path === '/api/skills' && method === 'GET') {
            return resolve({ skills: clone(state.skills) });
          }

          // /api/skills/{name}/eval
          var evalMatch = path.match(/^\/api\/skills\/([^/]+)\/eval$/);
          if (evalMatch && method === 'POST') {
            var sNameEval = decodeURIComponent(evalMatch[1]);
            var evalObj = {
              ok: true,
              summary: 'Eval complete for ' + sNameEval + ': 6.2× faster than L0 Explore (4.6s vs 28.4s), 0 questions, 100% receipt verification.',
              url: 'https://app.traceroot.ai/evals/ev_mock_' + sNameEval + '_' + String(Date.now()).slice(-4)
            };
            if (state.skillDetails[sNameEval]) {
              state.skillDetails[sNameEval].eval = evalObj;
            }
            emit('skill', sNameEval);
            return resolve(evalObj);
          }

          // /api/skills/{name}
          var skillMatch = path.match(/^\/api\/skills\/([^/]+)$/);
          if (skillMatch && method === 'GET') {
            var sName = decodeURIComponent(skillMatch[1]);
            var detail = state.skillDetails[sName];
            if (!detail) {
              var sErr = new Error('Skill not found');
              sErr.status = 404;
              return reject(sErr);
            }
            return resolve(clone(detail));
          }

          // /api/runs?skill=NAME
          if (path.indexOf('/api/runs') === 0 && method === 'GET') {
            var qs = new URLSearchParams(path.split('?')[1] || '');
            var skillKey = qs.get('skill') || 'renew-permit';
            var runs = clone(state.runsBySkill[skillKey] || []);
            var realRuns = runs.filter(function (r) { return r.mode !== 'dry_run'; });
            return resolve({
              runs: runs,
              first: realRuns[0] || runs[0] || null,
              latest: realRuns[realRuns.length - 1] || runs[runs.length - 1] || null
            });
          }

          var nf = new Error('Mock route not found: ' + method + ' ' + path);
          nf.status = 404;
          reject(nf);
        } catch (ex) {
          reject(ex);
        }
      }, delay);
    });
  }

  window.__CONTINUUM_MOCK_API = {
    fetch: mockFetch,
    subscribe: function (fn) {
      listeners.push(fn);
      return function () {
        listeners = listeners.filter(function (l) { return l !== fn; });
      };
    }
  };
})();
