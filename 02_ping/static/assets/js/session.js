"use strict";

/* ============================================================
   session.js — 障害試験モードの制御（開始/停止/状態復元/レポート）
   app.js の state / NT.* に依存。app.js より後に読み込むこと。
   ============================================================ */

const NTSession = (() => {
  let currentSession = null; // /api/session/state のdict or null
  let timerHandle = null;

  function els() {
    return {
      primary: NT.qs("#btn-session-primary"),
      pingStop: NT.qs("#btn-session-ping-stop"),
      badge: NT.qs("#session-badge"),
      startAll: NT.qs("#btn-start-all"),
      stopAll: NT.qs("#btn-stop-all"),
      startSelected: NT.qs("#btn-start-selected"),
      stopSelected: NT.qs("#btn-stop-selected"),
      reports: NT.qs("#btn-reports"),
    };
  }

  function fmtElapsed(sec) {
    const s = Math.max(0, Math.floor(sec));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return `${mm}:${ss}`;
  }

  function isRunning() {
    return !!currentSession && currentSession.status === "running";
  }

  function render() {
    const e = els();
    if (isRunning()) {
      e.primary.textContent = "停止＋Traceroute";
      e.primary.classList.remove("hidden");
      e.pingStop.classList.remove("hidden");
      e.badge.classList.remove("hidden");
      const targetCount = currentSession.target_ids.length;
      const elapsed = (Date.now() / 1000) - currentSession.started_at;
      e.badge.textContent = `試験中 ${fmtElapsed(elapsed)}・対象${targetCount}`;
    } else {
      e.primary.textContent = "試験開始";
      e.primary.classList.remove("hidden");
      e.pingStop.classList.add("hidden");
      e.badge.classList.add("hidden");
    }
  }

  function startTimer() {
    stopTimer();
    timerHandle = setInterval(() => {
      if (isRunning()) render();
    }, 1000);
  }

  function stopTimer() {
    if (timerHandle) {
      clearInterval(timerHandle);
      timerHandle = null;
    }
  }

  async function refreshState() {
    try {
      currentSession = await NT.api("/api/session/state");
    } catch (e) {
      currentSession = null;
    }
    render();
  }

  async function startSession() {
    let targetIds = typeof getSelectedTargetIds === "function" ? getSelectedTargetIds() : [];
    if (targetIds.length === 0) {
      const all = typeof getAllTargetIds === "function" ? getAllTargetIds() : [];
      if (all.length === 0) {
        NT.toast("ターゲットがありません", "err");
        return;
      }
      const ok = await NT.confirm(
        "選択されたターゲットがありません。全ターゲットを対象に障害試験を開始しますか？",
        { okLabel: "全て対象に開始", title: "障害試験モード" }
      );
      if (!ok) return;
      targetIds = all;
    }

    try {
      currentSession = await NT.api("/api/session/start", {
        method: "POST",
        body: { target_ids: targetIds },
      });
      render();
      startTimer();
      NT.toast("障害試験モードを開始しました", "ok");
    } catch (e) {
      // NT.api がトースト表示済み（409含む）
    }
  }

  async function stopSession(withTraceroute) {
    const ok = await NT.confirm(
      withTraceroute
        ? "障害試験モードを停止し、Tracerouteを実行してレポートを作成しますか？（数十秒かかる場合があります）"
        : "Tracerouteを実行せずに停止しますか？（断・応答時間のレポートは作成されます）",
      { okLabel: withTraceroute ? "停止してレポート作成" : "Pingのみ停止", title: "障害試験モード停止" }
    );
    if (!ok) return;

    let spinnerToast = null;
    if (withTraceroute) {
      spinnerToast = NT.toast("Traceroute実行中…しばらくお待ちください", "info", 60000);
    }
    try {
      currentSession = await NT.api("/api/session/stop", {
        method: "POST",
        body: { with_traceroute: withTraceroute },
      });
      stopTimer();
      render();
      if (spinnerToast) spinnerToast.remove();
      NT.toast(
        currentSession.report_name
          ? `試験を停止しました。レポート: ${currentSession.report_name}`
          : "試験を停止しました",
        "ok"
      );
    } catch (e) {
      if (spinnerToast) spinnerToast.remove();
    }
  }

  /* ---------- レポート一覧/閲覧/DL ---------- */

  async function openReportsModal() {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="modal-title">障害試験レポート</div>
      <div id="reports-list" class="col" style="gap:8px; max-height:50vh; overflow-y:auto;"></div>
      <div class="modal-actions">
        <button class="btn" data-act="close">閉じる</button>
      </div>
    `;
    const close = NT.modal(wrap, { label: "障害試験レポート" });
    NT.qs('[data-act="close"]', wrap).addEventListener("click", close);

    const listEl = NT.qs("#reports-list", wrap);
    listEl.textContent = "読み込み中…";

    try {
      const reports = await NT.api("/api/reports");
      listEl.innerHTML = "";
      if (reports.length === 0) {
        listEl.textContent = "レポートはまだありません。";
        return;
      }
      for (const r of reports) {
        const row = document.createElement("div");
        row.className = "row";
        row.style.justifyContent = "space-between";
        row.style.borderBottom = "1px solid var(--line)";
        row.style.paddingBottom = "6px";
        const dt = new Date(r.mtime * 1000);
        row.innerHTML = `
          <span class="mono" style="font-size:.85em">${NT.escapeHtml(r.name)}</span>
          <span class="row" style="gap:6px">
            <button class="btn btn-sm btn-ghost" data-act="view">閲覧</button>
            <button class="btn btn-sm btn-ghost" data-act="dl">DL</button>
          </span>
        `;
        NT.qs('[data-act="view"]', row).addEventListener("click", () => viewReport(r.name));
        NT.qs('[data-act="dl"]', row).addEventListener("click", () => {
          const a = document.createElement("a");
          a.href = `/api/reports/${encodeURIComponent(r.name)}/download`;
          a.download = r.name;
          a.click();
        });
        listEl.appendChild(row);
      }
    } catch (e) {
      listEl.textContent = "レポート一覧の取得に失敗しました。";
    }
  }

  async function viewReport(name) {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="modal-title">${NT.escapeHtml(name)}</div>
      <pre class="code" style="max-height:60vh; overflow-y:auto"></pre>
      <div class="modal-actions">
        <button class="btn" data-act="close">閉じる</button>
      </div>
    `;
    const close = NT.modal(wrap, { label: name });
    NT.qs('[data-act="close"]', wrap).addEventListener("click", close);
    const pre = NT.qs("pre", wrap);
    pre.textContent = "読み込み中…";
    try {
      const text = await NT.api(`/api/reports/${encodeURIComponent(name)}`);
      pre.textContent = text;
    } catch (e) {
      pre.textContent = "取得に失敗しました。";
    }
  }

  /* ---------- 選択一括開始/停止 ---------- */

  async function startSelectedBulk() {
    const ids = typeof getSelectedTargetIds === "function" ? getSelectedTargetIds() : [];
    if (ids.length === 0) {
      NT.toast("ターゲットを選択してください", "err");
      return;
    }
    try {
      await NT.api("/api/start-selected", { method: "POST", body: { target_ids: ids } });
      for (const id of ids) {
        const entry = state.targets.get(id);
        if (entry) entry.running = true;
      }
      if (typeof render === "function") render();
      NT.toast(`${ids.length}件を開始しました`, "ok");
    } catch (e) {
      // NT.api がトースト表示済み
    }
  }

  async function stopSelectedBulk() {
    const ids = typeof getSelectedTargetIds === "function" ? getSelectedTargetIds() : [];
    if (ids.length === 0) {
      NT.toast("ターゲットを選択してください", "err");
      return;
    }
    try {
      await NT.api("/api/stop-selected", { method: "POST", body: { target_ids: ids } });
      for (const id of ids) {
        const entry = state.targets.get(id);
        if (entry) entry.running = false;
      }
      if (typeof render === "function") render();
      NT.toast(`${ids.length}件を停止しました`, "ok");
    } catch (e) {
      // NT.api がトースト表示済み
    }
  }

  /* ---------- 配線・初期化 ---------- */

  function wire() {
    const e = els();
    e.primary.addEventListener("click", () => {
      if (isRunning()) {
        stopSession(true);
      } else {
        startSession();
      }
    });
    e.pingStop.addEventListener("click", () => stopSession(false));
    e.reports.addEventListener("click", openReportsModal);
    e.startSelected.addEventListener("click", startSelectedBulk);
    e.stopSelected.addEventListener("click", stopSelectedBulk);
  }

  async function init() {
    wire();
    await refreshState();
    if (isRunning()) startTimer();
  }

  return { init };
})();
