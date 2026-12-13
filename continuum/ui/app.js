/* ==========================================================================
   Continuum Web UI — Vanilla Single-Page Application
   Consumes docs/CONTRACTS.md §6 API (or mock.js when ?mock=1).
   Zero build step, zero external JS dependencies.
   ========================================================================== */

(function () {
  'use strict';

  var IS_MOCK = Boolean(window.__CONTINUUM_MOCK && window.__CONTINUUM_MOCK_API);

  // ------------------------------------------------------------------ State
  var state = {
    booted: false,
    me: null,
    warningsDismissed: false,
    theme: getSavedTheme(), // 'auto' | 'light' | 'dark'
    sseStatus: IS_MOCK ? 'mock' : 'connecting', // 'live' | 'connecting' | 'reconnecting' | 'mock'

    // Navigation
    desktopTab: 'tasks', // 'tasks' | 'skills' | 'learning'
    mobileTab: 'chat',   // 'chat' | 'tasks' | 'skills' | 'learning'

    // Chat
    thread: { thread_id: 'web:owner', messages: [], open_question: null },
    questionCollapsedId: null,
    sendingMessage: false,
    answeringQuestion: false,

    // Tasks
    tasks: [],
    taskFilter: 'all', // 'all' | 'active' | 'done' | 'issues'
    selectedTaskId: null,
    taskDetails: {},   // id -> TaskDetail
    taskViewers: {},   // id -> viewer_url | null
    taskViewerLoading: {},

    // Skills
    skills: [],
    selectedSkillName: null,
    skillDetails: {},  // name -> SkillDetail
    selectedSkillVersion: {}, // name -> version number
    skillCodeTab: 'diff', // 'diff' | 'code' | 'yaml'
    evalRunning: {},   // name -> bool

    // Learning
    learningSkillName: null,
    runsBySkill: {},   // name -> {runs, first, latest}
    sparkMetric: 'seconds', // 'seconds' | 'llm_calls' | 'interventions' | 'nav_steps'
    showDryRuns: false
  };

  var sseSource = null;
  var sseReconnectTimer = null;
  var sseBackoffMs = 1500;
  var sseLastEventAt = 0;
  var debounceTimers = {};
  var mockUnsub = null;
  var activeViewerMountedKey = null;

  // ------------------------------------------------------------------ Icons (inline SVG)
  var ICONS = {
    logo: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 17l5-5 4 4 7-9"/><path d="M15 7h5v5"/></svg>',
    chat: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    tasks: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8"/><path d="M12 18v3"/></svg>',
    skills: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>',
    learning: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M18 9l-5 5-4-4-3 3"/></svg>',
    send: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>',
    ext: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>',
    back: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>',
    copy: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
    play: '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"/></svg>',
    sun: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41"/></svg>',
    moon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    warn: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'
  };

  // ------------------------------------------------------------------ Helpers
  function esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeHref(url) {
    if (!url) return '';
    var s = String(url).trim();
    if (/^(https?:\/\/|\/)/i.test(s)) return s;
    return '';
  }

  function safeIframeSrc(url) {
    if (!url) return '';
    var s = String(url).trim();
    if (/^(https?:\/\/|\/|data:text\/html)/i.test(s)) return s;
    return '';
  }

  function formatMoney(amountMinor, currency) {
    if (amountMinor === null || amountMinor === undefined) return '';
    var cur = (currency || 'USD').toUpperCase();
    var major = Number(amountMinor) / 100;
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: cur,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
      }).format(major);
    } catch (e) {
      return major.toFixed(2) + ' ' + cur;
    }
  }

  function formatUsd(cost) {
    if (cost === null || cost === undefined) return '—';
    var n = Number(cost);
    if (n === 0) return '$0.00';
    if (n < 0.01) return '$' + n.toFixed(4);
    return '$' + n.toFixed(3);
  }

  function formatSeconds(sec) {
    if (sec === null || sec === undefined || isNaN(Number(sec))) return '—';
    var n = Number(sec);
    if (n < 60) return n.toFixed(1) + 's';
    var m = Math.floor(n / 60);
    var r = (n % 60).toFixed(0).padStart(2, '0');
    return m + 'm ' + r + 's';
  }

  function formatTime(ms) {
    if (!ms) return '';
    var d = new Date(Number(ms));
    if (isNaN(d.getTime())) return '';
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function formatRelTime(ms) {
    if (!ms) return '';
    var diff = Math.max(0, Date.now() - Number(ms));
    if (diff < 60000) return Math.floor(diff / 1000) + 's ago';
    if (diff < 3600000) return Math.floor(diff / 60000) + 'm ago';
    if (diff < 86400000) return Math.floor(diff / 3600000) + 'h ago';
    return new Date(Number(ms)).toLocaleDateString();
  }

  function getSavedTheme() {
    try {
      var v = localStorage.getItem('continuum_theme');
      if (v === 'light' || v === 'dark') return v;
    } catch (e) {}
    return 'auto';
  }

  function cycleTheme() {
    var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    var next;
    if (state.theme === 'auto') {
      next = prefersDark ? 'light' : 'dark';
    } else if (state.theme === 'dark') {
      next = 'light';
    } else {
      next = 'dark';
    }
    state.theme = next;
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('continuum_theme', next); } catch (e) {}
    renderTopbarStatus();
  }

  function isDarkActive() {
    if (state.theme === 'dark') return true;
    if (state.theme === 'light') return false;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  }

  function showToast(msg) {
    var region = document.getElementById('toast-region');
    if (!region) return;
    var el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    region.appendChild(el);
    setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 3200);
  }

  function isActiveTaskState(st) {
    return st === 'queued' || st === 'running' || st === 'needs_you' || st === 'verifying';
  }

  function stateChipClass(st) {
    switch (st) {
      case 'done': return 'chip-emerald';
      case 'running':
      case 'verifying':
      case 'queued': return 'chip-accent';
      case 'needs_you':
      case 'unverified': return 'chip-amber';
      case 'failed': return 'chip-crimson';
      default: return '';
    }
  }

  function stateLabel(st) {
    switch (st) {
      case 'needs_you': return 'Needs you';
      case 'queued': return 'Queued';
      case 'running': return 'Running';
      case 'verifying': return 'Verifying';
      case 'done': return 'Done';
      case 'unverified': return 'Unverified';
      case 'failed': return 'Failed';
      case 'cancelled': return 'Cancelled';
      default: return st || 'Unknown';
    }
  }

  function badgeChipClass(badge) {
    switch (badge) {
      case 'Replay': return 'chip-violet';
      case 'Repair': return 'chip-amber';
      case 'Guided': return 'chip-amber';
      case 'Explore': return 'chip-accent';
      default: return '';
    }
  }

  function levelChipClass(level) {
    switch (level) {
      case 'L3': return 'chip-emerald';
      case 'L2': return 'chip-violet';
      case 'L1': return 'chip-amber';
      default: return 'chip-accent';
    }
  }

  function skillStatusClass(status) {
    switch (status) {
      case 'active': return 'chip-emerald';
      case 'rejected': return 'chip-crimson';
      case 'candidate': return 'chip-amber';
      default: return '';
    }
  }

  function riskChipClass(risk) {
    if (risk === 'high') return 'chip-crimson';
    if (risk === 'med') return 'chip-amber';
    return 'chip-emerald';
  }

  function undoChipClass(undo) {
    if (undo === 'none') return 'chip-crimson';
    if (undo === 'hard') return 'chip-amber';
    return 'chip-emerald';
  }

  // ------------------------------------------------------------------ API Layer
  async function api(path, options) {
    if (IS_MOCK) {
      return window.__CONTINUUM_MOCK_API.fetch(path, options);
    }
    var opts = Object.assign({ credentials: 'same-origin', headers: {} }, options || {});
    if (opts.body && !opts.headers['Content-Type']) {
      opts.headers['Content-Type'] = 'application/json';
    }
    var res = await fetch(path, opts);
    if (res.status === 401 && path !== '/api/login' && path !== '/api/me') {
      if (state.me) state.me.authed = false;
      disconnectStream();
      renderApp();
      var err401 = new Error('Session expired');
      err401.status = 401;
      throw err401;
    }
    var text = await res.text();
    var data = {};
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = { detail: text }; }
    }
    if (!res.ok) {
      var err = new Error(data.detail || data.error || ('Request failed (' + res.status + ')'));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // ------------------------------------------------------------------ Data Loaders
  async function loadMe() {
    state.me = await api('/api/me');
  }

  async function loadThread() {
    var data = await api('/api/thread');
    var prevQ = state.thread.open_question ? state.thread.open_question.id : null;
    state.thread = {
      thread_id: data.thread_id || 'web:owner',
      messages: Array.isArray(data.messages) ? data.messages : [],
      open_question: data.open_question || null
    };
    var nextQ = state.thread.open_question ? state.thread.open_question.id : null;
    if (nextQ && nextQ !== prevQ) {
      state.questionCollapsedId = null;
    }
    renderChatMessages();
    renderNeedsYouDock();
    requestAnimationFrame(function () {
      var chatLog = document.getElementById('chat-messages');
      if (chatLog) chatLog.scrollTop = chatLog.scrollHeight;
    });
    renderMobileNav();
  }

  async function loadTasks() {
    var data = await api('/api/tasks');
    state.tasks = Array.isArray(data.tasks) ? data.tasks : [];
    renderMainTabBadges();
    renderMobileNav();
    if (state.desktopTab === 'tasks' || state.mobileTab === 'tasks') {
      if (state.selectedTaskId) {
        await loadTaskDetail(state.selectedTaskId, true);
      } else {
        renderMainContent();
      }
    }
  }

  async function loadTaskDetail(id, silent) {
    if (!id) return;
    try {
      var detail = await api('/api/tasks/' + encodeURIComponent(id));
      state.taskDetails[id] = detail;
      if (detail.has_viewer && !state.taskViewers[id] && !state.taskViewerLoading[id]) {
        fetchTaskViewer(id);
      } else if (!detail.has_viewer) {
        delete state.taskViewers[id];
      }
      if (!silent || state.selectedTaskId === id) {
        renderMainContent();
      }
    } catch (e) {
      if (!silent) showToast(e.message || 'Could not load task details');
    }
  }

  async function fetchTaskViewer(id) {
    state.taskViewerLoading[id] = true;
    try {
      var res = await api('/api/tasks/' + encodeURIComponent(id) + '/viewer');
      state.taskViewers[id] = res.viewer_url || null;
    } catch (e) {
      state.taskViewers[id] = null;
    } finally {
      state.taskViewerLoading[id] = false;
      if (state.selectedTaskId === id) {
        renderMainContent();
      }
    }
  }

  async function loadSkills() {
    var data = await api('/api/skills');
    state.skills = Array.isArray(data.skills) ? data.skills : [];
    if (!state.selectedSkillName && state.skills.length > 0) {
      state.selectedSkillName = state.skills[0].name;
    }
    if (!state.learningSkillName && state.skills.length > 0) {
      state.learningSkillName = state.skills[0].name;
    }
    renderMainTabBadges();
    if (state.selectedSkillName) {
      await loadSkillDetail(state.selectedSkillName, true);
    }
    if (state.desktopTab === 'skills' || state.mobileTab === 'skills') {
      renderMainContent();
    }
  }

  async function loadSkillDetail(name, silent) {
    if (!name) return;
    try {
      var detail = await api('/api/skills/' + encodeURIComponent(name));
      state.skillDetails[name] = detail;
      if (state.selectedSkillVersion[name] === undefined && Array.isArray(detail.versions) && detail.versions.length > 0) {
        var active = detail.versions.find(function (v) { return v.status === 'active'; }) || detail.versions[0];
        state.selectedSkillVersion[name] = active.version;
      }
      if (!detail.diff && state.skillCodeTab === 'diff') {
        state.skillCodeTab = 'code';
      }
      if (!silent || state.selectedSkillName === name) {
        if (state.desktopTab === 'skills' || state.mobileTab === 'skills') {
          renderMainContent();
        }
      }
    } catch (e) {
      if (!silent) showToast(e.message || 'Could not load skill detail');
    }
  }

  async function loadRuns(skillName) {
    if (!skillName) return;
    try {
      var data = await api('/api/runs?skill=' + encodeURIComponent(skillName));
      state.runsBySkill[skillName] = {
        runs: Array.isArray(data.runs) ? data.runs : [],
        first: data.first || null,
        latest: data.latest || null
      };
      renderMainTabBadges();
      if (state.desktopTab === 'learning' || state.mobileTab === 'learning') {
        renderMainContent();
      }
    } catch (e) {
      showToast(e.message || 'Could not load runs');
    }
  }

  async function loadAllAuthenticatedData() {
    await Promise.all([
      loadThread().catch(function () {}),
      loadTasks().catch(function () {}),
      loadSkills().catch(function () {})
    ]);
    if (state.learningSkillName) {
      await loadRuns(state.learningSkillName).catch(function () {});
    }
    // Auto-select an active viewer task if any is running/needs_you on desktop? Keep list visible by default,
    // or let users click immediately — list shows big "Watch Live Browser" CTA!
  }

  // ------------------------------------------------------------------ Live Stream (SSE)
  function scheduleRefetch(bucket, fn) {
    if (debounceTimers[bucket]) clearTimeout(debounceTimers[bucket]);
    debounceTimers[bucket] = setTimeout(function () {
      delete debounceTimers[bucket];
      fn();
    }, 180);
  }

  function handleChangeEvent(payload) {
    var kind = payload && payload.kind;
    var id = payload && payload.id;
    if (kind === 'message' || kind === 'question' || kind === 'item') {
      scheduleRefetch('thread', loadThread);
      if (state.selectedTaskId) {
        scheduleRefetch('task_detail', function () { loadTaskDetail(state.selectedTaskId, true); });
      }
    }
    if (kind === 'task') {
      scheduleRefetch('tasks', loadTasks);
      scheduleRefetch('thread', loadThread);
      if (state.selectedTaskId && (!id || id === state.selectedTaskId)) {
        scheduleRefetch('task_detail', function () { loadTaskDetail(state.selectedTaskId, true); });
      }
    }
    if (kind === 'skill') {
      scheduleRefetch('skills', loadSkills);
      if (state.selectedSkillName && (!id || id === state.selectedSkillName)) {
        scheduleRefetch('skill_detail', function () { loadSkillDetail(state.selectedSkillName, true); });
      }
    }
    if (kind === 'run') {
      scheduleRefetch('tasks', loadTasks);
      scheduleRefetch('skills', loadSkills);
      if (state.learningSkillName) {
        scheduleRefetch('runs', function () { loadRuns(state.learningSkillName); });
      }
    }
  }

  function connectStream() {
    disconnectStream();
    if (IS_MOCK) {
      state.sseStatus = 'mock';
      mockUnsub = window.__CONTINUUM_MOCK_API.subscribe(handleChangeEvent);
      renderTopbarStatus();
      return;
    }

    state.sseStatus = 'connecting';
    renderTopbarStatus();

    try {
      sseSource = new EventSource('/api/stream');
      sseLastEventAt = Date.now();

      sseSource.onopen = function () {
        sseBackoffMs = 1500;
        sseLastEventAt = Date.now();
        state.sseStatus = 'live';
        renderTopbarStatus();
      };

      sseSource.addEventListener('ping', function () {
        sseLastEventAt = Date.now();
        if (state.sseStatus !== 'live') {
          state.sseStatus = 'live';
          renderTopbarStatus();
        }
      });

      sseSource.addEventListener('change', function (ev) {
        sseLastEventAt = Date.now();
        try {
          var payload = JSON.parse(ev.data || '{}');
          handleChangeEvent(payload);
        } catch (e) {}
      });

      sseSource.onerror = function () {
        state.sseStatus = 'reconnecting';
        renderTopbarStatus();
        if (sseSource && sseSource.readyState === EventSource.CLOSED) {
          scheduleStreamReconnect();
        }
      };
    } catch (e) {
      state.sseStatus = 'reconnecting';
      renderTopbarStatus();
      scheduleStreamReconnect();
    }
  }

  function scheduleStreamReconnect() {
    if (sseReconnectTimer) return;
    sseReconnectTimer = setTimeout(function () {
      sseReconnectTimer = null;
      if (state.me && state.me.authed) {
        sseBackoffMs = Math.min(sseBackoffMs * 1.6, 15000);
        connectStream();
      }
    }, sseBackoffMs);
  }

  function disconnectStream() {
    if (sseReconnectTimer) {
      clearTimeout(sseReconnectTimer);
      sseReconnectTimer = null;
    }
    if (sseSource) {
      try { sseSource.close(); } catch (e) {}
      sseSource = null;
    }
    if (mockUnsub) {
      mockUnsub();
      mockUnsub = null;
    }
  }

  // Live elapsed timer tick for running tasks (every 1s)
  setInterval(function () {
    var nodes = document.querySelectorAll('[data-live-elapsed]');
    if (!nodes.length) return;
    var nowMs = Date.now();
    nodes.forEach(function (el) {
      var startMs = Number(el.getAttribute('data-live-elapsed'));
      if (!isNaN(startMs) && startMs > 0) {
        el.textContent = formatSeconds(Math.max(0, (nowMs - startMs) / 1000));
      }
    });
  }, 1000);

  // ------------------------------------------------------------------ Rendering: Shell & Login
  function renderApp() {
    var root = document.getElementById('app');
    if (!root) return;

    if (!state.me || !state.me.authed) {
      renderLoginScreen(root);
      return;
    }

    var vertical = (state.me && state.me.vertical) || { name: 'continuum', pitch: '' };
    var hasWarnings = !state.warningsDismissed && state.me.warnings && state.me.warnings.length > 0;

    root.innerHTML = [
      '<div class="shell">',
      '  <header class="topbar">',
      '    <div class="topbar-left">',
      '      <div class="brand-mark" aria-hidden="true">' + ICONS.logo + '</div>',
      '      <div class="brand-text">',
      '        <span class="brand-name">Continuum</span>',
      '        <span class="vertical-pill">' + esc(vertical.name || 'agent') + '</span>',
      vertical.pitch ? '        <span class="topbar-pitch" title="' + esc(vertical.pitch) + '">' + esc(vertical.pitch) + '</span>' : '',
      '      </div>',
      '    </div>',
      '    <div class="topbar-right" id="topbar-status"></div>',
      '  </header>',
      hasWarnings ? renderWarningBannerHtml(state.me.warnings) : '',
      '  <div class="workspace' + (hasWarnings ? ' has-warnings' : '') + '">',
      '    <aside id="chat-column" class="chat-column' + (state.mobileTab !== 'chat' ? ' mobile-hidden' : '') + '" aria-label="Chat">',
      '      <div class="panel-header">',
      '        <div>',
      '          <h2 class="panel-title">Chat</h2>',
      '          <div class="panel-sub">Front brain · web:owner</div>',
      '        </div>',
      '        <span class="chip" id="chat-open-badge" style="display:none"></span>',
      '      </div>',
      '      <div id="chat-messages" class="chat-messages" role="log" aria-live="polite"></div>',
      '      <div id="needs-you-dock" class="needs-you-dock"></div>',
      '      <div class="composer">',
      '        <form id="composer-form" class="composer-form">',
      '          <label for="composer-input" class="sr-only">Message Continuum</label>',
      '          <textarea id="composer-input" class="composer-input" rows="1" placeholder="Ask Continuum to do a chore…"></textarea>',
      '          <button type="submit" id="composer-submit" class="btn btn-primary" aria-label="Send message">' + ICONS.send + '<span>Send</span></button>',
      '        </form>',
      '        <div id="quick-prompts" class="quick-prompts"></div>',
      '      </div>',
      '    </aside>',
      '    <main id="main-column" class="main-column' + (state.mobileTab === 'chat' ? ' mobile-hidden' : '') + '">',
      '      <div class="main-tabs" role="tablist" aria-label="Workspace panels">',
      '        <div class="tab-group">',
      '          <button class="tab-btn" role="tab" data-desktop-tab="tasks" aria-selected="' + (state.desktopTab === 'tasks') + '">Tasks <span class="tab-badge" id="badge-tasks"></span></button>',
      '          <button class="tab-btn" role="tab" data-desktop-tab="skills" aria-selected="' + (state.desktopTab === 'skills') + '">Skills <span class="tab-badge" id="badge-skills"></span></button>',
      '          <button class="tab-btn" role="tab" data-desktop-tab="learning" aria-selected="' + (state.desktopTab === 'learning') + '">Learning <span class="tab-badge tab-badge-emerald" id="badge-learning"></span></button>',
      '        </div>',
      '        <div id="main-tabs-right"></div>',
      '      </div>',
      '      <div id="main-content" class="main-scroll"></div>',
      '    </main>',
      '  </div>',
      '  <nav id="mobile-nav" class="mobile-nav" aria-label="Primary navigation"></nav>',
      '</div>'
    ].join('');

    bindShellEvents();
    renderTopbarStatus();
    renderMainTabBadges();
    renderChatMessages();
    renderNeedsYouDock();
    renderQuickPrompts();
    renderMainContent();
    renderMobileNav();
  }

  function renderWarningBannerHtml(warnings) {
    return [
      '<div class="warning-banner" role="status">',
      '  <div class="warning-banner-list">',
      warnings.map(function (w) {
        return '<span class="warning-item">' + ICONS.warn + '<span>' + esc(w) + '</span></span>';
      }).join(''),
      '  </div>',
      '  <button type="button" class="btn btn-ghost btn-sm" id="dismiss-warnings" aria-label="Dismiss warnings">Dismiss</button>',
      '</div>'
    ].join('');
  }

  function renderLoginScreen(root) {
    var me = state.me || {};
    var vertical = me.vertical || { name: 'Continuum', pitch: 'Personal agent that executes browser chores end to end, proves results, and compiles workflows into skills.' };
    var warnings = me.warnings || [];

    root.innerHTML = [
      '<div class="login-shell">',
      '  <div class="login-card">',
      '    <div class="login-brand">',
      '      <div class="brand-mark" aria-hidden="true">' + ICONS.logo + '</div>',
      '      <div>',
      '        <h1 class="login-title">Continuum</h1>',
      '        <span class="vertical-pill">' + esc(vertical.name || 'agent') + '</span>',
      '      </div>',
      '    </div>',
      '    <p class="login-pitch">' + esc(vertical.pitch || 'Personal browser agent with verified receipts and self-compiling skills.') + '</p>',
      '    <div class="login-badges">',
      '      <span class="chip chip-accent"><span class="status-dot"></span>Browser: ' + esc(me.browser === 'notte' ? 'Notte Cloud' : (me.browser || 'Local')) + '</span>',
      me.tracing ? '<span class="chip chip-violet">TraceRoot On</span>' : '<span class="chip">Tracing Off</span>',
      IS_MOCK ? '<span class="chip chip-amber">Mock Mode</span>' : '',
      '    </div>',
      warnings.length ? '<div class="login-error" style="background:var(--amber-soft);border-color:var(--amber-border);color:var(--amber);margin-bottom:16px">' + warnings.map(esc).join('<br>') + '</div>' : '',
      '    <form id="login-form" class="login-form">',
      '      <div>',
      '        <label class="field-label" for="login-password">Owner password</label>',
      '        <div class="input-row">',
      '          <input id="login-password" name="password" type="password" class="text-input input-with-btn" autocomplete="current-password" placeholder="Enter UI password" required autofocus />',
      '          <button type="button" id="toggle-pw" class="input-inline-btn" aria-label="Toggle password visibility">Show</button>',
      '        </div>',
      '      </div>',
      '      <div id="login-error" class="login-error" style="display:none" role="alert"></div>',
      '      <button type="submit" id="login-submit" class="btn btn-primary btn-lg">Sign in to Continuum</button>',
      '    </form>',
      '  </div>',
      '</div>'
    ].join('');

    var pwInput = document.getElementById('login-password');
    var toggleBtn = document.getElementById('toggle-pw');
    toggleBtn.addEventListener('click', function () {
      var showing = pwInput.type === 'text';
      pwInput.type = showing ? 'password' : 'text';
      toggleBtn.textContent = showing ? 'Show' : 'Hide';
    });

    document.getElementById('login-form').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = document.getElementById('login-error');
      var btn = document.getElementById('login-submit');
      errEl.style.display = 'none';
      btn.disabled = true;
      btn.textContent = 'Signing in…';
      try {
        await api('/api/login', {
          method: 'POST',
          body: JSON.stringify({ password: pwInput.value })
        });
        await loadMe();
        renderApp();
        await loadAllAuthenticatedData();
        connectStream();
      } catch (err) {
        errEl.textContent = err.message || 'Invalid password';
        errEl.style.display = 'block';
        btn.disabled = false;
        btn.textContent = 'Sign in to Continuum';
      }
    });
  }

  function renderTopbarStatus() {
    var el = document.getElementById('topbar-status');
    if (!el || !state.me) return;

    var browserLabel = state.me.browser === 'notte' ? 'Notte Cloud' : 'Local Browser';
    var sseChip;
    if (state.sseStatus === 'mock') {
      sseChip = '<span class="chip chip-amber"><span class="status-dot"></span>Mock</span>';
    } else if (state.sseStatus === 'live') {
      sseChip = '<span class="chip chip-emerald"><span class="status-dot pulse"></span>Live</span>';
    } else if (state.sseStatus === 'reconnecting') {
      sseChip = '<span class="chip chip-amber"><span class="status-dot pulse"></span>Reconnecting</span>';
    } else {
      sseChip = '<span class="chip">Connecting…</span>';
    }

    el.innerHTML = [
      '<div class="status-pills">',
      '  <span class="chip chip-accent hide-xs">' + esc(browserLabel) + '</span>',
      state.me.tracing ? '  <span class="chip chip-violet hide-xs">TraceRoot</span>' : '',
      '  ' + sseChip,
      '</div>',
      '<button type="button" class="btn btn-ghost btn-sm" id="theme-toggle" title="Switch light/dark theme" aria-label="Switch theme">' + (isDarkActive() ? ICONS.sun : ICONS.moon) + '</button>',
      '<button type="button" class="btn btn-ghost btn-sm" id="logout-btn">Sign out</button>'
    ].join('');

    document.getElementById('theme-toggle').addEventListener('click', cycleTheme);
    document.getElementById('logout-btn').addEventListener('click', async function () {
      try { await api('/api/logout', { method: 'POST' }); } catch (e) {}
      disconnectStream();
      state.me.authed = false;
      renderApp();
    });
  }

  function renderMainTabBadges() {
    var activeCount = state.tasks.filter(function (t) { return isActiveTaskState(t.state); }).length;
    var bTasks = document.getElementById('badge-tasks');
    if (bTasks) {
      bTasks.textContent = activeCount > 0 ? (activeCount + ' live') : String(state.tasks.length);
      bTasks.style.display = state.tasks.length || activeCount ? 'inline-block' : 'none';
    }

    var bSkills = document.getElementById('badge-skills');
    if (bSkills) {
      bSkills.textContent = String(state.skills.length);
      bSkills.style.display = state.skills.length ? 'inline-block' : 'none';
    }

    var bLearn = document.getElementById('badge-learning');
    if (bLearn) {
      var speedupText = computeSelectedSpeedupBadge();
      bLearn.textContent = speedupText;
      bLearn.style.display = speedupText ? 'inline-block' : 'none';
    }
  }

  function computeSelectedSpeedupBadge() {
    var key = state.learningSkillName || (state.skills[0] && state.skills[0].name);
    var data = key && state.runsBySkill[key];
    if (data && data.first && data.latest && data.first.seconds > 0 && data.latest.seconds > 0 && data.first.id !== data.latest.id) {
      var factor = data.first.seconds / data.latest.seconds;
      if (factor >= 1.1) return factor.toFixed(1) + '×';
    }
    var sk = state.skills.find(function (s) { return s.name === key; });
    if (sk && sk.stats && sk.stats.first_seconds > 0 && sk.stats.last_seconds > 0) {
      var f = sk.stats.first_seconds / sk.stats.last_seconds;
      if (f >= 1.1) return f.toFixed(1) + '×';
    }
    return '';
  }

  function renderMobileNav() {
    var nav = document.getElementById('mobile-nav');
    if (!nav) return;
    var hasQ = Boolean(state.thread.open_question);
    var activeTasks = state.tasks.filter(function (t) { return isActiveTaskState(t.state); }).length;

    var items = [
      { id: 'chat', label: 'Chat', icon: ICONS.chat, dot: hasQ },
      { id: 'tasks', label: 'Tasks', icon: ICONS.tasks, dot: activeTasks > 0 },
      { id: 'skills', label: 'Skills', icon: ICONS.skills, dot: false },
      { id: 'learning', label: 'Learning', icon: ICONS.learning, dot: false }
    ];

    nav.innerHTML = items.map(function (it) {
      var active = state.mobileTab === it.id;
      return [
        '<button type="button" class="mobile-nav-btn' + (active ? ' active' : '') + '" data-mobile-tab="' + it.id + '" aria-current="' + (active ? 'page' : 'false') + '">',
        it.icon,
        '<span>' + it.label + '</span>',
        it.dot ? '<span class="mobile-nav-dot" aria-label="Attention needed"></span>' : '',
        '</button>'
      ].join('');
    }).join('');

    nav.querySelectorAll('[data-mobile-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        switchPanel(btn.getAttribute('data-mobile-tab'));
      });
    });
  }

  function switchPanel(panel) {
    state.mobileTab = panel;
    if (panel !== 'chat') {
      state.desktopTab = panel;
    }

    var chatCol = document.getElementById('chat-column');
    var mainCol = document.getElementById('main-column');
    if (chatCol && mainCol) {
      chatCol.classList.toggle('mobile-hidden', state.mobileTab !== 'chat');
      mainCol.classList.toggle('mobile-hidden', state.mobileTab === 'chat');
    }

    document.querySelectorAll('[data-desktop-tab]').forEach(function (btn) {
      btn.setAttribute('aria-selected', String(btn.getAttribute('data-desktop-tab') === state.desktopTab));
    });

    if (panel === 'learning' && state.learningSkillName && !state.runsBySkill[state.learningSkillName]) {
      loadRuns(state.learningSkillName);
    }
    if (panel === 'skills' && state.selectedSkillName && !state.skillDetails[state.selectedSkillName]) {
      loadSkillDetail(state.selectedSkillName, false);
    }

    activeViewerMountedKey = null;
    renderMainContent();
    var mc = document.getElementById('main-content');
    if (mc) mc.scrollTop = 0;
    renderMobileNav();
  }

  function bindShellEvents() {
    var dismissBtn = document.getElementById('dismiss-warnings');
    if (dismissBtn) {
      dismissBtn.addEventListener('click', function () {
        state.warningsDismissed = true;
        renderApp();
      });
    }

    document.querySelectorAll('[data-desktop-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        switchPanel(btn.getAttribute('data-desktop-tab'));
      });
    });

    var form = document.getElementById('composer-form');
    var input = document.getElementById('composer-input');

    input.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        form.requestSubmit();
      }
    });

    input.addEventListener('input', function () {
      input.style.height = 'auto';
      input.style.height = Math.min(input.scrollHeight, 120) + 'px';
    });

    form.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var text = input.value.trim();
      if (!text || state.sendingMessage) return;
      state.sendingMessage = true;
      var submitBtn = document.getElementById('composer-submit');
      submitBtn.disabled = true;
      input.value = '';
      input.style.height = 'auto';

      try {
        var res = await api('/api/messages', {
          method: 'POST',
          body: JSON.stringify({ text: text })
        });
        await loadThread();
        if (res && res.routed && res.routed.task_id) {
          await loadTasks();
        }
      } catch (err) {
        input.value = text;
        showToast(err.message || 'Failed to send message');
      } finally {
        state.sendingMessage = false;
        submitBtn.disabled = false;
        input.focus();
      }
    });
  }

  // ------------------------------------------------------------------ Chat Panel
  function formatMessageText(text) {
    var escaped = esc(text || '');
    // Linkify /t/<task_id> or full http(s) URLs cleanly
    return escaped.replace(/(https?:\/\/[^\s<]+|\/t\/[A-Za-z0-9_-]+)/g, function (match) {
      var href = safeHref(match);
      if (!href) return match;
      return '<a href="' + esc(href) + '" target="_blank" rel="noopener noreferrer">' + match + '</a>';
    });
  }

  function renderChatMessages() {
    var el = document.getElementById('chat-messages');
    if (!el) return;

    var wasNearBottom = (el.scrollHeight - el.scrollTop - el.clientHeight) < 80;
    var msgs = state.thread.messages || [];

    if (!msgs.length) {
      el.innerHTML = [
        '<div class="empty-state" style="margin:auto 0">',
        '  <h3>Ready for your first chore</h3>',
        '  <p>Message Continuum like a human assistant. Guide it once — it compiles a verified skill for every run after.</p>',
        '</div>'
      ].join('');
      return;
    }

    el.innerHTML = msgs.map(function (m) {
      var dir = m.direction === 'in' ? 'in' : 'out';
      var txt = m.text || '';
      var isReport = dir === 'out' && (txt.indexOf('✅') !== -1 || txt.indexOf('⚡') !== -1);
      var isWarn = dir === 'out' && txt.indexOf('⚠️') !== -1;
      var bubbleClass = 'msg-bubble' + (isReport ? ' is-report' : '') + (isWarn ? ' is-warn' : '');

      var metaParts = [];
      if (m.ts) metaParts.push('<span>' + esc(formatTime(m.ts)) + '</span>');
      if (m.task_id) {
        metaParts.push('<button type="button" class="msg-task-link" data-open-task="' + esc(m.task_id) + '">' + esc(m.task_id.slice(0, 14)) + '</button>');
      }
      if (m.trust && m.trust !== 'trusted') {
        metaParts.push('<span class="chip ' + (m.trust === 'tainted' ? 'chip-crimson' : 'chip-amber') + '">' + esc(m.trust) + '</span>');
      }

      return [
        '<div class="msg-row ' + dir + '">',
        '  <div class="' + bubbleClass + '">' + formatMessageText(txt) + '</div>',
        '  <div class="msg-meta">' + metaParts.join(' · ') + '</div>',
        '</div>'
      ].join('');
    }).join('');

    el.querySelectorAll('[data-open-task]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        openTaskDetail(btn.getAttribute('data-open-task'));
      });
    });

    if (wasNearBottom || msgs.length <= 2) {
      el.scrollTop = el.scrollHeight;
    }
  }

  function renderQuickPrompts() {
    var el = document.getElementById('quick-prompts');
    if (!el) return;
    var prompts = [
      'Renew permit P-1001 for 3 months',
      'Check status of permit P-1002',
      'Status'
    ];
    el.innerHTML = prompts.map(function (p) {
      return '<button type="button" class="quick-prompt-chip" data-quick-prompt="' + esc(p) + '">' + esc(p) + '</button>';
    }).join('');

    el.querySelectorAll('[data-quick-prompt]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var inp = document.getElementById('composer-input');
        if (!inp) return;
        inp.value = btn.getAttribute('data-quick-prompt');
        inp.focus();
      });
    });
  }

  function renderNeedsYouDock() {
    var dock = document.getElementById('needs-you-dock');
    var badge = document.getElementById('chat-open-badge');
    if (!dock) return;

    var qp = document.getElementById('quick-prompts');
    var q = state.thread.open_question;
    if (qp) {
      qp.style.display = (q && q.card && state.questionCollapsedId !== q.id) ? 'none' : 'flex';
    }
    if (!q || !q.card) {
      dock.innerHTML = '';
      if (badge) badge.style.display = 'none';
      return;
    }

    var card = q.card;
    var kind = card.kind || 'guidance';
    if (badge) {
      badge.style.display = 'inline-flex';
      badge.className = 'chip ' + (kind === 'approval' ? 'chip-crimson' : (kind === 'remember_rule' ? 'chip-violet' : 'chip-amber'));
      badge.textContent = kind === 'approval' ? 'Approval waiting' : (kind === 'remember_rule' ? 'Remember this?' : 'Needs you');
    }

    if (state.questionCollapsedId === q.id) {
      dock.innerHTML = [
        '<div class="needs-you-collapsed">',
        '  <span style="font-size:12.5px;font-weight:600;color:var(--amber)">1 question waiting · ' + esc(card.question.slice(0, 48)) + (card.question.length > 48 ? '…' : '') + '</span>',
        '  <button type="button" class="btn btn-secondary btn-sm" id="ny-expand">Answer</button>',
        '</div>'
      ].join('');
      document.getElementById('ny-expand').addEventListener('click', function () {
        state.questionCollapsedId = null;
        renderNeedsYouDock();
      });
      return;
    }

    var kindMeta = {
      approval: { label: 'Approval required', icon: '⚡' },
      remember_rule: { label: 'Remember this?', icon: '✦' },
      missing_param: { label: 'Missing detail', icon: '?' },
      guidance: { label: 'Needs your guidance', icon: '→' }
    }[kind] || { label: 'Needs you', icon: '→' };

    var effectHtml = '';
    if (kind === 'approval' && card.effect) {
      var ef = card.effect;
      var amtStr = ef.amount_minor !== null && ef.amount_minor !== undefined
        ? formatMoney(ef.amount_minor, ef.currency)
        : '';
      var extrasList = ef.extras ? Object.keys(ef.extras).map(function (k) {
        return '<span class="chip">' + esc(k) + ': ' + esc(ef.extras[k]) + '</span>';
      }).join('') : '';

      effectHtml = [
        '<div class="effect-box">',
        '  <div class="effect-top">',
        '    <div class="effect-action">' + esc((ef.action || '') + ' ' + (ef.object || '') + ' ' + (ef.object_id || '')) + '</div>',
        amtStr ? '    <div class="effect-amount">' + esc(amtStr) + '</div>' : '',
        '  </div>',
        '  <div class="effect-meta">',
        ef.site ? '    <span class="chip">Site: ' + esc(ef.site) + '</span>' : '',
        ef.counterparty ? '    <span class="chip">' + esc(ef.counterparty) + '</span>' : '',
        ef.period ? '    <span class="chip mono">' + esc(ef.period) + '</span>' : '',
        extrasList,
        card.effect_hash ? '    <span class="chip mono" title="Bound effect hash">hash:' + esc(card.effect_hash.slice(0, 10)) + '</span>' : '',
        '  </div>',
        '</div>'
      ].join('');
    }

    var ruleHtml = '';
    if (kind === 'remember_rule' && card.rule_candidate) {
      var rc = card.rule_candidate;
      var desc = rc.description || (rc.decision ? ('Decision: ' + rc.decision) : '');
      var whenStr = rc.when ? JSON.stringify(rc.when) : '';
      ruleHtml = [
        '<div class="rule-preview">',
        desc ? '<div style="font-weight:600;color:var(--ink-1);margin-bottom:3px">' + esc(desc) + '</div>' : '',
        whenStr ? '<div class="mono" style="font-size:11px;word-break:break-all">' + esc(whenStr) + '</div>' : '',
        '</div>'
      ].join('');
    }

    var optionsHtml = '';
    if (Array.isArray(card.options) && card.options.length > 0) {
      optionsHtml = '<div class="ny-options">' + card.options.map(function (opt, idx) {
        var risk = opt.risk || 'low';
        var undo = opt.undo || 'easy';
        return [
          '<button type="button" class="ny-option-btn" data-ny-option="' + idx + '"' + (state.answeringQuestion ? ' disabled' : '') + '>',
          '  <div class="ny-option-top">',
          '    <span class="ny-option-label">' + esc(opt.label) + '</span>',
          '  </div>',
          opt.effect_summary ? '  <div class="ny-option-summary">' + esc(opt.effect_summary) + '</div>' : '',
          '  <div class="ny-option-chips">',
          '    <span class="chip ' + riskChipClass(risk) + '">Risk: ' + esc(risk) + '</span>',
          '    <span class="chip ' + undoChipClass(undo) + '">Undo: ' + esc(undo) + '</span>',
          '  </div>',
          '</button>'
        ].join('');
      }).join('') + '</div>';
    }

    var freeTextPlaceholder = kind === 'approval'
      ? 'Or reject with guidance…'
      : (kind === 'missing_param' && card.param_name ? ('Enter ' + card.param_name + '…') : 'Or reply with custom guidance…');

    var freeTextHtml = card.allow_free_text !== false ? [
      '<form id="ny-freetext-form" class="ny-freetext">',
      '  <label for="ny-freetext-input" class="sr-only">Free-text answer</label>',
      '  <input id="ny-freetext-input" type="text" class="text-input" placeholder="' + esc(freeTextPlaceholder) + '"' + (state.answeringQuestion ? ' disabled' : '') + ' />',
      '  <button type="submit" class="btn btn-secondary btn-sm"' + (state.answeringQuestion ? ' disabled' : '') + '>Reply</button>',
      '</form>'
    ].join('') : '';

    dock.innerHTML = [
      '<div class="needs-you-card kind-' + esc(kind) + '" role="region" aria-label="' + esc(kindMeta.label) + '">',
      '  <div class="ny-header">',
      '    <span class="ny-kind-label"><span>' + kindMeta.icon + '</span><span>' + esc(kindMeta.label) + '</span></span>',
      card.param_name ? '    <span class="chip chip-accent mono">' + esc(card.param_name) + '</span>' : '',
      q.task_id ? '    <button type="button" class="msg-task-link" id="ny-open-task">Inspect task ↗</button>' : '',
      '  </div>',
      '  <p class="ny-question">' + esc(card.question) + '</p>',
      effectHtml,
      ruleHtml,
      optionsHtml,
      freeTextHtml,
      '  <div class="ny-footer">',
      card.ask_later !== false ? '    <button type="button" class="btn btn-ghost btn-sm" id="ny-ask-later">Ask me later</button>' : '<span></span>',
      '    <span class="mono" style="font-size:11px;color:var(--ink-3)">' + esc(formatTime(q.opened_at)) + '</span>',
      '  </div>',
      '</div>'
    ].join('');

    dock.querySelectorAll('[data-ny-option]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var idx = Number(btn.getAttribute('data-ny-option'));
        submitQuestionAnswer(q.id, { option_index: idx });
      });
    });

    var ftForm = document.getElementById('ny-freetext-form');
    if (ftForm) {
      ftForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var inp = document.getElementById('ny-freetext-input');
        var val = inp ? inp.value.trim() : '';
        if (!val) return;
        submitQuestionAnswer(q.id, { text: val });
      });
    }

    var laterBtn = document.getElementById('ny-ask-later');
    if (laterBtn) {
      laterBtn.addEventListener('click', function () {
        state.questionCollapsedId = q.id;
        renderNeedsYouDock();
      });
    }

    var openTaskBtn = document.getElementById('ny-open-task');
    if (openTaskBtn && q.task_id) {
      openTaskBtn.addEventListener('click', function () {
        openTaskDetail(q.task_id);
      });
    }
  }

  async function submitQuestionAnswer(questionId, payload) {
    if (state.answeringQuestion) return;
    state.answeringQuestion = true;
    renderNeedsYouDock();
    try {
      await api('/api/questions/' + encodeURIComponent(questionId) + '/answer', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      await Promise.all([loadThread(), loadTasks()]);
    } catch (err) {
      showToast(err.message || 'Could not submit answer');
    } finally {
      state.answeringQuestion = false;
      renderNeedsYouDock();
    }
  }

  // ------------------------------------------------------------------ Main Workspace Dispatcher
  function renderMainContent() {
    var container = document.getElementById('main-content');
    if (!container) return;

    var tab = state.desktopTab;
    if (tab === 'tasks') {
      if (state.selectedTaskId) {
        renderTaskDetail(container, state.selectedTaskId);
      } else {
        activeViewerMountedKey = null;
        renderTasksList(container);
      }
    } else if (tab === 'skills') {
      activeViewerMountedKey = null;
      renderSkillsPanel(container);
    } else if (tab === 'learning') {
      activeViewerMountedKey = null;
      renderLearningPanel(container);
    }
  }

  // ------------------------------------------------------------------ Tasks Panel
  function openTaskDetail(taskId) {
    state.selectedTaskId = taskId;
    state.desktopTab = 'tasks';
    state.mobileTab = 'tasks';
    switchPanel('tasks');
    loadTaskDetail(taskId, false);
  }

  function renderTasksList(container) {
    var filtered = state.tasks.filter(function (t) {
      if (state.taskFilter === 'active') return isActiveTaskState(t.state);
      if (state.taskFilter === 'done') return t.state === 'done';
      if (state.taskFilter === 'issues') return t.state === 'unverified' || t.state === 'failed';
      return true;
    });

    var counts = {
      all: state.tasks.length,
      active: state.tasks.filter(function (t) { return isActiveTaskState(t.state); }).length,
      done: state.tasks.filter(function (t) { return t.state === 'done'; }).length,
      issues: state.tasks.filter(function (t) { return t.state === 'unverified' || t.state === 'failed'; }).length
    };

    var filtersHtml = ['all', 'active', 'done', 'issues'].map(function (key) {
      var label = key.charAt(0).toUpperCase() + key.slice(1) + ' (' + counts[key] + ')';
      return '<button type="button" class="filter-pill' + (state.taskFilter === key ? ' active' : '') + '" data-task-filter="' + key + '">' + label + '</button>';
    }).join('');

    var cardsHtml;
    if (!filtered.length) {
      cardsHtml = [
        '<div class="empty-state">',
        '  <h3>No tasks ' + (state.taskFilter === 'all' ? 'yet' : 'in this filter') + '</h3>',
        '  <p>Send a message in Chat to launch Continuum in a live cloud browser.</p>',
        '</div>'
      ].join('');
    } else {
      cardsHtml = '<div class="task-grid">' + filtered.map(renderTaskCardHtml).join('') + '</div>';
    }

    container.innerHTML = [
      '<div class="section-bar">',
      '  <div class="filter-pills">' + filtersHtml + '</div>',
      '  <button type="button" class="btn btn-secondary btn-sm" id="refresh-tasks">Refresh</button>',
      '</div>',
      cardsHtml
    ].join('');

    container.querySelectorAll('[data-task-filter]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.taskFilter = btn.getAttribute('data-task-filter');
        renderTasksList(container);
      });
    });

    var refreshBtn = document.getElementById('refresh-tasks');
    if (refreshBtn) refreshBtn.addEventListener('click', loadTasks);

    container.querySelectorAll('[data-select-task]').forEach(function (cardEl) {
      cardEl.addEventListener('click', function () {
        openTaskDetail(cardEl.getAttribute('data-select-task'));
      });
    });
  }

  function renderTaskCardHtml(t) {
    var m = t.metrics || {};
    var isLive = isActiveTaskState(t.state);
    var elapsedHtml;
    if (m.seconds !== undefined && m.seconds !== null && !isLive) {
      elapsedHtml = '<strong>' + esc(formatSeconds(m.seconds)) + '</strong>';
    } else if (isLive) {
      var startTs = t.created_at || t.updated_at || Date.now();
      elapsedHtml = '<strong data-live-elapsed="' + esc(startTs) + '">' + esc(formatSeconds(m.seconds || ((Date.now() - startTs) / 1000))) + '</strong>';
    } else {
      elapsedHtml = '<strong>—</strong>';
    }

    var llmCalls = m.llm_calls !== undefined && m.llm_calls !== null ? m.llm_calls : '—';
    var questions = m.interventions !== undefined && m.interventions !== null ? m.interventions : 0;
    var repairs = m.repairs || 0;

    var confHtml = '';
    if (t.receipt && t.receipt.verified && t.receipt.confirmation) {
      confHtml = '<span class="chip chip-emerald mono">✓ ' + esc(t.receipt.confirmation) + '</span>';
    } else if (t.receipt && !t.receipt.verified) {
      confHtml = '<span class="chip chip-amber">⚠ Unverified</span>';
    }

    return [
      '<article class="card card-interactive" data-select-task="' + esc(t.id) + '" tabindex="0" role="button">',
      '  <div class="task-card-top">',
      '    <div class="task-badges">',
      '      <span class="chip ' + stateChipClass(t.state) + '"><span class="status-dot' + (isLive ? ' pulse' : '') + '"></span>' + esc(stateLabel(t.state)) + '</span>',
      t.badge ? '      <span class="chip ' + badgeChipClass(t.badge) + '">' + esc(t.badge) + '</span>' : '',
      t.level ? '      <span class="chip mono ' + levelChipClass(t.level) + '">' + esc(t.level) + '</span>' : '',
      t.skill ? '      <span class="chip mono">' + esc(t.skill) + (t.skill_version ? ' v' + esc(t.skill_version) : '') + '</span>' : '',
      '    </div>',
      '    <span class="task-time">' + esc(formatRelTime(t.updated_at || t.created_at)) + '</span>',
      '  </div>',
      '  <h3 class="task-title">' + esc(t.text) + '</h3>',
      '  <div class="task-metrics-row">',
      '    <span class="metric-inline">Time ' + elapsedHtml + '</span>',
      '    <span class="metric-inline">Model calls <strong>' + esc(llmCalls) + '</strong></span>',
      '    <span class="metric-inline">Questions <strong>' + esc(questions) + '</strong></span>',
      repairs > 0 ? '    <span class="metric-inline" style="color:var(--amber)">Repairs <strong>' + esc(repairs) + '</strong></span>' : '',
      '  </div>',
      (confHtml || t.has_viewer || t.error) ? [
        '  <div class="task-card-footer">',
        '    <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">',
        confHtml,
        t.error ? '<span style="font-size:12px;color:var(--crimson)">' + esc(t.error) + '</span>' : '',
        '    </div>',
        t.has_viewer ? '    <span class="btn btn-primary btn-sm">' + ICONS.play + ' Watch Live Browser</span>' : '    <span style="font-size:12px;color:var(--accent);font-weight:600">Inspect proof & steps →</span>',
        '  </div>'
      ].join('') : '',
      '</article>'
    ].join('');
  }

  function renderTaskDetail(container, taskId) {
    var summary = state.tasks.find(function (x) { return x.id === taskId; });
    var detail = state.taskDetails[taskId] || summary;
    if (!detail) {
      container.innerHTML = '<div class="empty-state"><p>Loading task…</p></div>';
      return;
    }

    var isLive = isActiveTaskState(detail.state);
    var m = detail.metrics || {};
    var viewerUrl = detail.has_viewer ? state.taskViewers[taskId] : null;
    var viewerKey = taskId + '|' + (viewerUrl || '');
    var replayUrl = detail.replay_url || (detail.receipt && detail.receipt.replay_url);

    // Check if we can preserve an already-mounted live browser iframe so SSE updates never flicker it!
    var existingIframeWrap = document.getElementById('live-viewer-mount');
    var preservedIframe = null;
    if (existingIframeWrap && activeViewerMountedKey === viewerKey && viewerUrl) {
      preservedIframe = existingIframeWrap.querySelector('iframe');
    }

    var links = [];
    if (detail.trace_url && safeHref(detail.trace_url)) {
      links.push('<a class="btn btn-secondary btn-sm" href="' + esc(safeHref(detail.trace_url)) + '" target="_blank" rel="noopener noreferrer">TraceRoot Trace ' + ICONS.ext + '</a>');
    }
    if (replayUrl && safeHref(replayUrl)) {
      links.push('<a class="btn btn-secondary btn-sm" href="' + esc(safeHref(replayUrl)) + '" target="_blank" rel="noopener noreferrer">Replay Video ' + ICONS.ext + '</a>');
    }
    if (detail.receipt) {
      links.push('<a class="btn btn-secondary btn-sm" href="/t/' + esc(encodeURIComponent(detail.id)) + '" target="_blank" rel="noopener noreferrer">Receipt Page ' + ICONS.ext + '</a>');
    }
    if (detail.skill) {
      links.push('<button type="button" class="btn btn-secondary btn-sm" id="jump-to-skill">View Skill ' + esc(detail.skill) + '</button>');
    }

    var viewerHtml = '';
    if (detail.has_viewer) {
      viewerHtml = [
        '<section class="card viewer-card" aria-label="Live cloud browser">',
        '  <div class="viewer-chrome">',
        '    <div class="viewer-chrome-left">',
        '      <div class="viewer-dots" aria-hidden="true"><span></span><span></span><span></span></div>',
        '      <span class="chip chip-accent"><span class="status-dot pulse"></span>LIVE CLOUD BROWSER</span>',
        '      <span class="mono" style="font-size:11.5px;color:var(--ink-3)">' + esc(detail.id) + '</span>',
        '    </div>',
        '    <div style="display:flex;gap:6px;align-items:center">',
        '      <button type="button" class="btn btn-ghost btn-sm" id="reload-viewer">Reload</button>',
        (viewerUrl && /^https?:\/\//i.test(viewerUrl)) ? '      <a class="btn btn-secondary btn-sm" href="' + esc(viewerUrl) + '" target="_blank" rel="noopener noreferrer">Pop out ' + ICONS.ext + '</a>' : '',
        '    </div>',
        '  </div>',
        '  <div id="live-viewer-mount" class="viewer-frame-wrap' + (isLive ? '' : ' compact') + '">',
        viewerUrl
          ? ''
          : '<div style="display:flex;align-items:center;justify-content:center;height:100%;color:#94A3B8;font-size:13px">Connecting to live browser viewport…</div>',
        '  </div>',
        '</section>'
      ].join('');
    }

    var receiptHtml = '';
    if (detail.receipt) {
      var r = detail.receipt;
      var verified = Boolean(r.verified);
      receiptHtml = [
        '<section class="card receipt-card ' + (verified ? 'verified' : 'unverified') + '" aria-label="Verification receipt">',
        '  <div class="receipt-header">',
        '    <div class="receipt-status">' + (verified ? '✅ Verified Proof Receipt' : '⚠️ Unverified Result') + '</div>',
        r.observed_at ? '    <span class="mono" style="font-size:11.5px;color:var(--ink-2)">Observed ' + esc(formatTime(r.observed_at)) + '</span>' : '',
        '  </div>',
        !verified && r.gap ? '  <div class="receipt-gap"><strong>Verification gap:</strong> ' + esc(r.gap) + '</div>' : '',
        r.confirmation ? [
          '  <div class="conf-hero">',
          '    <div>',
          '      <div class="conf-label">Confirmation number</div>',
          '      <div class="conf-code">' + esc(r.confirmation) + '</div>',
          '    </div>',
          '    <button type="button" class="btn btn-secondary btn-sm" id="copy-conf" data-copy="' + esc(r.confirmation) + '">' + ICONS.copy + ' Copy</button>',
          '  </div>'
        ].join('') : '',
        r.answer ? '  <div class="card" style="padding:10px 12px;background:var(--bg-surface)"><div class="conf-label" style="margin-bottom:4px">Grounded answer</div><div style="font-size:14px;font-weight:600">' + esc(typeof r.answer === 'string' ? r.answer : JSON.stringify(r.answer)) + '</div></div>' : '',
        r.evidence_span ? '  <blockquote class="evidence-quote">“' + esc(r.evidence_span) + '”</blockquote>' : '',
        '  <div class="receipt-footer">',
        r.source_url ? '    <span class="source-url">Source: ' + (safeHref(r.source_url) ? '<a href="' + esc(safeHref(r.source_url)) + '" target="_blank" rel="noopener noreferrer">' + esc(r.source_url) + '</a>' : esc(r.source_url)) + '</span>' : '<span></span>',
        '    <div style="display:flex;gap:10px;align-items:center">',
        (r.replay_url && safeHref(r.replay_url)) ? '      <a href="' + esc(safeHref(r.replay_url)) + '" target="_blank" rel="noopener noreferrer" style="font-weight:600">Watch session replay ' + ICONS.ext + '</a>' : '',
        '      <a href="/t/' + esc(encodeURIComponent(detail.id)) + '" target="_blank" rel="noopener noreferrer" style="font-weight:600">Standalone receipt ' + ICONS.ext + '</a>',
        '    </div>',
        '  </div>',
        '</section>'
      ].join('');
    }

    var guidanceHtml = '';
    if (Array.isArray(detail.guidance) && detail.guidance.length > 0) {
      guidanceHtml = [
        '<section class="card">',
        '  <h3 class="panel-title" style="margin-bottom:10px">Owner guidance taught (' + detail.guidance.length + ')</h3>',
        '  <div class="guidance-list">',
        detail.guidance.map(function (g) {
          return '<div class="guidance-item"><span>“' + esc(g.text) + '”</span><span class="mono" style="font-size:11px;color:var(--ink-3);white-space:nowrap">' + esc(formatTime(g.ts)) + '</span></div>';
        }).join(''),
        '  </div>',
        '</section>'
      ].join('');
    }

    var steps = Array.isArray(detail.steps) ? detail.steps : [];
    var stepsHtml = [
      '<section class="card">',
      '  <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px">',
      '    <h3 class="panel-title">Step timeline (' + steps.length + ')</h3>',
      steps.some(function (s) { return s.mode === 'repair'; }) ? '<span class="chip chip-amber">Contains auto-repair</span>' : '',
      '  </div>',
      steps.length ? '<div class="timeline">' + steps.map(function (s, idx) {
        var isRepair = s.mode === 'repair';
        var isErr = s.ok === false;
        var rowCls = 'step-row' + (isRepair ? ' is-repair' : (isErr ? ' is-error' : ' is-ok'));
        return [
          '<div class="' + rowCls + '">',
          '  <div class="step-idx">' + (isErr ? '✕' : (idx + 1)) + '</div>',
          '  <div class="step-body">',
          '    <div class="step-top">',
          '      <span class="step-op">' + esc(s.op) + '</span>',
          isRepair ? '      <span class="chip chip-amber">AUTO-REPAIR</span>' : '',
          '      <span class="step-intent">' + esc(s.intent || '') + '</span>',
          '    </div>',
          s.selector_used ? '    <div><code class="step-selector">' + esc(s.selector_used) + '</code></div>' : '',
          s.error ? '    <div class="step-error">' + esc(s.error) + '</div>' : '',
          s.url_after ? '    <div class="mono" style="font-size:11px;color:var(--ink-3);overflow-wrap:anywhere">→ ' + esc(s.url_after) + '</div>' : '',
          '  </div>',
          '  <div class="step-ms">' + (s.ms !== null && s.ms !== undefined ? esc(s.ms) + ' ms' : '') + '</div>',
          '</div>'
        ].join('');
      }).join('') + '</div>' : '<p class="panel-sub" style="margin:0">No browser steps recorded yet.</p>',
      '</section>'
    ].join('');

    var questionsHtml = '';
    if (Array.isArray(detail.questions) && detail.questions.length > 0) {
      questionsHtml = [
        '<section class="card">',
        '  <h3 class="panel-title" style="margin-bottom:10px">Questions history (' + detail.questions.length + ')</h3>',
        '  <div style="display:flex;flex-direction:column;gap:8px">',
        detail.questions.map(function (q) {
          var ans = q.answer;
          var ansSummary = ans
            ? (ans.text || (typeof ans.option_index === 'number' && q.card && q.card.options && q.card.options[ans.option_index] ? q.card.options[ans.option_index].label : (ans.approved === true ? 'Approved' : (ans.approved === false ? 'Rejected' : 'Answered'))))
            : 'Unanswered';
          return [
            '<div style="padding:9px 11px;border-radius:var(--radius-sm);background:var(--bg-subtle);border:1px solid var(--border-subtle)">',
            '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px">',
            '    <span class="chip">' + esc((q.card && q.card.kind) || 'question') + ' · ' + esc(q.status) + '</span>',
            '    <span class="mono" style="font-size:11px;color:var(--ink-3)">' + esc(formatTime(q.opened_at)) + '</span>',
            '  </div>',
            '  <div style="font-weight:600;font-size:13px;margin-bottom:3px">' + esc((q.card && q.card.question) || '') + '</div>',
            '  <div style="font-size:12.5px;color:var(--emerald)">Answer: ' + esc(ansSummary) + '</div>',
            '</div>'
          ].join('');
        }).join(''),
        '  </div>',
        '</section>'
      ].join('');
    }

    var wasteHtml = detail.waste ? renderWasteCardHtml(detail.waste, 'Task waste report') : '';

    var elapsedVal = (m.seconds !== undefined && m.seconds !== null && !isLive)
      ? esc(formatSeconds(m.seconds))
      : (isLive
        ? '<span data-live-elapsed="' + esc(detail.created_at || Date.now()) + '">' + esc(formatSeconds(m.seconds || ((Date.now() - (detail.created_at || Date.now())) / 1000))) + '</span>'
        : '—');

    container.innerHTML = [
      '<div class="detail-stack">',
      '  <div class="detail-nav">',
      '    <button type="button" class="btn btn-secondary btn-sm" id="back-to-tasks">' + ICONS.back + ' All tasks</button>',
      '    <div style="display:flex;gap:8px;align-items:center">',
      isLive ? '      <button type="button" class="btn btn-danger btn-sm" id="cancel-task">Cancel task</button>' : '',
      '      <button type="button" class="btn btn-ghost btn-sm" id="reload-task-detail">Refresh</button>',
      '    </div>',
      '  </div>',
      viewerHtml,
      receiptHtml,
      '  <section class="card detail-header-card">',
      '    <div class="task-badges">',
      '      <span class="chip ' + stateChipClass(detail.state) + '"><span class="status-dot' + (isLive ? ' pulse' : '') + '"></span>' + esc(stateLabel(detail.state)) + '</span>',
      detail.badge ? '      <span class="chip ' + badgeChipClass(detail.badge) + '">' + esc(detail.badge) + '</span>' : '',
      detail.level ? '      <span class="chip mono ' + levelChipClass(detail.level) + '">' + esc(detail.level) + '</span>' : '',
      detail.skill ? '      <span class="chip mono">' + esc(detail.skill) + (detail.skill_version ? ' v' + esc(detail.skill_version) : '') + '</span>' : '',
      '      <span class="chip mono">attempt #' + esc(detail.attempt || 1) + '</span>',
      '    </div>',
      '    <h2 class="detail-title">' + esc(detail.text) + '</h2>',
      detail.error ? '    <div class="login-error">' + esc(detail.error) + '</div>' : '',
      '    <div class="kpi-strip">',
      '      <div class="kpi-cell"><div class="kpi-label">Elapsed</div><div class="kpi-val">' + elapsedVal + '</div></div>',
      '      <div class="kpi-cell"><div class="kpi-label">Model calls</div><div class="kpi-val">' + esc(m.llm_calls !== undefined && m.llm_calls !== null ? m.llm_calls : '—') + '</div></div>',
      '      <div class="kpi-cell"><div class="kpi-label">Nav steps</div><div class="kpi-val">' + esc(m.nav_steps !== undefined && m.nav_steps !== null ? m.nav_steps : steps.length) + '</div></div>',
      '      <div class="kpi-cell"><div class="kpi-label">Questions</div><div class="kpi-val">' + esc(m.interventions !== undefined && m.interventions !== null ? m.interventions : 0) + '</div></div>',
      '      <div class="kpi-cell"><div class="kpi-label">Repairs</div><div class="kpi-val">' + esc(m.repairs || 0) + '</div></div>',
      '      <div class="kpi-cell"><div class="kpi-label">Model cost</div><div class="kpi-val">' + esc(formatUsd(m.cost_usd)) + '</div></div>',
      '    </div>',
      links.length ? '    <div class="detail-links">' + links.join('') + '</div>' : '',
      '  </section>',
      guidanceHtml,
      stepsHtml,
      questionsHtml,
      wasteHtml,
      '</div>'
    ].join('');

    // Mount or restore live browser iframe without flicker
    if (detail.has_viewer && viewerUrl) {
      var mount = document.getElementById('live-viewer-mount');
      if (mount) {
        if (preservedIframe) {
          mount.innerHTML = '';
          mount.appendChild(preservedIframe);
        } else {
          var safeSrc = safeIframeSrc(viewerUrl);
          if (safeSrc) {
            var iframe = document.createElement('iframe');
            iframe.className = 'viewer-iframe';
            iframe.title = 'Live cloud browser session';
            iframe.setAttribute('allow', 'clipboard-read; clipboard-write');
            iframe.src = safeSrc;
            mount.innerHTML = '';
            mount.appendChild(iframe);
            activeViewerMountedKey = viewerKey;
          }
        }
      }
    } else {
      activeViewerMountedKey = null;
    }

    document.getElementById('back-to-tasks').addEventListener('click', function () {
      state.selectedTaskId = null;
      activeViewerMountedKey = null;
      renderMainContent();
    });

    var reloadBtn = document.getElementById('reload-task-detail');
    if (reloadBtn) reloadBtn.addEventListener('click', function () { loadTaskDetail(taskId, false); });

    var reloadViewerBtn = document.getElementById('reload-viewer');
    if (reloadViewerBtn) {
      reloadViewerBtn.addEventListener('click', function () {
        activeViewerMountedKey = null;
        delete state.taskViewers[taskId];
        fetchTaskViewer(taskId);
      });
    }

    var cancelBtn = document.getElementById('cancel-task');
    if (cancelBtn) {
      cancelBtn.addEventListener('click', async function () {
        cancelBtn.disabled = true;
        try {
          await api('/api/tasks/' + encodeURIComponent(taskId) + '/cancel', { method: 'POST' });
          showToast('Task cancelled');
          await Promise.all([loadTasks(), loadTaskDetail(taskId, true), loadThread()]);
        } catch (err) {
          showToast(err.message || 'Could not cancel task');
          cancelBtn.disabled = false;
        }
      });
    }

    var copyBtn = document.getElementById('copy-conf');
    if (copyBtn) {
      copyBtn.addEventListener('click', function () {
        var val = copyBtn.getAttribute('data-copy');
        if (navigator.clipboard && val) {
          navigator.clipboard.writeText(val).then(function () {
            showToast('Copied ' + val);
          }).catch(function () {});
        }
      });
    }

    var jumpSkillBtn = document.getElementById('jump-to-skill');
    if (jumpSkillBtn && detail.skill) {
      jumpSkillBtn.addEventListener('click', function () {
        state.selectedSkillName = detail.skill;
        switchPanel('skills');
        loadSkillDetail(detail.skill, false);
      });
    }
  }

  // ------------------------------------------------------------------ Skills Panel
  var LADDER_STEPS = [
    { code: 'L0', name: 'Explore' },
    { code: 'L1', name: 'Guided' },
    { code: 'L2', name: 'Compiled' },
    { code: 'L3', name: 'Trusted' }
  ];

  function ladderRank(level) {
    var idx = ['L0', 'L1', 'L2', 'L3'].indexOf(level);
    return idx === -1 ? 0 : idx;
  }

  function renderLadderHtml(level) {
    var rank = ladderRank(level || 'L0');
    return '<div class="ladder" role="list" aria-label="Learning ladder level ' + esc(level || 'L0') + '">' +
      LADDER_STEPS.map(function (st, idx) {
        var cls = 'ladder-step';
        if (idx < rank) cls += ' passed';
        if (idx === rank) cls += ' current lvl-' + st.code;
        return [
          '<div class="' + cls + '" role="listitem">',
          '  <span class="ladder-code">' + st.code + (idx < rank ? ' ✓' : '') + '</span>',
          '  <span class="ladder-name">' + st.name + '</span>',
          '</div>'
        ].join('');
      }).join('') +
      '</div>';
  }

  function renderSkillsPanel(container) {
    if (!state.skills.length) {
      container.innerHTML = [
        '<div class="empty-state">',
        '  <h3>No compiled skills yet</h3>',
        '  <p>Once Continuum finishes a verified Explore or Guided run, it compiles the process into a reusable Python skill here.</p>',
        '</div>'
      ].join('');
      return;
    }

    var cardsHtml = '<div class="skill-selector-grid">' + state.skills.map(function (sk) {
      var selected = sk.name === state.selectedSkillName;
      var stats = sk.stats || {};
      var speedup = (stats.first_seconds > 0 && stats.last_seconds > 0)
        ? (stats.first_seconds / stats.last_seconds).toFixed(1) + '× faster'
        : null;
      return [
        '<article class="card card-interactive' + (selected ? ' selected' : '') + '" data-select-skill="' + esc(sk.name) + '" tabindex="0" role="button">',
        '  <div class="skill-card-head">',
        '    <h3 class="skill-name">' + esc(sk.name) + '</h3>',
        '    <span class="chip mono ' + levelChipClass(sk.level) + '">' + esc(sk.level || 'L2') + ' · v' + esc(sk.active_version || 1) + '</span>',
        '  </div>',
        '  <p class="skill-trigger">' + esc(sk.trigger || '') + '</p>',
        renderLadderHtml(sk.level || 'L2'),
        '  <div class="task-metrics-row">',
        '    <span class="metric-inline">Site <strong>' + esc(sk.site || '—') + '</strong></span>',
        '    <span class="metric-inline">Verified <strong>' + esc(stats.verified || 0) + '/' + esc(stats.runs || 0) + '</strong></span>',
        speedup ? '    <span class="chip chip-emerald">' + esc(speedup) + '</span>' : '',
        '  </div>',
        '</article>'
      ].join('');
    }).join('') + '</div>';

    var activeCard = state.skills.find(function (s) { return s.name === state.selectedSkillName; }) || state.skills[0];
    var detail = activeCard ? state.skillDetails[activeCard.name] : null;
    var detailHtml = '';

    if (activeCard && !detail) {
      detailHtml = '<div class="card"><p class="panel-sub" style="margin:0">Loading skill versions and diff…</p></div>';
    } else if (activeCard && detail) {
      detailHtml = renderSkillDetailHtml(activeCard, detail);
    }

    container.innerHTML = cardsHtml + detailHtml;

    container.querySelectorAll('[data-select-skill]').forEach(function (el) {
      el.addEventListener('click', function () {
        var name = el.getAttribute('data-select-skill');
        state.selectedSkillName = name;
        state.learningSkillName = name;
        renderMainContent();
        if (!state.skillDetails[name]) {
          loadSkillDetail(name, false);
        }
      });
    });

    bindSkillDetailEvents(activeCard, detail);
  }

  function renderSkillDetailHtml(card, detail) {
    var versions = Array.isArray(detail.versions) ? detail.versions : [];
    var selVerNum = state.selectedSkillVersion[card.name];
    var selVer = versions.find(function (v) { return v.version === selVerNum; }) || versions[0] || null;
    var hasDiff = Boolean(detail.diff && detail.diff.unified);
    var activeTab = state.skillCodeTab;
    if (activeTab === 'diff' && !hasDiff) activeTab = 'code';

    var paramsProps = (card.params && card.params.properties) ? Object.keys(card.params.properties) : [];

    var versionsHtml = versions.map(function (v) {
      var isSel = selVer && v.version === selVer.version;
      return [
        '<button type="button" class="version-pill' + (isSel ? ' selected' : '') + '" data-skill-ver="' + esc(v.version) + '">',
        '  <span class="mono">v' + esc(v.version) + '</span>',
        '  <span class="chip ' + skillStatusClass(v.status) + '">' + esc(v.status) + '</span>',
        v.level ? '  <span class="chip mono ' + levelChipClass(v.level) + '">' + esc(v.level) + '</span>' : '',
        '</button>'
      ].join('');
    }).join('');

    var codeContentHtml = '';
    if (activeTab === 'diff' && hasDiff) {
      codeContentHtml = renderDiffHtml(detail.diff.unified);
    } else if (activeTab === 'yaml' && selVer && selVer.skill_yaml) {
      var yamlText = typeof selVer.skill_yaml === 'string' ? selVer.skill_yaml : JSON.stringify(selVer.skill_yaml, null, 2);
      codeContentHtml = renderCodeLinesHtml(yamlText);
    } else {
      codeContentHtml = renderCodeLinesHtml((selVer && selVer.code) || '# No code recorded for this version.');
    }

    var evalResultHtml = '';
    if (detail.eval) {
      var evUrl = safeHref(detail.eval.url);
      evalResultHtml = [
        '<div class="eval-result-box">',
        '  <span><strong>Eval:</strong> ' + esc(detail.eval.summary || (detail.eval.ok ? 'Passed' : 'Completed')) + '</span>',
        evUrl ? '  <a href="' + esc(evUrl) + '" target="_blank" rel="noopener noreferrer" style="font-weight:600">Open TraceRoot Eval ' + ICONS.ext + '</a>' : '',
        '</div>'
      ].join('');
    }

    var guidanceHtml = '';
    if (Array.isArray(detail.guidance) && detail.guidance.length > 0) {
      guidanceHtml = [
        '<section class="card">',
        '  <h3 class="panel-title" style="margin-bottom:8px">Owner-taught guidance compiled into code</h3>',
        '  <div class="guidance-list">',
        detail.guidance.map(function (g) {
          return '<div class="guidance-item"><span>“' + esc(g.text) + '”</span><span class="mono" style="font-size:11px;color:var(--ink-3)">' + esc(g.id || '') + '</span></div>';
        }).join(''),
        '  </div>',
        '</section>'
      ].join('');
    }

    return [
      '<div class="skill-detail-grid">',
      '  <section class="card">',
      '    <div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-bottom:10px">',
      '      <div>',
      '        <h2 class="detail-title mono" style="margin-bottom:4px">' + esc(card.name) + '</h2>',
      '        <div class="panel-sub">' + esc(card.trigger || '') + '</div>',
      '      </div>',
      '      <div style="display:flex;gap:8px;flex-wrap:wrap">',
      '        <button type="button" class="btn btn-primary btn-sm" id="run-skill-eval"' + (state.evalRunning[card.name] ? ' disabled' : '') + '>' + (state.evalRunning[card.name] ? 'Evaluating…' : ('Evaluate v' + esc(card.active_version || 1) + ' vs explore')) + '</button>',
      '        <button type="button" class="btn btn-secondary btn-sm" id="jump-to-learning">Learning chart →</button>',
      '      </div>',
      '    </div>',
      paramsProps.length ? '    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px"><span class="panel-sub">Params:</span>' + paramsProps.map(function (p) { return '<span class="chip mono">' + esc(p) + '</span>'; }).join('') + '</div>' : '',
      '    <div class="version-strip">' + versionsHtml + '</div>',
      evalResultHtml,
      '  </section>',
      '  <section class="card">',
      '    <div class="code-toolbar">',
      '      <div class="tab-group">',
      hasDiff ? '        <button type="button" class="tab-btn" data-code-tab="diff" aria-selected="' + (activeTab === 'diff') + '">Diff v' + esc(detail.diff.from) + ' → v' + esc(detail.diff.to) + '</button>' : '',
      '        <button type="button" class="tab-btn" data-code-tab="code" aria-selected="' + (activeTab === 'code') + '">Code v' + esc(selVer ? selVer.version : 1) + '</button>',
      (selVer && selVer.skill_yaml) ? '        <button type="button" class="tab-btn" data-code-tab="yaml" aria-selected="' + (activeTab === 'yaml') + '">Skill Spec</button>' : '',
      '      </div>',
      '      <div style="display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--ink-3)">',
      '        <span class="chip chip-amber"># guidance = Owner-taught</span>',
      (selVer && selVer.learned_from && selVer.learned_from.task_id) ? '        <button type="button" class="msg-task-link" data-open-learned="' + esc(selVer.learned_from.task_id) + '">Learned from ' + esc(selVer.learned_from.task_id.slice(0, 14)) + '</button>' : '',
      '      </div>',
      '    </div>',
      '    <div class="code-frame" role="region" aria-label="Skill code viewer">' + codeContentHtml + '</div>',
      '  </section>',
      guidanceHtml,
      '  <div class="two-col-cards">',
      renderValidationCardHtml(selVer),
      renderWasteCardHtml(detail.waste_report, 'What I wasted last time'),
      '  </div>',
      '</div>'
    ].join('');
  }

  function formatCodeLineText(line) {
    var m = line.match(/^(.*?)(#\s*guidance.*)$/i);
    if (m) {
      return esc(m[1]) + '<span class="guidance-tag">Owner-taught</span> ' + esc(m[2]);
    }
    return esc(line);
  }

  function renderDiffHtml(unified) {
    var lines = String(unified || '').split('\n');
    return lines.map(function (line, idx) {
      var cls = 'code-line';
      if (line.indexOf('+++') === 0 || line.indexOf('---') === 0 || line.indexOf('@@') === 0) {
        cls += ' diff-hunk';
      } else if (line.charAt(0) === '+') {
        cls += ' diff-add';
      } else if (line.charAt(0) === '-') {
        cls += ' diff-del';
      }
      var hasGuidance = /#\s*guidance/i.test(line);
      if (hasGuidance) cls += ' is-guidance';
      return '<div class="' + cls + '"><span class="code-gutter">' + (idx + 1) + '</span><span class="code-text">' + formatCodeLineText(line) + '</span></div>';
    }).join('');
  }

  function renderCodeLinesHtml(code) {
    var lines = String(code || '').split('\n');
    return lines.map(function (line, idx) {
      var hasGuidance = /#\s*guidance/i.test(line);
      var cls = 'code-line' + (hasGuidance ? ' is-guidance' : '');
      return '<div class="' + cls + '"><span class="code-gutter">' + (idx + 1) + '</span><span class="code-text">' + formatCodeLineText(line) + '</span></div>';
    }).join('');
  }

  function renderValidationCardHtml(ver) {
    var val = ver && ver.validation;
    if (!val) {
      return '<section class="card"><h3 class="panel-title" style="margin-bottom:8px">Dry-run validation</h3><p class="panel-sub" style="margin:0">No validation data for this version.</p></section>';
    }
    var passed = val.passed !== undefined ? Boolean(val.passed) : (val.ok !== undefined ? Boolean(val.ok) : (ver.status === 'active' || ver.status === 'retired'));
    var kvEntries = [];
    if (val.cases_passed !== undefined && val.cases_total !== undefined) {
      kvEntries.push({ k: 'Eval cases', v: val.cases_passed + ' / ' + val.cases_total });
    }
    if (val.nav_llm_calls !== undefined) kvEntries.push({ k: 'Nav LLM calls', v: String(val.nav_llm_calls) });
    if (val.repairs !== undefined) kvEntries.push({ k: 'Repairs', v: String(val.repairs) });
    if (val.commit_matches !== undefined) kvEntries.push({ k: 'Commit match', v: val.commit_matches ? 'Yes' : 'No' });

    // Fallback for any scalar fields not already shown
    if (!kvEntries.length && typeof val === 'object') {
      Object.keys(val).forEach(function (k) {
        if (k === 'summary' || k === 'reason' || k === 'error' || k === 'passed' || k === 'ok') return;
        var v = val[k];
        if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') {
          kvEntries.push({ k: k.replace(/_/g, ' '), v: String(v) });
        }
      });
    }

    return [
      '<section class="card">',
      '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px">',
      '    <h3 class="panel-title">Validation (v' + esc(ver.version) + ')</h3>',
      '    <span class="chip ' + (passed ? 'chip-emerald' : 'chip-crimson') + '">' + (passed ? '✓ Passed dry-run' : '✕ Rejected') + '</span>',
      '  </div>',
      (val.summary || val.reason || val.error) ? '<p style="margin:0 0 10px;font-size:13px;color:' + (passed ? 'var(--ink-2)' : 'var(--crimson)') + '">' + esc(val.summary || val.reason || val.error) + '</p>' : '',
      kvEntries.length ? '<div class="kv-grid">' + kvEntries.map(function (kv) {
        return '<div class="kv-box"><div class="kv-k">' + esc(kv.k) + '</div><div class="kv-v">' + esc(kv.v) + '</div></div>';
      }).join('') + '</div>' : '',
      '</section>'
    ].join('');
  }

  function renderWasteCardHtml(waste, title) {
    if (!waste || typeof waste !== 'object') {
      return '<section class="card"><h3 class="panel-title" style="margin-bottom:8px">' + esc(title) + '</h3><p class="panel-sub" style="margin:0">No waste report recorded.</p></section>';
    }

    var scalarPairs = [];
    var nestedBlocks = [];
    var labels = {
      repeated_fingerprints: 'Repeated pages',
      failed_executes: 'Failed actions',
      backtracks: 'Backtracks',
      wasted_seconds: 'Wasted time',
      total_wasted_steps: 'Wasted steps'
    };

    Object.keys(waste).forEach(function (k) {
      var v = waste[k];
      if (v === null || v === undefined) return;
      if (typeof v === 'number' || typeof v === 'string' || typeof v === 'boolean') {
        var displayVal = (k.indexOf('seconds') !== -1 && typeof v === 'number') ? formatSeconds(v) : String(v);
        scalarPairs.push({ k: labels[k] || k.replace(/_/g, ' '), v: displayVal });
      } else if (typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length > 0) {
        nestedBlocks.push({ title: k.replace(/_/g, ' '), obj: v });
      }
    });

    return [
      '<section class="card">',
      '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px">',
      '    <h3 class="panel-title">' + esc(title) + '</h3>',
      '    <span class="chip chip-amber">Trace analysis</span>',
      '  </div>',
      scalarPairs.length ? '<div class="kv-grid" style="margin-bottom:10px">' + scalarPairs.map(function (kv) {
        return '<div class="kv-box"><div class="kv-k">' + esc(kv.k) + '</div><div class="kv-v">' + esc(kv.v) + '</div></div>';
      }).join('') + '</div>' : '',
      nestedBlocks.map(function (blk) {
        return [
          '<div style="margin-top:8px">',
          '  <div style="font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.04em;color:var(--ink-3);margin-bottom:4px">' + esc(blk.title) + '</div>',
          '  <div style="display:flex;flex-wrap:wrap;gap:6px">',
          Object.keys(blk.obj).map(function (subK) {
            var subV = blk.obj[subK];
            var formatted = blk.title.indexOf('seconds') !== -1 && typeof subV === 'number' ? formatSeconds(subV) : String(subV);
            return '<span class="chip mono">' + esc(subK) + ': ' + esc(formatted) + '</span>';
          }).join(''),
          '  </div>',
          '</div>'
        ].join('');
      }).join(''),
      '</section>'
    ].join('');
  }

  function bindSkillDetailEvents(card, detail) {
    if (!card || !detail) return;
    document.querySelectorAll('[data-skill-ver]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.selectedSkillVersion[card.name] = Number(btn.getAttribute('data-skill-ver'));
        if (state.skillCodeTab === 'diff') state.skillCodeTab = 'code';
        renderMainContent();
      });
    });

    document.querySelectorAll('[data-code-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.skillCodeTab = btn.getAttribute('data-code-tab');
        renderMainContent();
      });
    });

    var evalBtn = document.getElementById('run-skill-eval');
    if (evalBtn) {
      evalBtn.addEventListener('click', async function () {
        state.evalRunning[card.name] = true;
        renderMainContent();
        try {
          var res = await api('/api/skills/' + encodeURIComponent(card.name) + '/eval', { method: 'POST' });
          if (state.skillDetails[card.name]) {
            state.skillDetails[card.name].eval = res;
          }
          showToast(res.summary || 'Evaluation complete');
        } catch (err) {
          showToast(err.message || 'Evaluation failed');
        } finally {
          state.evalRunning[card.name] = false;
          renderMainContent();
        }
      });
    }

    var jumpLearnBtn = document.getElementById('jump-to-learning');
    if (jumpLearnBtn) {
      jumpLearnBtn.addEventListener('click', function () {
        state.learningSkillName = card.name;
        switchPanel('learning');
        loadRuns(card.name);
      });
    }

    document.querySelectorAll('[data-open-learned]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        openTaskDetail(btn.getAttribute('data-open-learned'));
      });
    });
  }

  // ------------------------------------------------------------------ Learning Panel
  function renderLearningPanel(container) {
    if (!state.skills.length) {
      container.innerHTML = [
        '<div class="empty-state">',
        '  <h3>Learning curve appears after your first skill</h3>',
        '  <p>Run a chore twice to compare Run 1 (Explore) against Run N (Compiled Replay) in seconds, model calls, and questions asked.</p>',
        '</div>'
      ].join('');
      return;
    }

    var skillName = state.learningSkillName || state.skills[0].name;
    state.learningSkillName = skillName;
    var runsPayload = state.runsBySkill[skillName];

    var skillPillsHtml = state.skills.map(function (sk) {
      return '<button type="button" class="filter-pill' + (sk.name === skillName ? ' active' : '') + '" data-learn-skill="' + esc(sk.name) + '">' + esc(sk.name) + ' (' + esc(sk.level || 'L2') + ')</button>';
    }).join('');

    if (!runsPayload) {
      container.innerHTML = '<div class="section-bar"><div class="filter-pills">' + skillPillsHtml + '</div></div><div class="card"><p class="panel-sub" style="margin:0">Loading runs for ' + esc(skillName) + '…</p></div>';
      loadRuns(skillName);
      return;
    }

    var allRuns = runsPayload.runs || [];
    var realRuns = allRuns.filter(function (r) { return r.mode !== 'dry_run'; });
    var visibleRuns = state.showDryRuns ? allRuns : (realRuns.length ? realRuns : allRuns);
    var first = runsPayload.first || visibleRuns[0] || null;
    var latest = runsPayload.latest || visibleRuns[visibleRuns.length - 1] || null;
    var skillDetail = state.skillDetails[skillName];
    var evalUrl = skillDetail && skillDetail.eval && safeHref(skillDetail.eval.url);

    // Hero callout math
    var heroHeadline = 'Baseline recorded';
    var heroBits = [];
    if (first && latest && first.id !== latest.id) {
      var parts = [];
      if (first.seconds > 0 && latest.seconds > 0) {
        var factor = first.seconds / latest.seconds;
        var pctTime = Math.round(((first.seconds - latest.seconds) / first.seconds) * 100);
        parts.push(factor >= 1.2 ? (factor.toFixed(1) + '× faster') : (pctTime + '% faster'));
        heroBits.push('Time: <strong>' + esc(formatSeconds(first.seconds)) + ' → ' + esc(formatSeconds(latest.seconds)) + '</strong> (' + (pctTime >= 0 ? '-' : '+') + Math.abs(pctTime) + '%)');
      }
      if (first.llm_calls > 0) {
        var pctLlm = Math.round(((first.llm_calls - (latest.llm_calls || 0)) / first.llm_calls) * 100);
        heroBits.push('Model calls: <strong>' + esc(first.llm_calls) + ' → ' + esc(latest.llm_calls || 0) + '</strong> (' + (pctLlm >= 0 ? '-' : '+') + Math.abs(pctLlm) + '%)');
      }
      var qLatest = latest.interventions || 0;
      parts.push(qLatest + (qLatest === 1 ? ' question' : ' questions'));
      heroBits.push('Questions: <strong>' + esc(first.interventions || 0) + ' → ' + esc(qLatest) + '</strong>');
      if (first.cost_usd > 0) {
        heroBits.push('Cost: <strong>' + esc(formatUsd(first.cost_usd)) + ' → ' + esc(formatUsd(latest.cost_usd || 0)) + '</strong>');
      }
      heroHeadline = parts.join(', ');
    } else if (first) {
      heroHeadline = formatSeconds(first.seconds) + ', ' + (first.llm_calls || 0) + ' model calls';
      heroBits.push('Run this skill again to measure Run 1 vs Run N improvement.');
    }

    var compareHtml = (first && latest) ? [
      '<div class="compare-grid">',
      renderCompareCardHtml('Duration (seconds)', first.seconds || 0, latest.seconds || 0, function (v) { return formatSeconds(v); }, true),
      renderCompareCardHtml('Model calls', first.llm_calls || 0, latest.llm_calls || 0, function (v) { return String(v); }, true),
      renderCompareCardHtml('Questions asked', first.interventions || 0, latest.interventions || 0, function (v) { return String(v); }, true),
      '</div>'
    ].join('') : '';

    var sparkHtml = renderSparklineCardHtml(visibleRuns);
    var tableHtml = renderRunsTableHtml(visibleRuns);

    container.innerHTML = [
      '<div class="section-bar">',
      '  <div class="filter-pills">' + skillPillsHtml + '</div>',
      '  <label style="display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--ink-2);cursor:pointer">',
      '    <input type="checkbox" id="toggle-dry-runs"' + (state.showDryRuns ? ' checked' : '') + ' /> Show dry-run validations',
      '  </label>',
      '</div>',
      '<section class="hero-learning" aria-label="Learning improvement summary">',
      '  <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px">',
      '    <span class="hero-eyebrow">Run 1 Explore → Latest Compiled Replay · ' + esc(skillName) + '</span>',
      evalUrl ? '    <a class="btn btn-secondary btn-sm" href="' + esc(evalUrl) + '" target="_blank" rel="noopener noreferrer">TraceRoot Eval ' + ICONS.ext + '</a>' : '',
      '  </div>',
      '  <h2 class="hero-headline">' + esc(heroHeadline) + '</h2>',
      heroBits.length ? '  <div class="hero-substats">' + heroBits.map(function (b) { return '<span>' + b + '</span>'; }).join('') + '</div>' : '',
      '</section>',
      compareHtml,
      sparkHtml,
      tableHtml
    ].join('');

    container.querySelectorAll('[data-learn-skill]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var name = btn.getAttribute('data-learn-skill');
        state.learningSkillName = name;
        if (!state.runsBySkill[name]) {
          loadRuns(name);
        }
        renderMainContent();
      });
    });

    var dryToggle = document.getElementById('toggle-dry-runs');
    if (dryToggle) {
      dryToggle.addEventListener('change', function () {
        state.showDryRuns = dryToggle.checked;
        renderMainContent();
      });
    }

    container.querySelectorAll('[data-spark-metric]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.sparkMetric = btn.getAttribute('data-spark-metric');
        renderMainContent();
      });
    });

    container.querySelectorAll('[data-run-task]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        openTaskDetail(btn.getAttribute('data-run-task'));
      });
    });
  }

  function renderCompareCardHtml(title, v1, vN, fmt, lowerIsBetter) {
    var maxV = Math.max(v1, vN, 1);
    var p1 = Math.round((v1 / maxV) * 100);
    var pN = Math.round((vN / maxV) * 100);
    var deltaChip = '';
    if (v1 > 0) {
      var diffPct = Math.round(((v1 - vN) / v1) * 100);
      if (diffPct > 0 && lowerIsBetter) {
        deltaChip = '<span class="chip chip-emerald">-' + diffPct + '%</span>';
      } else if (diffPct < 0) {
        deltaChip = '<span class="chip chip-amber">+' + Math.abs(diffPct) + '%</span>';
      } else {
        deltaChip = '<span class="chip">0%</span>';
      }
    } else if (vN === 0) {
      deltaChip = '<span class="chip chip-emerald">0</span>';
    }

    return [
      '<section class="card compare-card">',
      '  <div class="compare-head">',
      '    <h3 class="compare-title">' + esc(title) + '</h3>',
      '    ' + deltaChip,
      '  </div>',
      '  <div class="bar-row">',
      '    <div class="bar-meta"><span style="color:var(--ink-2)">Run 1 (Explore)</span><strong class="mono">' + esc(fmt(v1)) + '</strong></div>',
      '    <div class="bar-track"><div class="bar-fill first' + (v1 === 0 ? ' zero' : '') + '" style="width:' + p1 + '%"></div></div>',
      '  </div>',
      '  <div class="bar-row">',
      '    <div class="bar-meta"><span style="color:var(--emerald);font-weight:600">Latest</span><strong class="mono" style="color:var(--emerald)">' + esc(fmt(vN)) + '</strong></div>',
      '    <div class="bar-track"><div class="bar-fill latest' + (vN === 0 ? ' zero' : '') + '" style="width:' + pN + '%"></div></div>',
      '  </div>',
      '</section>'
    ].join('');
  }

  function renderSparklineCardHtml(runs) {
    var metrics = [
      { key: 'seconds', label: 'Seconds', fmt: formatSeconds },
      { key: 'llm_calls', label: 'Model calls', fmt: function (v) { return String(v); } },
      { key: 'interventions', label: 'Questions', fmt: function (v) { return String(v); } },
      { key: 'nav_steps', label: 'Nav steps', fmt: function (v) { return String(v); } }
    ];
    var activeM = metrics.find(function (m) { return m.key === state.sparkMetric; }) || metrics[0];

    var toggles = metrics.map(function (m) {
      return '<button type="button" class="tab-btn" data-spark-metric="' + m.key + '" aria-selected="' + (m.key === activeM.key) + '">' + m.label + '</button>';
    }).join('');

    if (!runs.length) {
      return '<section class="card spark-card"><p class="panel-sub" style="margin:0">No runs to plot yet.</p></section>';
    }

    var W = 680;
    var H = 180;
    var padL = 44;
    var padR = 24;
    var padT = 22;
    var padB = 34;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;

    var vals = runs.map(function (r) { return Number(r[activeM.key] || 0); });
    var maxVal = Math.max.apply(null, vals.concat([1]));

    var pts = runs.map(function (r, idx) {
      var x = runs.length === 1 ? (padL + plotW / 2) : (padL + (idx / (runs.length - 1)) * plotW);
      var v = Number(r[activeM.key] || 0);
      var y = padT + plotH - (v / maxVal) * plotH;
      return { x: x, y: y, v: v, run: r, idx: idx };
    });

    var polyLine = pts.map(function (p) { return p.x.toFixed(1) + ',' + p.y.toFixed(1); }).join(' ');
    var areaPath = pts.length > 1
      ? ('M ' + pts[0].x.toFixed(1) + ' ' + (padT + plotH) + ' L ' + pts.map(function (p) { return p.x.toFixed(1) + ' ' + p.y.toFixed(1); }).join(' L ') + ' L ' + pts[pts.length - 1].x.toFixed(1) + ' ' + (padT + plotH) + ' Z')
      : '';

    var gridLines = [0, 0.5, 1].map(function (frac) {
      var y = padT + plotH - frac * plotH;
      var label = activeM.key === 'seconds' ? (maxVal * frac).toFixed(0) + 's' : Math.round(maxVal * frac);
      return '<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '" stroke="var(--border-subtle)" stroke-dasharray="3 3" />' +
        '<text x="' + (padL - 8) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end" fill="var(--ink-3)" font-size="11" font-family="var(--font-mono)">' + esc(label) + '</text>';
    }).join('');

    var dots = pts.map(function (p) {
      var color = p.run.mode === 'explore' ? 'var(--amber)' : (p.run.mode === 'dry_run' ? 'var(--ink-3)' : 'var(--emerald)');
      var lbl = 'R' + (p.idx + 1) + (p.run.skill_version ? ' v' + p.run.skill_version : '');
      return [
        '<g>',
        '  <circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="5.5" fill="' + color + '" stroke="var(--bg-surface)" stroke-width="2">',
        '    <title>Run #' + (p.idx + 1) + ' (' + esc(p.run.mode) + '): ' + esc(activeM.fmt(p.v)) + '</title>',
        '  </circle>',
        '  <text x="' + p.x.toFixed(1) + '" y="' + Math.max(13, p.y - 10).toFixed(1) + '" text-anchor="middle" fill="var(--ink-1)" font-size="11" font-weight="600" font-family="var(--font-mono)">' + esc(activeM.fmt(p.v)) + '</text>',
        '  <text x="' + p.x.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle" fill="var(--ink-3)" font-size="10.5" font-family="var(--font-mono)">' + esc(lbl) + '</text>',
        '</g>'
      ].join('');
    }).join('');

    return [
      '<section class="card spark-card">',
      '  <div class="code-toolbar">',
      '    <h3 class="panel-title">Per-run progression</h3>',
      '    <div class="tab-group">' + toggles + '</div>',
      '  </div>',
      '  <svg class="spark-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Per-run ' + esc(activeM.label) + ' chart">',
      '    <defs><linearGradient id="sparkGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--accent)" stop-opacity="0.22"/><stop offset="100%" stop-color="var(--accent)" stop-opacity="0.01"/></linearGradient></defs>',
      gridLines,
      areaPath ? '<path d="' + areaPath + '" fill="url(#sparkGrad)" />' : '',
      pts.length > 1 ? '<polyline points="' + polyLine + '" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />' : '',
      dots,
      '  </svg>',
      '</section>'
    ].join('');
  }

  function renderRunsTableHtml(runs) {
    if (!runs.length) return '';
    return [
      '<section class="card">',
      '  <h3 class="panel-title" style="margin-bottom:10px">Runs ledger (' + runs.length + ')</h3>',
      '  <div class="table-scroll">',
      '    <table class="data-table">',
      '      <thead><tr>',
      '        <th>Run</th><th>Mode</th><th>Ver</th><th>Proof</th><th>Seconds</th><th>LLM calls</th><th>Steps</th><th>Qs</th><th>Repairs</th><th>Cost</th><th>Links</th>',
      '      </tr></thead>',
      '      <tbody>',
      runs.map(function (r, idx) {
        var modeCls = r.mode === 'explore' ? 'chip-amber' : (r.mode === 'replay' ? 'chip-emerald' : '');
        var proofHtml = r.verified === true ? '<span class="chip chip-emerald">✓ Verified</span>' : (r.verified === false ? '<span class="chip chip-amber">⚠ Unverified</span>' : '—');
        var traceHref = safeHref(r.trace_url);
        return [
          '<tr>',
          '  <td class="mono">#' + (idx + 1) + ' <span style="color:var(--ink-3)">' + esc(formatTime(r.created_at)) + '</span></td>',
          '  <td><span class="chip ' + modeCls + '">' + esc(r.mode) + '</span></td>',
          '  <td class="mono">' + (r.skill_version ? ('v' + esc(r.skill_version)) : '—') + '</td>',
          '  <td>' + proofHtml + '</td>',
          '  <td class="mono"><strong>' + esc(formatSeconds(r.seconds)) + '</strong></td>',
          '  <td class="mono">' + esc(r.llm_calls !== undefined ? r.llm_calls : '—') + '</td>',
          '  <td class="mono">' + esc(r.nav_steps !== undefined ? r.nav_steps : '—') + '</td>',
          '  <td class="mono">' + esc(r.interventions || 0) + '</td>',
          '  <td class="mono">' + esc(r.repairs || 0) + '</td>',
          '  <td class="mono">' + esc(formatUsd(r.cost_usd)) + '</td>',
          '  <td>',
          r.task_id ? '<button type="button" class="msg-task-link" data-run-task="' + esc(r.task_id) + '" style="margin-right:8px">Task</button>' : '',
          traceHref ? '<a href="' + esc(traceHref) + '" target="_blank" rel="noopener noreferrer" style="font-size:12px;font-weight:600">Trace ' + ICONS.ext + '</a>' : '',
          '  </td>',
          '</tr>'
        ].join('');
      }).join(''),
      '      </tbody>',
      '    </table>',
      '  </div>',
      '</section>'
    ].join('');
  }

  // ------------------------------------------------------------------ Boot
  async function boot() {
    try {
      await loadMe();
    } catch (e) {
      state.me = { authed: false, warnings: ['Could not reach backend (/api/me): ' + (e.message || 'network error')], vertical: { name: 'Continuum', pitch: '' }, browser: 'notte', tracing: false };
    }
    state.booted = true;
    renderApp();

    if (state.me && state.me.authed) {
      await loadAllAuthenticatedData();
      connectStream();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
