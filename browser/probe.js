/*
 * gpt-lag-doctor 浏览器采样脚本 v0.5.0（只读，不修改页面、不发送任何网络请求）
 *
 * 用法：
 *   1. 在 chatgpt.com 打开变慢的那个对话，按 F12 打开开发者工具，切到 Console。
 *   2. Chrome 首次粘贴可能需要先输入 allow pasting 并回车。
 *   3. 粘贴本脚本回车，然后在 20 秒内让 ChatGPT 开始输出回答（保持标签页在前台）。
 *   4. 结束后会打印结论，并尝试把 JSON 报告复制到剪贴板。
 *      运行：gpt-lag-doctor diagnose --clipboard（或保存为 report.json 后用 --browser-report report.json）
 */
(async () => {
  const DURATION_MS = 20000;
  const SAMPLE_MS = 200;
  const STALL_MS = 1500;

  const lastAssistant = () => {
    const nodes = document.querySelectorAll('[data-message-author-role="assistant"]');
    return nodes.length ? nodes[nodes.length - 1] : null;
  };
  // textContent 不会触发重新排版，采样本身不会加重卡顿
  const textLength = (el) => (el ? (el.textContent || '').length : 0);

  const percentile = (sorted, p) => {
    if (!sorted.length) return null;
    const idx = Math.max(0, Math.ceil((p / 100) * sorted.length) - 1);
    return sorted[idx];
  };

  const longTasks = [];
  let longTaskSupported = false;
  let observer = null;
  try {
    observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) longTasks.push(entry.duration);
    });
    observer.observe({ type: 'longtask', buffered: false });
    longTaskSupported = true;
  } catch (e) {
    longTaskSupported = false;
  }

  let frames = 0;
  let running = true;
  let lastFrame = performance.now();
  let worstFrameGap = 0;
  const onFrame = (t) => {
    frames += 1;
    worstFrameGap = Math.max(worstFrameGap, t - lastFrame);
    lastFrame = t;
    if (running) requestAnimationFrame(onFrame);
  };
  requestAnimationFrame(onFrame);

  console.log('%c[gpt-lag-doctor] 开始采样 20 秒，请现在让 ChatGPT 输出回答，并保持本标签页在前台。', 'color:#0a7');

  const start = performance.now();
  let target = lastAssistant();
  let lastLen = textLength(target);
  const growth = [];
  let charsAdded = 0;
  let maxDelta = 0;
  let firstGrowthMs = null;
  let hiddenDuringRun = document.visibilityState !== 'visible';

  while (performance.now() - start < DURATION_MS) {
    await new Promise((resolve) => setTimeout(resolve, SAMPLE_MS));
    if (document.visibilityState !== 'visible') hiddenDuringRun = true;
    const current = lastAssistant();
    if (current !== target) {
      target = current;
      lastLen = 0;
    }
    const len = textLength(target);
    if (len > lastLen) {
      const elapsed = performance.now() - start;
      const delta = len - lastLen;
      if (firstGrowthMs === null) firstGrowthMs = elapsed;
      growth.push({ t: elapsed, delta });
      charsAdded += delta;
      if (delta > maxDelta) maxDelta = delta;
    }
    lastLen = len;
  }

  running = false;
  if (observer) observer.disconnect();
  const elapsedMs = performance.now() - start;

  const gaps = [];
  let stallCount = 0;
  for (let i = 1; i < growth.length; i += 1) {
    const gap = growth[i].t - growth[i - 1].t;
    gaps.push(gap);
    if (gap >= STALL_MS) stallCount += 1;
  }
  gaps.sort((a, b) => a - b);
  const median = percentile(gaps, 50);
  const p95Gap = percentile(gaps, 95);
  const maxGap = gaps.length ? gaps[gaps.length - 1] : null;
  const activeMs = growth.length >= 2 ? growth[growth.length - 1].t - growth[0].t : 0;
  // 扣除首个采样块，避免把初始突增字数算进后续 activeMs 窗口导致速度虚高
  const streamedChars = growth.length >= 2 ? charsAdded - growth[0].delta : 0;
  const charsPerSec = activeMs > 0 ? (streamedChars / (activeMs / 1000)) : null;
  const longTaskTotal = longTasks.reduce((a, b) => a + b, 0);
  const memory = performance.memory ? performance.memory.usedJSHeapSize / 1048576 : null;
  const turnCount = document.querySelectorAll(
    'article[data-testid^="conversation-turn-"], div[data-testid^="conversation-turn-"]'
  ).length;

  const report = {
    tool: 'gpt-lag-doctor-probe',
    version: '0.5.0',
    host: location.host,
    duration_s: Math.round(elapsedMs / 100) / 10,
    streaming_detected: growth.length >= 3 && charsAdded >= 10,
    first_growth_ms: firstGrowthMs === null ? null : Math.round(firstGrowthMs),
    chars_added: charsAdded,
    chars_per_sec: charsPerSec === null ? null : Math.round(charsPerSec * 10) / 10,
    growth_events: growth.length,
    chars_per_event: growth.length ? Math.round((charsAdded / growth.length) * 10) / 10 : null,
    max_delta: maxDelta || null,
    median_gap_ms: median === null ? null : Math.round(median),
    p95_gap_ms: p95Gap === null ? null : Math.round(p95Gap),
    max_gap_ms: maxGap === null ? null : Math.round(maxGap),
    stall_count: stallCount,
    longtask_supported: longTaskSupported,
    longtask_count: longTasks.length,
    longtask_total_ms: Math.round(longTaskTotal),
    blocked_ratio: longTaskSupported ? Math.round((longTaskTotal / elapsedMs) * 1000) / 1000 : null,
    avg_fps: Math.round((frames / (elapsedMs / 1000)) * 10) / 10,
    worst_frame_gap_ms: Math.round(worstFrameGap),
    dom_nodes: document.getElementsByTagName('*').length,
    turns: turnCount,
    messages: document.querySelectorAll('[data-message-author-role]').length,
    js_heap_mb: memory === null ? null : Math.round(memory),
    tab_hidden_during_run: hiddenDuringRun,
    user_agent: navigator.userAgent,
  };

  let verdict = '证据不足：采样期间没有检测到正在输出的回答，请在输出过程中重新采样。';
  if (report.streaming_detected) {
    const blocked = report.blocked_ratio ?? 0;
    const reliableFps = !report.tab_hidden_during_run;
    const lowFps = reliableFps && report.avg_fps < 20;
    if (blocked >= 0.25 || lowFps) {
      verdict = report.messages < 20
        ? '浏览器主线程被大量占用但当前消息不多，优先排查扩展干扰或标签页内存泄漏。'
        : '浏览器主线程被大量占用，卡在前端渲染。新开对话通常能恢复，也可先运行 lite-mode.js 缓解。';
    } else if ((report.max_gap_ms ?? 0) >= 3000 && (report.chars_per_event ?? 0) >= 30) {
      verdict = '文字一阵一阵成块出现，中间长时间停顿，而浏览器很空闲：更像网络或代理在缓冲数据。';
    } else if ((report.chars_per_sec ?? 99) < 8) {
      verdict = '文字匀速但很慢，浏览器空闲：更像服务端出字慢（模型负载、限速或服务降级），可换模型或稍后再试。';
    } else if (report.tab_hidden_during_run) {
      verdict = '采样期间标签页切到过后台，帧率已降频，请保持前台重新采样确认。';
    } else {
      verdict = '本次采样输出速度正常。';
    }
  }
  report.verdict = verdict;
  window.__gptLagReport = report;

  console.table({
    '输出速度（字/秒）': report.chars_per_sec,
    '最长停顿（毫秒）': report.max_gap_ms,
    '停顿次数（>=1.5s）': report.stall_count,
    '主线程阻塞比例': report.blocked_ratio,
    '平均帧率': report.avg_fps,
    '页面节点数': report.dom_nodes,
    '对话轮次': report.turns,
    '消息条数': report.messages,
    'JS 内存（MB）': report.js_heap_mb,
  });
  console.log('%c[gpt-lag-doctor] ' + verdict, 'color:#0a7;font-weight:bold');
  if (report.tab_hidden_during_run) {
    console.warn('[gpt-lag-doctor] 采样期间标签页切到过后台，帧率数据不可靠，建议保持前台重测。');
  }

  const json = JSON.stringify(report, null, 2);
  let copied = false;
  try {
    if (typeof copy === 'function') {
      copy(json);
      copied = true;
    }
  } catch (e) {
    copied = false;
  }
  if (!copied && navigator.clipboard) {
    try {
      await navigator.clipboard.writeText(json);
      copied = true;
    } catch (e) {
      copied = false;
    }
  }
  console.log(copied
    ? '[gpt-lag-doctor] JSON 报告已复制到剪贴板，运行 gpt-lag-doctor diagnose --clipboard 即可分析。'
    : '[gpt-lag-doctor] 自动复制失败，请在控制台输入 copy(JSON.stringify(__gptLagReport, null, 2)) 再保存。');
  console.log(json);
})();
