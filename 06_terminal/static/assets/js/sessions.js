/* ============================================================
   sessions.js — セッション（タブ）管理・ステータスバー・検索バー
   グローバル Sessions を公開。ui.js から接続要求を受ける。
   ============================================================ */
"use strict";

const Sessions = (() => {
  /** @type {TermSession[]} */
  const list = [];
  let activeId = null;
  const macroBySession = {}; // sid -> {index,total} 進行状況

  let els = {}; // DOM 参照（init で束ねる）

  /* ---------------------------------------------------------------- init */
  function init(refs) {
    els = refs;
    els.tabAdd.addEventListener("click", (e) => {
      e.stopPropagation();
      UI.openConnMenu(els.tabAdd);
    });
    els.searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") doSearch(e.shiftKey);
      else if (e.key === "Escape") closeSearch();
    });
    els.searchNext.addEventListener("click", () => doSearch(false));
    els.searchPrev.addEventListener("click", () => doSearch(true));
    els.searchClose.addEventListener("click", () => closeSearch());
    els.macroCancel.addEventListener("click", () => {
      const s = active();
      if (s) s.cancelMacro();
    });

    // ウィンドウリサイズ → アクティブ端末を fit（debounce 150ms）
    window.addEventListener(
      "resize",
      NT.debounce(() => {
        const s = active();
        if (s) s.fit();
      }, 150)
    );

    // Cmd/Ctrl+F は検索へフック（端末フォーカス中のみ意味を持つ）
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === "f" || e.key === "F")) {
        if (list.length === 0) return;
        e.preventDefault();
        openSearch();
      }
    });

    render();
  }

  /* ---------------------------------------------------------------- 参照 */
  const active = () => list.find((s) => s.id === activeId) || null;
  const count = () => list.length;
  const liveCount = () => list.filter((s) => s.isLive()).length;

  /* ---------------------------------------------------------------- 追加 */
  function open({ params, title }) {
    const s = new TermSession({
      params,
      title,
      hooks: { onState, onMeta, onMacro },
    });
    list.push(s);
    els.stage.appendChild(s.el);
    activeId = s.id;
    s.connect();
    render();
    renderTabs();
    focusActive();
    return s;
  }

  function focusActive() {
    list.forEach((s) => (s.id === activeId ? s.show() : s.hide()));
    updateStatus();
    updateMacroBar();
  }

  function select(id) {
    if (id === activeId) return;
    activeId = id;
    focusActive();
    renderTabs();
    closeSearch();
  }

  async function requestClose(id) {
    const s = list.find((x) => x.id === id);
    if (!s) return;
    if (s.isLive()) {
      const ok = await NT.confirm(`「${s.title}」は接続中です。切断して閉じますか？`, {
        okLabel: "切断して閉じる",
        danger: true,
        title: "セッションを閉じる",
      });
      if (!ok) return;
    }
    close(id);
  }

  function close(id) {
    const idx = list.findIndex((s) => s.id === id);
    if (idx === -1) return;
    const [s] = list.splice(idx, 1);
    s.destroy();
    delete macroBySession[id];
    if (activeId === id) {
      const next = list[idx] || list[idx - 1] || null;
      activeId = next ? next.id : null;
    }
    focusActive();
    render();
    renderTabs();
  }

  /* ---------------------------------------------------------------- hooks */
  function onState(s, state, errMsg) {
    renderTabs();
    UI.updateSessionCount(liveCount());
    if (s.id === activeId) {
      updateStatus();
      renderOverlay(s);
    }
    if (state === "error" && errMsg) NT.toast(errMsg, "err");
    if (state === "open") clearOverlay(s);
  }

  function onMeta(s) {
    if (s.id === activeId) updateStatus();
  }

  function onMacro(s, ev) {
    if (ev.kind === "progress") {
      macroBySession[s.id] = { index: ev.index, total: ev.total };
    } else {
      delete macroBySession[s.id];
      if (ev.kind === "done") NT.toast("マクロ完了", "ok");
      if (ev.kind === "error") NT.toast(ev.msg || "マクロエラー", "warn");
    }
    if (s.id === activeId) updateMacroBar();
  }

  /* ---------------------------------------------------------------- タブバー */
  function stateClass(state) {
    if (state === "open") return "ok";
    if (state === "error") return "err";
    if (state === "connecting") return "warn";
    return "idle"; // exited
  }

  function renderTabs() {
    const tabbar = els.tabbar;
    // タブ群を再構築（+ボタンは末尾に固定要素として残す）
    [...tabbar.querySelectorAll(".sess-tab")].forEach((n) => n.remove());
    const addBtn = els.tabAdd;
    list.forEach((s) => {
      const tab = document.createElement("button");
      tab.className = "sess-tab" + (s.id === activeId ? " active" : "");
      tab.type = "button";
      tab.dataset.sid = s.id;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", s.id === activeId ? "true" : "false");
      tab.innerHTML = `
        <span class="dot ${stateClass(s.state)}" aria-hidden="true"></span>
        <span class="tab-name">${NT.escapeHtml(s.title)}</span>
        <span class="tab-close" role="button" aria-label="閉じる" title="閉じる">×</span>`;
      tab.addEventListener("click", (e) => {
        if (e.target.closest(".tab-close")) {
          e.stopPropagation();
          requestClose(s.id);
        } else {
          select(s.id);
        }
      });
      tabbar.insertBefore(tab, addBtn);
    });
  }

  /* ---------------------------------------------------------------- 空状態/オーバーレイ */
  function render() {
    els.emptyState.classList.toggle("hidden", list.length > 0);
    els.statusbar.classList.toggle("hidden", list.length === 0);
  }

  function clearOverlay(s) {
    const ov = s.el.querySelector(".term-overlay");
    if (ov) ov.remove();
  }

  function renderOverlay(s) {
    clearOverlay(s);
    if (s.state !== "exited" && s.state !== "error") return;
    const ov = document.createElement("div");
    ov.className = "term-overlay" + (s.state === "error" ? " err" : "");
    const title = s.state === "error" ? "接続エラー" : "セッションが終了しました";
    const msg = s.state === "error" ? s.errMsg || "接続を確立できませんでした。" : "この端末は閉じられました。";
    ov.innerHTML = `
      <div class="ov-title">${NT.escapeHtml(title)}</div>
      <div class="ov-msg">${NT.escapeHtml(msg)}</div>
      <div class="ov-actions">
        <button class="btn btn-primary" data-act="reconnect">再接続</button>
        <button class="btn" data-act="close">タブを閉じる</button>
      </div>`;
    ov.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (act === "reconnect") {
        clearOverlay(s);
        s.connect();
      } else if (act === "close") {
        close(s.id);
      }
    });
    s.el.appendChild(ov);
  }

  /* ---------------------------------------------------------------- ステータスバー */
  const TYPE_LABEL = { local: "ローカル", ssh: "SSH", telnet: "Telnet", serial: "シリアル" };

  function updateStatus() {
    const s = active();
    if (!s) return;
    const p = new URLSearchParams(s.params);
    const type = s.meta.type || p.get("type") || "";
    let target = TYPE_LABEL[type] || type || "—";
    const host = p.get("host");
    const dev = p.get("serial_device");
    if (host) target += ` · ${host}${p.get("port") ? ":" + p.get("port") : ""}`;
    else if (dev) target += ` · ${dev.split("/").pop()}`;
    else if (type === "local") target += " · shell";

    els.stTarget.textContent = target;
    els.stLog.textContent = s.meta.log || "—";
    els.stLog.classList.toggle("faint", !s.meta.log);
    els.stSize.textContent = s.meta.cols && s.meta.rows ? `${s.meta.cols}×${s.meta.rows}` : "—";
  }

  function updateMacroBar() {
    const s = active();
    const m = s ? macroBySession[s.id] : null;
    if (!m) {
      els.macroBox.classList.remove("active");
      return;
    }
    els.macroBox.classList.add("active");
    const pct = m.total ? Math.round((m.index / m.total) * 100) : 0;
    els.macroFill.style.width = pct + "%";
    els.macroLabel.textContent = `マクロ ${m.index}/${m.total}`;
  }

  /* ---------------------------------------------------------------- 検索バー */
  function openSearch() {
    if (list.length === 0) return;
    els.searchBar.classList.remove("hidden");
    els.searchInput.value = "";
    els.searchInput.focus();
  }
  function closeSearch() {
    els.searchBar.classList.add("hidden");
    const s = active();
    if (s) s.term.focus();
  }
  function doSearch(back) {
    const s = active();
    if (!s) return;
    const q = els.searchInput.value;
    if (!q) return;
    const found = s.search(q, { back });
    if (!found) NT.toast("見つかりませんでした", "warn", 1600);
  }

  /* ---------------------------------------------------------------- スニペット送信 */
  function sendSnippet(spec) {
    const s = active();
    if (!s || !s.isLive()) {
      NT.toast("送信先の接続中セッションがありません", "warn");
      return;
    }
    if (s.sendMacro(spec)) NT.toast(`「${spec.name || "マクロ"}」を送信しました`, "ok", 1800);
  }

  return { init, open, select, requestClose, sendSnippet, count, active };
})();
