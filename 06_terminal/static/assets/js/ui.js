/* ============================================================
   ui.js — サイドバー / モーダル / ブートストラップ
   グローバル UI を公開。Sessions と連携する。
   ============================================================ */
"use strict";

const UI = (() => {
  const $ = NT.qs;
  const TYPE_LABEL = { local: "ローカル", ssh: "SSH", telnet: "Telnet", serial: "シリアル" };
  const DEFAULT_PORT = { ssh: 22, telnet: 23 };
  const BAUD_LIST = [9600, 19200, 38400, 57600, 115200];
  const DEFAULT_PROMPT_RE = "[\\r\\n][^\\r\\n]*[>#]\\s*$";

  let state = {
    profiles: [],
    snippets: [],
    logs: [],
    serialPorts: [],
    serialAvailable: false,
    sideTab: "profiles",
  };
  let els = {};

  /* ---------------------------------------------------------------- 起動 */
  async function boot() {
    els = {
      sessionCount: $("#session-count"),
      newConnBtn: $("#btn-new-conn"),
      sideTabs: $("#side-tabs"),
      sideBody: $("#side-body"),
    };
    els.newConnBtn.addEventListener("click", () => openConnMenu(els.newConnBtn));
    els.sideTabs.addEventListener("click", (e) => {
      const t = e.target.closest("[data-side]");
      if (t) switchSide(t.dataset.side);
    });

    Sessions.init(gatherSessionRefs());
    await refreshAll();
    renderSide();
  }

  function gatherSessionRefs() {
    return {
      tabbar: $("#tabbar"),
      tabAdd: $("#tab-add"),
      stage: $("#term-stage"),
      emptyState: $("#stage-empty"),
      statusbar: $("#statusbar"),
      stTarget: $("#st-target"),
      stLog: $("#st-log"),
      stSize: $("#st-size"),
      macroBox: $("#st-macro"),
      macroFill: $("#st-macro-fill"),
      macroLabel: $("#st-macro-label"),
      macroCancel: $("#st-macro-cancel"),
      searchBar: $("#term-search"),
      searchInput: $("#search-input"),
      searchNext: $("#search-next"),
      searchPrev: $("#search-prev"),
      searchClose: $("#search-close"),
    };
  }

  async function refreshAll() {
    const [profiles, snippets, logs, meta] = await Promise.all([
      NT.api("/api/profiles").catch(() => []),
      NT.api("/api/snippets").catch(() => []),
      NT.api("/api/logs").catch(() => []),
      NT.api("/api/meta").catch(() => ({ serial_available: false })),
    ]);
    state.profiles = profiles || [];
    state.snippets = snippets || [];
    state.logs = logs || [];
    state.serialAvailable = !!meta.serial_available;
  }

  function updateSessionCount(n) {
    els.sessionCount.textContent = n;
    els.sessionCount.dataset.n = n;
  }

  /* ---------------------------------------------------------------- サイドバー */
  function switchSide(tab) {
    state.sideTab = tab;
    renderSide();
  }

  function renderSide() {
    [...els.sideTabs.querySelectorAll("[data-side]")].forEach((b) =>
      b.classList.toggle("active", b.dataset.side === state.sideTab)
    );
    if (state.sideTab === "profiles") renderProfiles();
    else if (state.sideTab === "snippets") renderSnippets();
    else renderLogs();
  }

  function sectionHead(title, addLabel, onAdd) {
    const head = document.createElement("div");
    head.className = "side-section-head";
    head.innerHTML = `<span class="h">${title}</span>`;
    if (onAdd) {
      const btn = document.createElement("button");
      btn.className = "btn btn-sm btn-ghost";
      btn.type = "button";
      btn.textContent = "＋ " + addLabel;
      btn.addEventListener("click", onAdd);
      head.appendChild(btn);
    }
    return head;
  }

  function profileSub(p) {
    if (p.type === "local") return "ローカルシェル";
    if (p.type === "serial") return `${(p.serial_device || "").split("/").pop() || "?"} @${p.baud}`;
    const up = p.username ? `${p.username}@` : "";
    return `${up}${p.host || "?"}${p.port ? ":" + p.port : ""}`;
  }

  function renderProfiles() {
    els.sideBody.innerHTML = "";
    els.sideBody.appendChild(
      sectionHead("接続先", "追加", () => openProfileModal(null))
    );
    if (state.profiles.length === 0) {
      els.sideBody.appendChild(
        emptyNote("プロファイルはまだありません。よく使う接続先を登録すると 1 クリックで接続できます。")
      );
      return;
    }
    const ul = document.createElement("ul");
    ul.className = "list";
    state.profiles.forEach((p) => {
      const li = itemRow({
        name: p.name,
        sub: profileSub(p),
        tag: TYPE_LABEL[p.type] || p.type,
        onClick: () => connectProfile(p),
        actions: [
          { label: "編集", ic: iconEdit, onClick: () => openProfileModal(p) },
          { label: "削除", ic: iconTrash, danger: true, onClick: () => deleteProfile(p) },
        ],
      });
      ul.appendChild(li);
    });
    els.sideBody.appendChild(ul);
  }

  function renderSnippets() {
    els.sideBody.innerHTML = "";
    els.sideBody.appendChild(sectionHead("スニペット", "追加", () => openSnippetModal(null)));
    if (state.snippets.length === 0) {
      els.sideBody.appendChild(
        emptyNote("スニペットはコマンド列を一括送信するマクロです。クリックで接続中の端末へ送ります。")
      );
      return;
    }
    const ul = document.createElement("ul");
    ul.className = "list";
    state.snippets.forEach((s) => {
      const li = itemRow({
        name: s.name,
        sub: `${s.lines.length} コマンド · ${s.mode === "prompt" ? "プロンプト待ち" : "遅延"}`,
        onClick: () => Sessions.sendSnippet(s),
        actions: [
          { label: "編集", ic: iconEdit, onClick: () => openSnippetModal(s) },
          { label: "削除", ic: iconTrash, danger: true, onClick: () => deleteSnippet(s) },
        ],
      });
      ul.appendChild(li);
    });
    els.sideBody.appendChild(ul);
  }

  function fmtSize(n) {
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / 1024 / 1024).toFixed(1) + " MB";
  }
  function fmtMtime(t) {
    return NT.fmtTime(new Date(t * 1000));
  }

  function renderLogs() {
    els.sideBody.innerHTML = "";
    const head = sectionHead("ログ", null, null);
    const refresh = document.createElement("button");
    refresh.className = "btn btn-sm btn-ghost";
    refresh.type = "button";
    refresh.textContent = "更新";
    refresh.addEventListener("click", async () => {
      state.logs = await NT.api("/api/logs").catch(() => state.logs);
      renderLogs();
    });
    head.appendChild(refresh);
    els.sideBody.appendChild(head);

    if (state.logs.length === 0) {
      els.sideBody.appendChild(
        emptyNote("セッションログはまだありません。ログ記録を ON にして接続すると記録されます。")
      );
      return;
    }
    const ul = document.createElement("ul");
    ul.className = "list";
    state.logs.forEach((lg) => {
      const li = itemRow({
        name: lg.name,
        sub: `${fmtSize(lg.size)} · ${fmtMtime(lg.mtime)}`,
        mono: true,
        onClick: () => openLogModal(lg),
        actions: [
          { label: "ダウンロード", ic: iconDownload, onClick: () => downloadLog(lg) },
          { label: "削除", ic: iconTrash, danger: true, onClick: () => deleteLog(lg) },
        ],
      });
      ul.appendChild(li);
    });
    els.sideBody.appendChild(ul);
  }

  function emptyNote(text) {
    const d = document.createElement("div");
    d.className = "side-empty";
    d.textContent = text;
    return d;
  }

  /* 汎用リスト行 */
  function itemRow({ name, sub, tag, mono, onClick, actions }) {
    const li = document.createElement("li");
    li.className = "list-item";
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    const tagHtml = tag ? `<span class="li-type-tag">${NT.escapeHtml(tag)}</span>` : "";
    li.innerHTML = `
      ${tagHtml}
      <span class="li-main">
        <span class="li-name">${NT.escapeHtml(name)}</span>
        <span class="li-sub"${mono ? "" : ' style="font-family:var(--font-ui)"'}>${NT.escapeHtml(sub)}</span>
      </span>
      <span class="li-actions"></span>`;
    const actWrap = li.querySelector(".li-actions");
    (actions || []).forEach((a) => {
      const b = document.createElement("button");
      b.className = "icon-btn" + (a.danger ? " danger" : "");
      b.type = "button";
      b.title = a.label;
      b.setAttribute("aria-label", a.label);
      b.innerHTML = a.ic;
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        a.onClick();
      });
      actWrap.appendChild(b);
    });
    const trigger = () => onClick();
    li.addEventListener("click", trigger);
    li.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        trigger();
      }
    });
    return li;
  }

  /* アイコン（インライン SVG） */
  const iconEdit = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4Z"/></svg>`;
  const iconTrash = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>`;
  const iconDownload = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>`;

  /* ---------------------------------------------------------------- 接続 */
  function paramsFromConfig(cfg) {
    const p = new URLSearchParams();
    p.set("type", cfg.type);
    if (cfg.host) p.set("host", cfg.host);
    if (cfg.port) p.set("port", String(cfg.port));
    if (cfg.username) p.set("username", cfg.username);
    if (cfg.serial_device) p.set("serial_device", cfg.serial_device);
    if (cfg.type === "serial") p.set("baud", String(cfg.baud || 9600));
    if (cfg.name) p.set("name", cfg.name);
    p.set("log", cfg.log_enabled ? "1" : "0");
    p.set("log_input", cfg.log_input ? "1" : "0");
    return p.toString();
  }

  function connectProfile(p) {
    Sessions.open({
      params: `profile_id=${encodeURIComponent(p.id)}`,
      title: p.name,
    });
  }

  function connectAdhoc(cfg) {
    Sessions.open({
      params: paramsFromConfig(cfg),
      title: cfg.name || TYPE_LABEL[cfg.type],
    });
  }

  /* ---------------------------------------------------------------- 接続メニュー（popover） */
  let openMenu = null;
  function closeConnMenu() {
    if (openMenu) {
      openMenu.remove();
      openMenu = null;
      document.removeEventListener("click", onDocClick, true);
    }
  }
  function onDocClick(e) {
    if (openMenu && !openMenu.contains(e.target)) closeConnMenu();
  }

  function openConnMenu(anchor) {
    closeConnMenu();
    const menu = document.createElement("div");
    menu.className = "modal conn-menu";
    menu.style.position = "fixed";
    menu.style.zIndex = "950";
    const items = [
      { ic: "$", label: "ローカルシェル", sub: "ローカル", onClick: () => connectAdhoc({ type: "local", log_enabled: true }) },
      { ic: "→", label: "SSH 接続", sub: "SSH", onClick: () => openNewConnModal("ssh") },
      { ic: "◎", label: "Telnet 接続", sub: "Telnet", onClick: () => openNewConnModal("telnet") },
      { ic: "≈", label: "シリアル接続", sub: "シリアル", onClick: () => openNewConnModal("serial") },
    ];
    items.forEach((it) => {
      const b = document.createElement("button");
      b.type = "button";
      b.innerHTML = `<span class="cm-ic">${it.ic}</span><span>${it.label}</span><span class="cm-sub">${it.sub}</span>`;
      b.addEventListener("click", () => {
        closeConnMenu();
        it.onClick();
      });
      menu.appendChild(b);
    });
    document.body.appendChild(menu);
    // 位置決め: anchor の下に配置
    const r = anchor.getBoundingClientRect();
    const mw = menu.offsetWidth;
    menu.style.top = r.bottom + 6 + "px";
    menu.style.left = Math.max(8, Math.min(r.left, window.innerWidth - mw - 8)) + "px";
    openMenu = menu;
    setTimeout(() => document.addEventListener("click", onDocClick, true), 0);
  }

  /* ---------------------------------------------------------------- 新規接続モーダル */
  function field(label, inner) {
    return `<div class="field"><label>${label}</label>${inner}</div>`;
  }

  function openNewConnModal(initialType = "ssh") {
    let type = initialType;
    const box = document.createElement("div");
    box.className = "modal modal-wide";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", "新規接続");

    box.innerHTML = `
      <div class="modal-title">新規接続</div>
      <div class="seg" id="nc-seg" role="tablist">
        ${["local", "ssh", "telnet", "serial"]
          .map((t) => `<button type="button" data-t="${t}" role="tab">${TYPE_LABEL[t]}</button>`)
          .join("")}
      </div>
      <div class="form-grid" id="nc-body"></div>
      <div class="modal-actions">
        <button class="btn" data-act="cancel">キャンセル</button>
        <button class="btn btn-primary" data-act="connect">接続</button>
      </div>`;

    const close = NT.modal(box, { label: "新規接続" });
    const body = box.querySelector("#nc-body");
    const seg = box.querySelector("#nc-seg");

    function renderForm() {
      [...seg.querySelectorAll("[data-t]")].forEach((b) => b.classList.toggle("on", b.dataset.t === type));
      let html = "";
      if (type === "ssh") {
        html =
          `<div class="form-row">` +
          field("ホスト", `<input class="input mono" id="f-host" placeholder="192.168.0.1" autocomplete="off">`) +
          `<div class="field" style="max-width:110px">${'<label>ポート</label><input class="input mono" id="f-port" value="22" inputmode="numeric">'}</div>` +
          `</div>` +
          field("ユーザー名（任意）", `<input class="input mono" id="f-user" placeholder="admin" autocomplete="off">`);
      } else if (type === "telnet") {
        html =
          `<div class="form-row">` +
          field("ホスト", `<input class="input mono" id="f-host" placeholder="192.168.0.1" autocomplete="off">`) +
          `<div class="field" style="max-width:110px"><label>ポート</label><input class="input mono" id="f-port" value="23" inputmode="numeric"></div>` +
          `</div>`;
      } else if (type === "serial") {
        const opts = state.serialPorts.length
          ? state.serialPorts.map((d) => `<option value="${NT.escapeHtml(d)}">${NT.escapeHtml(d)}</option>`).join("")
          : `<option value="">（ポートが見つかりません）</option>`;
        html =
          field("シリアルポート", `<select class="select mono" id="f-dev">${opts}</select>`) +
          field(
            "ボーレート",
            `<select class="select mono" id="f-baud">${BAUD_LIST.map(
              (b) => `<option value="${b}"${b === 9600 ? " selected" : ""}>${b}</option>`
            ).join("")}</select>`
          );
        if (!state.serialAvailable) {
          html =
            `<p class="muted" style="font-size:var(--t-sm)">pyserial が利用できないため、シリアル接続は無効です。</p>` +
            html;
        }
      } else {
        html = `<p class="muted" style="font-size:var(--t-sm)">このマシンのログインシェルを起動します。追加設定は不要です。</p>`;
      }

      // 共通: 名前 / ログ / 保存
      html += field("名前（任意）", `<input class="input" id="f-name" placeholder="表示名" autocomplete="off">`);
      html += `
        <div class="switch-row">
          <span class="sr-label"><span>セッションログを記録</span><span class="sr-sub">受信内容をファイルに保存</span></span>
          <label class="switch"><input type="checkbox" id="f-log" checked><span class="track"></span></label>
        </div>
        <div class="switch-row">
          <span class="sr-label"><span>入力もログに含める</span><span class="sr-sub">送信キー入力も記録する</span></span>
          <label class="switch"><input type="checkbox" id="f-login"><span class="track"></span></label>
        </div>
        <hr class="divider">
        <label class="check-row"><input type="checkbox" id="f-save"><span>プロファイルとして保存</span></label>`;
      body.innerHTML = html;
    }

    function collect() {
      const cfg = { type, log_enabled: box.querySelector("#f-log")?.checked, log_input: box.querySelector("#f-login")?.checked };
      const name = box.querySelector("#f-name")?.value.trim();
      if (name) cfg.name = name;
      if (type === "ssh" || type === "telnet") {
        cfg.host = box.querySelector("#f-host")?.value.trim();
        const port = parseInt(box.querySelector("#f-port")?.value, 10);
        cfg.port = Number.isFinite(port) ? port : DEFAULT_PORT[type];
        if (type === "ssh") {
          const u = box.querySelector("#f-user")?.value.trim();
          if (u) cfg.username = u;
        }
      } else if (type === "serial") {
        cfg.serial_device = box.querySelector("#f-dev")?.value;
        cfg.baud = parseInt(box.querySelector("#f-baud")?.value, 10) || 9600;
      }
      return cfg;
    }

    function validate(cfg) {
      if ((cfg.type === "ssh" || cfg.type === "telnet") && !cfg.host) {
        NT.toast("ホストを入力してください", "warn");
        return false;
      }
      if (cfg.type === "serial" && !cfg.serial_device) {
        NT.toast("シリアルポートを選択してください", "warn");
        return false;
      }
      return true;
    }

    seg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-t]");
      if (!b) return;
      type = b.dataset.t;
      renderForm();
      if (type === "serial") loadSerialPorts().then(renderForm);
    });

    box.addEventListener("click", async (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (!act) return;
      if (act === "cancel") return close();
      if (act === "connect") {
        const cfg = collect();
        if (!validate(cfg)) return;
        const save = box.querySelector("#f-save")?.checked;
        if (save) await saveProfileFromCfg(cfg);
        close();
        connectAdhoc(cfg);
      }
    });

    renderForm();
    if (type === "serial") loadSerialPorts().then(renderForm);
    setTimeout(() => box.querySelector("#f-host, #f-dev, #f-name")?.focus(), 0);
  }

  async function loadSerialPorts() {
    state.serialPorts = await NT.api("/api/serial-ports").catch(() => []);
  }

  async function saveProfileFromCfg(cfg) {
    const body = {
      name: cfg.name || TYPE_LABEL[cfg.type],
      type: cfg.type,
      host: cfg.host || null,
      port: cfg.port || null,
      username: cfg.username || null,
      serial_device: cfg.serial_device || null,
      baud: cfg.baud || 9600,
      log_enabled: !!cfg.log_enabled,
      log_input: !!cfg.log_input,
    };
    try {
      await NT.api("/api/profiles", { method: "POST", body });
      state.profiles = await NT.api("/api/profiles");
      if (state.sideTab === "profiles") renderSide();
      NT.toast("プロファイルを保存しました", "ok", 1800);
    } catch (_) {
      /* NT.api がトースト済み */
    }
  }

  /* ---------------------------------------------------------------- プロファイル編集 */
  function openProfileModal(existing) {
    const isEdit = !!existing;
    let type = existing?.type || "ssh";
    const box = document.createElement("div");
    box.className = "modal modal-wide";
    box.innerHTML = `
      <div class="modal-title">${isEdit ? "プロファイルを編集" : "プロファイルを追加"}</div>
      <div class="seg" id="pf-seg" role="tablist">
        ${["local", "ssh", "telnet", "serial"]
          .map((t) => `<button type="button" data-t="${t}" role="tab">${TYPE_LABEL[t]}</button>`)
          .join("")}
      </div>
      <div class="form-grid" id="pf-body"></div>
      <div class="modal-actions">
        <button class="btn" data-act="cancel">キャンセル</button>
        <button class="btn btn-primary" data-act="save">${isEdit ? "保存" : "追加"}</button>
      </div>`;
    const close = NT.modal(box, { label: "プロファイル編集" });
    const seg = box.querySelector("#pf-seg");
    const body = box.querySelector("#pf-body");

    function renderForm() {
      [...seg.querySelectorAll("[data-t]")].forEach((b) => b.classList.toggle("on", b.dataset.t === type));
      const v = existing || {};
      let html = field("名前", `<input class="input" id="p-name" value="${NT.escapeHtml(v.name || "")}" placeholder="表示名">`);
      if (type === "ssh" || type === "telnet") {
        html +=
          `<div class="form-row">` +
          field("ホスト", `<input class="input mono" id="p-host" value="${NT.escapeHtml(v.host || "")}" placeholder="192.168.0.1">`) +
          `<div class="field" style="max-width:110px"><label>ポート</label><input class="input mono" id="p-port" value="${v.port || DEFAULT_PORT[type]}" inputmode="numeric"></div>` +
          `</div>`;
        if (type === "ssh")
          html += field("ユーザー名（任意）", `<input class="input mono" id="p-user" value="${NT.escapeHtml(v.username || "")}" placeholder="admin">`);
      } else if (type === "serial") {
        const opts = state.serialPorts.length
          ? state.serialPorts.map((d) => `<option value="${NT.escapeHtml(d)}"${d === v.serial_device ? " selected" : ""}>${NT.escapeHtml(d)}</option>`).join("")
          : "";
        const cur = v.serial_device && !state.serialPorts.includes(v.serial_device)
          ? `<option value="${NT.escapeHtml(v.serial_device)}" selected>${NT.escapeHtml(v.serial_device)}（未接続）</option>`
          : "";
        html +=
          field("シリアルポート", `<select class="select mono" id="p-dev">${cur}${opts || '<option value="">（ポートなし）</option>'}</select>`) +
          field("ボーレート", `<select class="select mono" id="p-baud">${BAUD_LIST.map((b) => `<option value="${b}"${b === (v.baud || 9600) ? " selected" : ""}>${b}</option>`).join("")}</select>`);
      } else {
        html += `<p class="muted" style="font-size:var(--t-sm)">ローカルシェルには接続先設定は不要です。</p>`;
      }
      html += `
        <div class="switch-row">
          <span class="sr-label"><span>セッションログを記録</span></span>
          <label class="switch"><input type="checkbox" id="p-log" ${v.log_enabled !== false ? "checked" : ""}><span class="track"></span></label>
        </div>
        <div class="switch-row">
          <span class="sr-label"><span>入力もログに含める</span></span>
          <label class="switch"><input type="checkbox" id="p-login" ${v.log_input ? "checked" : ""}><span class="track"></span></label>
        </div>`;
      body.innerHTML = html;
    }

    seg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-t]");
      if (!b) return;
      type = b.dataset.t;
      renderForm();
      if (type === "serial") loadSerialPorts().then(renderForm);
    });

    box.addEventListener("click", async (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (!act) return;
      if (act === "cancel") return close();
      if (act === "save") {
        const name = box.querySelector("#p-name")?.value.trim();
        if (!name) return NT.toast("名前を入力してください", "warn");
        const body2 = {
          name,
          type,
          host: (box.querySelector("#p-host")?.value || "").trim() || null,
          port: parseInt(box.querySelector("#p-port")?.value, 10) || (DEFAULT_PORT[type] ?? null),
          username: (box.querySelector("#p-user")?.value || "").trim() || null,
          serial_device: box.querySelector("#p-dev")?.value || null,
          baud: parseInt(box.querySelector("#p-baud")?.value, 10) || 9600,
          log_enabled: !!box.querySelector("#p-log")?.checked,
          log_input: !!box.querySelector("#p-login")?.checked,
        };
        if ((type === "ssh" || type === "telnet") && !body2.host) return NT.toast("ホストを入力してください", "warn");
        if (type === "serial" && !body2.serial_device) return NT.toast("シリアルポートを選択してください", "warn");
        try {
          if (isEdit) await NT.api(`/api/profiles/${existing.id}`, { method: "PUT", body: body2 });
          else await NT.api("/api/profiles", { method: "POST", body: body2 });
          state.profiles = await NT.api("/api/profiles");
          renderSide();
          close();
          NT.toast(isEdit ? "保存しました" : "追加しました", "ok", 1600);
        } catch (_) {}
      }
    });

    renderForm();
    if (type === "serial") loadSerialPorts().then(renderForm);
    setTimeout(() => box.querySelector("#p-name")?.focus(), 0);
  }

  async function deleteProfile(p) {
    const ok = await NT.confirm(`プロファイル「${p.name}」を削除しますか？`, { okLabel: "削除", danger: true, title: "プロファイルの削除" });
    if (!ok) return;
    try {
      await NT.api(`/api/profiles/${p.id}`, { method: "DELETE" });
      state.profiles = state.profiles.filter((x) => x.id !== p.id);
      renderSide();
      NT.toast("削除しました", "ok", 1400);
    } catch (_) {}
  }

  /* ---------------------------------------------------------------- スニペット編集 */
  function openSnippetModal(existing) {
    const isEdit = !!existing;
    const v = existing || { mode: "delay", delay_ms: 500, prompt_regex: DEFAULT_PROMPT_RE, timeout_s: 15, lines: [] };
    let mode = v.mode || "delay";
    const box = document.createElement("div");
    box.className = "modal modal-wide";
    box.innerHTML = `
      <div class="modal-title">${isEdit ? "スニペットを編集" : "スニペットを追加"}</div>
      <div class="form-grid">
        ${field("名前", `<input class="input" id="sn-name" value="${NT.escapeHtml(v.name || "")}" placeholder="show 一式">`)}
        ${field("コマンド列（1 行 1 コマンド）", `<textarea class="textarea mono" id="sn-lines" rows="6" placeholder="show version&#10;show ip int brief">${NT.escapeHtml((v.lines || []).join("\n"))}</textarea>`)}
        <div class="field">
          <label>送信モード</label>
          <div class="seg" id="sn-seg">
            <button type="button" data-m="delay">遅延</button>
            <button type="button" data-m="prompt">プロンプト待ち</button>
          </div>
        </div>
        <div id="sn-mode-body"></div>
      </div>
      <div class="modal-actions">
        <button class="btn" data-act="cancel">キャンセル</button>
        <button class="btn btn-primary" data-act="save">${isEdit ? "保存" : "追加"}</button>
      </div>`;
    const close = NT.modal(box, { label: "スニペット編集" });
    const seg = box.querySelector("#sn-seg");
    const modeBody = box.querySelector("#sn-mode-body");

    function renderMode() {
      [...seg.querySelectorAll("[data-m]")].forEach((b) => b.classList.toggle("on", b.dataset.m === mode));
      if (mode === "delay") {
        modeBody.innerHTML = field(
          "各行の待ち時間 (ms)",
          `<input class="input mono" id="sn-delay" value="${v.delay_ms ?? 500}" inputmode="numeric">`
        );
      } else {
        modeBody.innerHTML =
          field("プロンプト正規表現", `<input class="input mono" id="sn-regex" value="${NT.escapeHtml(v.prompt_regex || DEFAULT_PROMPT_RE)}">`) +
          field("タイムアウト (秒)", `<input class="input mono" id="sn-timeout" value="${v.timeout_s ?? 15}" inputmode="numeric">`);
      }
    }
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-m]");
      if (b) {
        mode = b.dataset.m;
        renderMode();
      }
    });

    box.addEventListener("click", async (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (!act) return;
      if (act === "cancel") return close();
      if (act === "save") {
        const name = box.querySelector("#sn-name")?.value.trim();
        const lines = (box.querySelector("#sn-lines")?.value || "")
          .split("\n")
          .map((l) => l.replace(/\r$/, ""))
          .filter((l) => l.length > 0);
        if (!name) return NT.toast("名前を入力してください", "warn");
        if (lines.length === 0) return NT.toast("コマンドを 1 行以上入力してください", "warn");
        const body2 = { name, lines, mode };
        if (mode === "delay") {
          body2.delay_ms = Math.max(0, parseInt(box.querySelector("#sn-delay")?.value, 10) || 0);
          body2.prompt_regex = DEFAULT_PROMPT_RE;
          body2.timeout_s = 15;
        } else {
          body2.delay_ms = 500;
          body2.prompt_regex = box.querySelector("#sn-regex")?.value || DEFAULT_PROMPT_RE;
          body2.timeout_s = Math.max(1, parseInt(box.querySelector("#sn-timeout")?.value, 10) || 15);
        }
        try {
          if (isEdit) await NT.api(`/api/snippets/${existing.id}`, { method: "PUT", body: body2 });
          else await NT.api("/api/snippets", { method: "POST", body: body2 });
          state.snippets = await NT.api("/api/snippets");
          renderSide();
          close();
          NT.toast(isEdit ? "保存しました" : "追加しました", "ok", 1600);
        } catch (_) {}
      }
    });

    renderMode();
    setTimeout(() => box.querySelector("#sn-name")?.focus(), 0);
  }

  async function deleteSnippet(s) {
    const ok = await NT.confirm(`スニペット「${s.name}」を削除しますか？`, { okLabel: "削除", danger: true, title: "スニペットの削除" });
    if (!ok) return;
    try {
      await NT.api(`/api/snippets/${s.id}`, { method: "DELETE" });
      state.snippets = state.snippets.filter((x) => x.id !== s.id);
      renderSide();
      NT.toast("削除しました", "ok", 1400);
    } catch (_) {}
  }

  /* ---------------------------------------------------------------- ログ表示 */
  async function openLogModal(lg) {
    let content;
    try {
      content = await NT.api(`/api/logs/content?name=${encodeURIComponent(lg.name)}`);
    } catch (_) {
      return;
    }
    const box = document.createElement("div");
    box.className = "modal modal-wide";
    box.innerHTML = `
      <div class="modal-title" style="display:flex;align-items:center;gap:8px">
        <span class="mono" style="font-size:.9em">${NT.escapeHtml(lg.name)}</span>
        <span class="badge">${fmtSize(lg.size)}</span>
      </div>
      <div class="log-view" tabindex="0"></div>
      <div class="modal-actions">
        <button class="btn" data-act="download">ダウンロード</button>
        <button class="btn btn-primary" data-act="close">閉じる</button>
      </div>`;
    box.querySelector(".log-view").textContent = content || "（空のログ）";
    const close = NT.modal(box, { label: "ログ表示" });
    box.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (act === "download") NT.download(lg.name, content || "");
      else if (act === "close") close();
    });
  }

  async function downloadLog(lg) {
    try {
      const content = await NT.api(`/api/logs/content?name=${encodeURIComponent(lg.name)}`);
      NT.download(lg.name, content || "");
    } catch (_) {}
  }

  async function deleteLog(lg) {
    const ok = await NT.confirm(`ログ「${lg.name}」を削除しますか？`, { okLabel: "削除", danger: true, title: "ログの削除" });
    if (!ok) return;
    try {
      await NT.api(`/api/logs/${encodeURIComponent(lg.name)}`, { method: "DELETE" });
      state.logs = state.logs.filter((x) => x.name !== lg.name);
      renderSide();
      NT.toast("削除しました", "ok", 1400);
    } catch (_) {}
  }

  return { boot, openConnMenu, updateSessionCount, connectAdhoc };
})();

// index.html のインライン onclick（空状態のボタン）から参照するため window に公開する。
// トップレベル const はグローバルオブジェクトのプロパティにならず、インラインハンドラの
// スコープチェーン（要素→document→window）からは見えないため、明示的に載せる。
window.UI = UI;

document.addEventListener("DOMContentLoaded", () => UI.boot());
