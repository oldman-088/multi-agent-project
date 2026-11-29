// ==UserScript==
// @name         NEXUS Local Browser Bridge
// @namespace    https://nexus.local/userscript
// @version      1.0.0
// @description  User-paired local WebSocket bridge for NEXUS AGENT OS (loopback only; never extracts cookies or bypasses verification).
// @match        https://chatgpt.com/*
// @match        https://claude.ai/*
// @match        https://gemini.google.com/*
// @match        https://chat.deepseek.com/*
// @grant        GM_getValue
// @grant        GM_setValue
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const PROTOCOL_VERSION = '1.0';
  const DEFAULT_BRIDGE_URL = 'ws://127.0.0.1:8765/ws/bridge';
  const VERIFICATION_PATTERNS = [
    /verify you are human/i,
    /two-factor|2fa|security check/i,
    /sign in to continue/i,
  ];

  function detectVerificationChallenge() {
    const text = document.body ? document.body.innerText.slice(0, 4000) : '';
    return VERIFICATION_PATTERNS.some((re) => re.test(text));
  }

  function connectBridge(deviceToken) {
    if (!deviceToken) return null;
    const bridgeUrl = GM_getValue('nexus_bridge_url', DEFAULT_BRIDGE_URL);
    if (!/^ws:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//.test(bridgeUrl)) {
      throw new Error('NEXUS Bridge refuses non-loopback WebSocket endpoints.');
    }

    const socket = new WebSocket(bridgeUrl);

    socket.addEventListener('open', () => {
      socket.send(
        JSON.stringify({
          protocol_version: PROTOCOL_VERSION,
          type: 'HEARTBEAT',
          device_id: GM_getValue('nexus_device_id', ''),
          device_token: deviceToken,
          userscript_version: '1.0.0',
          origin: window.location.origin,
          state: detectVerificationChallenge() ? 'WAITING_FOR_USER' : 'READY',
        }),
      );
    });

    socket.addEventListener('message', (event) => {
      let frame;
      try {
        frame = JSON.parse(String(event.data));
      } catch {
        return;
      }

      if (detectVerificationChallenge()) {
        // SPEC §5.2 hard safety boundary: pause and yield control to the human user.
        socket.send(
          JSON.stringify({
            protocol_version: PROTOCOL_VERSION,
            type: 'VERIFICATION_REQUIRED',
            request_id: frame.request_id || null,
            reason: 'Interactive verification or login required in user tab.',
          }),
        );
        return;
      }

      if (frame.type === 'SEND_MESSAGE' && frame.selector && typeof frame.prompt === 'string') {
        const input = document.querySelector(frame.selector);
        if (!input) {
          socket.send(
            JSON.stringify({
              protocol_version: PROTOCOL_VERSION,
              type: 'ADAPTER_BROKEN',
              request_id: frame.request_id,
              reason: `Selector missing: ${frame.selector}`,
            }),
          );
          return;
        }
        input.focus();
        if ('value' in input) {
          input.value = frame.prompt;
          input.dispatchEvent(new Event('input', { bubbles: true }));
        } else {
          input.textContent = frame.prompt;
          input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        }
      }
    });

    return socket;
  }

  const pairedToken = typeof GM_getValue === 'function' ? GM_getValue('nexus_device_token', '') : '';
  if (pairedToken) {
    connectBridge(pairedToken);
  }
})();
