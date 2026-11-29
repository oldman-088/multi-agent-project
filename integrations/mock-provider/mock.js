/**
 * Mock AI provider behaviour (SPEC §6 Phase 1.2).
 *
 * Drives the visible UI exactly as a real provider would: the send button reads the
 * textarea, shows the generating spinner, streams tokens into `.assistant-reply`, then
 * hides the spinner. The userscript under test never gets a shortcut — it must use
 * the same selectors an adapter would.
 *
 * Failure modes are switchable at runtime (`window.MockProvider.setFailure`) or from
 * the URL (`?failure=session_expired`), because the bridge tests need every one.
 *
 * Everything here is synchronous DOM work plus timers; there is no network access.
 */
(function () {
  'use strict';

  const STREAM_TOKENS = [
    'Assistant response ',
    'via browser session: ',
    'the userscript ',
    'submitted this prompt ',
    'through the visible UI ',
    'and streamed the reply back. ',
  ];

  const $ = (id) => document.getElementById(id);

  const state = {
    failure: '',
    generating: false,
    timers: [],
    lastPrompt: '',
    prUrl: null,
    tokenIntervalMs: 40,
  };

  function clearTimers() {
    for (const timer of state.timers) clearInterval(timer);
    state.timers = [];
  }

  function setVisible(id, visible) {
    const node = $(id);
    if (node) node.hidden = !visible;
  }

  function hideAllBanners() {
    for (const id of [
      'session-expired-banner',
      'rate-limit-banner',
      'tool-limit-banner',
      'error-banner',
      'manual-verification-wall',
      'login-wall',
      'captcha-challenge',
    ]) {
      setVisible(id, false);
    }
  }

  function applyFailure(failure) {
    state.failure = failure;
    hideAllBanners();
    setVisible('agent-mode', false);
    switch (failure) {
      case 'session_expired':
        setVisible('session-expired-banner', true);
        break;
      case 'rate_limited':
        setVisible('rate-limit-banner', true);
        break;
      case 'tool_limit':
        setVisible('tool-limit-banner', true);
        break;
      case 'manual_verification':
        setVisible('manual-verification-wall', true);
        break;
      case 'layout_change':
        // A provider redesign: the input id changes, so the adapter's selector misses.
        document.getElementById('prompt-textarea')?.setAttribute('id', 'prompt-input-v2');
        break;
      case 'page_reload':
        // Simulated below: the page reloads itself mid-stream.
        break;
      default:
        break;
    }
  }

  function stopGeneration() {
    state.generating = false;
    clearTimers();
    setVisible('generating-spinner', false);
    setVisible('stop-button', false);
  }

  function finishGeneration() {
    state.generating = false;
    clearTimers();
    setVisible('generating-spinner', false);
    setVisible('stop-button', false);
    setVisible('agent-mode', true);
    setVisible('keep-working-btn', true);
  }

  function streamReply(prompt) {
    const reply = $('assistant-reply');
    if (!reply) return;
    reply.textContent = '';
    state.generating = true;
    setVisible('generating-spinner', true);
    setVisible('stop-button', true);

    const text = STREAM_TOKENS.join('') + `"${prompt.slice(0, 80)}"`;
    let index = 0;
    const interval = setInterval(() => {
      if (!state.generating) return;
      index += 1;
      reply.textContent = text.slice(0, Math.max(1, Math.round((index / 6) * text.length)));
      if (index >= 6) {
        reply.textContent = text;
        finishGeneration();
        return;
      }
      if (state.failure === 'page_reload' && index === 3) {
        // Mid-stream reload: the userscript must report UNCERTAIN_SUBMISSION and must
        // never resubmit on its own.
        stopGeneration();
        window.dispatchEvent(new CustomEvent('mock:reloading-mid-stream'));
        return;
      }
    }, state.tokenIntervalMs);
    state.timers.push(interval);
  }

  function submit() {
    const input = document.getElementById('prompt-textarea');
    if (!input || state.generating) return;
    const prompt = input.value;
    state.lastPrompt = prompt;
    hideAllBanners();
    if (state.failure === 'session_expired' || state.failure === 'rate_limited' || state.failure === 'tool_limit') {
      applyFailure(state.failure);
      return;
    }
    if (state.failure === 'manual_verification') {
      applyFailure(state.failure);
      return;
    }
    streamReply(prompt);
  }

  function keepWorking() {
    setVisible('create-pr-btn', true);
  }

  function createPr() {
    const repo = document.getElementById('repo-select')?.value || 'oldman-088/multi-agent-project';
    state.prUrl = `https://github.com/${repo}/pull/1`;
    const output = $('pr-output');
    if (output) {
      output.textContent = state.prUrl;
      output.hidden = false;
    }
    setVisible('create-pr-btn', false);
    setVisible('keep-working-btn', false);
  }

  function init() {
    const params = new URLSearchParams(window.location.search);
    const failure = params.get('failure') || '';
    if (failure) applyFailure(failure);

    $('send-button')?.addEventListener('click', submit);
    $('stop-button')?.addEventListener('click', stopGeneration);
    $('keep-working-btn')?.addEventListener('click', keepWorking);
    $('create-pr-btn')?.addEventListener('click', createPr);
    $('failure-select')?.addEventListener('change', (event) => {
      applyFailure(event.target.value || '');
    });
    $('prompt-textarea')?.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) submit();
    });
  }

  window.MockProvider = {
    /** Test hook: switch failure mode and reset the page state. */
    setFailure(failure) {
      applyFailure(failure || '');
    },
    submit,
    stopGeneration,
    keepWorking,
    createPr,
    get lastPrompt() {
      return state.lastPrompt;
    },
    get generating() {
      return state.generating;
    },
    get prUrl() {
      return state.prUrl;
    },
    STREAM_TOKENS,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
