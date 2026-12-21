/*
 * gpt-lag-doctor 长对话缓解脚本 v0.2.0（只影响你自己浏览器里的显示，刷新页面后失效）
 *
 * 原理：给每一轮对话加上 CSS content-visibility:auto，让浏览器跳过屏幕外旧消息的排版和绘制。
 * 消息内容不会被删除，滚动到附近时照常显示，Ctrl+F 仍可搜索。
 * 再运行一次即可关闭。想长期生效，可安装 browser/chatgpt-lite-mode.user.js 或导入 browser/lite-mode.user.css。
 */
(() => {
  const STYLE_ID = 'gpt-lag-doctor-lite-mode';
  const TURN_SELECTOR = [
    'article[data-testid^="conversation-turn-"]',
    'div[data-testid^="conversation-turn-"]',
  ].join(', ');

  const existing = document.getElementById(STYLE_ID);
  if (existing) {
    existing.remove();
    console.log('[gpt-lag-doctor] 已关闭长对话缓解模式。');
    return;
  }

  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = [
    `${TURN_SELECTOR} {`,
    '  content-visibility: auto;',
    '  contain-intrinsic-size: auto 600px;',
    '}',
  ].join('\n');
  document.head.appendChild(style);

  const turns = document.querySelectorAll(TURN_SELECTOR).length;
  const messages = document.querySelectorAll('[data-message-author-role]').length;
  console.log(
    `[gpt-lag-doctor] 已开启长对话缓解模式，作用于 ${turns} 轮对话（当前检测到 ${messages} 条消息）。再次运行可关闭。`
  );
  if (turns === 0) {
    console.warn('[gpt-lag-doctor] 没找到 conversation-turn 节点，页面结构可能已更新，这个脚本暂时不起作用。');
  }
})();
