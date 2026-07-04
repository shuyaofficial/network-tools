/* ============================================================
   base.js — ネットワークツール群 共通ユーティリティ
   各アプリはこのファイルを自分の static/assets/ にコピーして同梱する。
   依存なし。グローバル NT 名前空間のみ公開。
   ============================================================ */
"use strict";

const NT = (() => {
  const qs = (sel, el = document) => el.querySelector(sel);
  const qsa = (sel, el = document) => [...el.querySelectorAll(sel)];

  const escapeHtml = (s) =>
    String(s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ---- fetch ラッパ: エラーは自動トースト、JSONを返す ---- */
  async function api(path, opts = {}) {
    const init = { headers: {}, ...opts };
    if (init.body !== undefined && typeof init.body !== "string") {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(init.body);
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (e) {
      toast("サーバに接続できません", "err");
      throw e;
    }
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try {
        const j = await res.json();
        if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
      } catch (_) { /* body が JSON でない場合はそのまま */ }
      toast(msg, "err");
      throw new Error(msg);
    }
    const ct = res.headers.get("content-type") || "";
    return ct.includes("application/json") ? res.json() : res.text();
  }

  /* ---- トースト ---- */
  function toast(message, kind = "info", ms = 3200) {
    let root = qs("#toast-root");
    if (!root) {
      root = document.createElement("div");
      root.id = "toast-root";
      document.body.appendChild(root);
    }
    const el = document.createElement("div");
    el.className = `toast ${kind === "info" ? "" : kind}`.trim();
    el.setAttribute("role", "status");
    el.textContent = message;
    root.appendChild(el);
    setTimeout(() => {
      el.classList.add("leaving");
      setTimeout(() => el.remove(), 250);
    }, ms);
    return el;
  }

  /* ---- 確認モーダル: await NT.confirm("削除しますか？") ---- */
  function confirmDialog(message, { okLabel = "OK", danger = false, title = "確認" } = {}) {
    return new Promise((resolve) => {
      const backdrop = document.createElement("div");
      backdrop.className = "modal-backdrop";
      backdrop.innerHTML = `
        <div class="modal" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}">
          <div class="modal-title">${escapeHtml(title)}</div>
          <div style="white-space:pre-wrap">${escapeHtml(message)}</div>
          <div class="modal-actions">
            <button class="btn" data-act="cancel">キャンセル</button>
            <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-act="ok">${escapeHtml(okLabel)}</button>
          </div>
        </div>`;
      const done = (v) => { backdrop.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") done(false); };
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) done(false);
        const act = e.target.closest("[data-act]")?.dataset.act;
        if (act) done(act === "ok");
      });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(backdrop);
      qs("[data-act='ok']", backdrop).focus();
    });
  }

  /* ---- 汎用モーダル: 中身のHTML要素を渡す。閉じ関数を返す ---- */
  function modal(contentEl, { label = "ダイアログ" } = {}) {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    const box = document.createElement("div");
    box.className = "modal";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", label);
    box.appendChild(contentEl);
    backdrop.appendChild(box);
    const close = () => { backdrop.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
    document.addEventListener("keydown", onKey);
    document.body.appendChild(backdrop);
    return close;
  }

  /* ---- テキストをファイルとしてダウンロード ---- */
  function download(filename, text, mime = "text/plain") {
    const blob = new Blob([text], { type: `${mime};charset=utf-8` });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  const debounce = (fn, ms = 250) => {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  };

  const fmtTime = (d = new Date()) => {
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  };

  return { qs, qsa, escapeHtml, api, toast, confirm: confirmDialog, modal, download, debounce, fmtTime };
})();
