"use strict";

/* ============================================================
   modals.js — 断イベント一覧モーダル・traceroute実行モーダル
   app.js の NT.* に依存。app.js より後に読み込むこと。
   ============================================================ */

const NTModals = (() => {
  function fmtTs(ts) {
    if (ts == null) return "--";
    return NT.fmtTime(new Date(ts * 1000));
  }

  async function showOutages(target) {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="modal-title">断イベント一覧 — ${NT.escapeHtml(target.name)}</div>
      <div id="outage-rows" class="col" style="gap:6px; max-height:50vh; overflow-y:auto"></div>
      <div class="modal-actions">
        <button class="btn" data-act="close">閉じる</button>
      </div>
    `;
    const close = NT.modal(wrap, { label: `断イベント一覧 ${target.name}` });
    NT.qs('[data-act="close"]', wrap).addEventListener("click", close);

    const rows = NT.qs("#outage-rows", wrap);
    rows.textContent = "読み込み中…";

    try {
      const outages = await NT.api(`/api/targets/${encodeURIComponent(target.id)}/outages`);
      rows.innerHTML = "";
      if (outages.length === 0) {
        rows.textContent = "断イベントはありません。";
        return;
      }
      for (const ev of outages) {
        const row = document.createElement("div");
        row.className = "mono";
        row.style.fontSize = ".85em";
        row.style.borderBottom = "1px solid var(--line)";
        row.style.paddingBottom = "6px";
        const duration =
          ev.duration_sec != null ? `${ev.duration_sec}秒` : "継続中(試験終了時点)";
        row.textContent = `開始 ${fmtTs(ev.start_ts)} / 復旧 ${fmtTs(ev.end_ts)} / ${duration}`;
        rows.appendChild(row);
      }
    } catch (e) {
      rows.textContent = "取得に失敗しました。";
    }
  }

  async function runTraceroute(target) {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="modal-title">経路確認 — ${NT.escapeHtml(target.host)}</div>
      <div id="tr-body" class="row" style="gap:8px; align-items:center">
        <span class="spinner" aria-hidden="true"></span>
        <span>実行中…（最大45秒）</span>
      </div>
      <div class="modal-actions">
        <button class="btn" data-act="close">閉じる</button>
      </div>
    `;
    const close = NT.modal(wrap, { label: `経路確認 ${target.host}` });
    NT.qs('[data-act="close"]', wrap).addEventListener("click", close);

    const body = NT.qs("#tr-body", wrap);
    try {
      const result = await NT.api("/api/traceroute", {
        method: "POST",
        body: { host: target.host },
      });
      const pre = document.createElement("pre");
      pre.className = "code mono";
      pre.style.maxHeight = "50vh";
      pre.style.overflowY = "auto";
      pre.textContent = result.output;
      body.replaceWith(pre);
    } catch (e) {
      body.textContent = "経路確認の実行に失敗しました。";
    }
  }

  return { showOutages, runTraceroute };
})();
