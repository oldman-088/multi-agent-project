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

  /** The id the input carries while the "layout change" failure mode is active. */
  const LAYOUT_CHANGE_INPUT_ID = 'prompt-input-v2';

  /**
   * Every failure mode this page can present (SPEC §6 Phase 1.2).
   *
   * The list is the single source of truth: the dropdown in `index.html` offers
   * exactly these modes, and `?failure=<mode>` accepts exactly these names.
   * The seven modes the specification names are all here — layout change,
   * timeout, error message, session expired, rate limited, manual verification
   * screen, tool-call limit reached — plus the stop screens the shipped adapter
   * declares (captcha challenge, login wall, terms prompt) and `page_reload`,
   * which the `UNCERTAIN_SUBMISSION` scenario needs.
   */
  const FAILURE_MODES = [
    'layout_change',
    'timeout',
    'error',
    'session_expired',
    'rate_limited',
    'tool_limit',
    'manual_verification',
    'captcha',
    'login_wall',
    'terms_prompt',
    'page_reload',
  ];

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
      'terms-prompt',
    ]) {
      setVisible(id, false);
    }
  }

  /**
   * Undo a previous "layout change".
   *
   * The layout change renames the input, so the adapter's selector misses it.
   * Switching back to another failure mode must restore the original id —
   * otherwise the page stays broken for every later interaction, and the
   * failure-mode switcher can only ever break the page, never repair it.
   */
  function restoreLayout() {
    const renamed = document.getElementById(LAYOUT_CHANGE_INPUT_ID);
    if (renamed) renamed.setAttribute('id', 'prompt-textarea');
  }

  function applyFailure(failure) {
    state.failure = failure;
    hideAllBanners();
    setVisible('agent-mode', false);
    restoreLayout();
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
      case 'error':
        // The provider refuses the prompt with an error banner. The adapter
        // declares this state as `SEND_FAILED`.
        setVisible('error-banner', true);
        break;
      case 'manual_verification':
        setVisible('manual-verification-wall', true);
        break;
      case 'captcha':
        // A CAPTCHA challenge: the userscript must refuse to act and must never
        // try to solve or bypass it.
        setVisible('captcha-challenge', true);
        break;
      case 'login_wall':
        setVisible('login-wall', true);
        break;
      case 'terms_prompt':
        // A terms prompt is a stop screen too: the script must hand control back
        // to the owner instead of accepting the terms.
        setVisible('terms-prompt', true);
        break;
      case 'layout_change':
        // A provider redesign: the input id changes, so the adapter's selector misses.
        document.getElementById('prompt-textarea')?.setAttribute('id', LAYOUT_CHANGE_INPUT_ID);
        break;
      case 'timeout':
        // The provider accepts the prompt and then never finishes: the generating
        // indicator stays up and the reader has to hit its hard ceiling.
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
      if (state.failure === 'timeout') {
        // The provider never finishes: the generating indicator stays up, so the
        // reader's completion rules never fire and its hard ceiling must.
        return;
      }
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
    if (
      state.failure === 'session_expired' ||
      state.failure === 'rate_limited' ||
      state.failure === 'tool_limit' ||
      state.failure === 'error' ||
      state.failure === 'manual_verification' ||
      state.failure === 'captcha' ||
      state.failure === 'login_wall' ||
      state.failure === 'terms_prompt'
    ) {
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
    get failure() {
      return state.failure;
    },
    FAILURE_MODES,
    STREAM_TOKENS,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
