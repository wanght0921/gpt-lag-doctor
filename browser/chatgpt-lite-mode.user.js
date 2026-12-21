// ==UserScript==
// @name         gpt-lag-doctor Lite Mode (ChatGPT Long Chat Booster)
// @namespace    https://github.com/wanght0921/gpt-lag-doctor
// @version      0.2.0
// @description  Skip layout/paint for off-screen ChatGPT conversation turns using CSS content-visibility: auto. Zero network requests, keeps Ctrl+F working.
// @author       Eddie Wang
// @license      MIT
// @match        https://chatgpt.com/*
// @match        https://chat.openai.com/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

(() => {
  'use strict';

  const STYLE_ID = 'gpt-lag-doctor-lite-mode';
  const CSS = [
    'article[data-testid^="conversation-turn-"],',
    'div[data-testid^="conversation-turn-"] {',
    '  content-visibility: auto;',
    '  contain-intrinsic-size: auto 600px;',
    '}',
  ].join('\n');

  const inject = () => {
    if (document.getElementById(STYLE_ID)) return;
    const parent = document.head || document.documentElement;
    if (!parent) return;
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = CSS;
    parent.appendChild(style);
  };

  inject();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', inject, { once: true });
  }
})();
