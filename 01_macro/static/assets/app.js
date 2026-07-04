/* ============================================================
   app.js — マクロ作成アプリ
   テンプレ一覧 → フォーム自動生成 → ライブプレビュー → 出力
   ============================================================ */
"use strict";

(() => {
  const { qs, qsa, api, toast, download, debounce, escapeHtml } = NT;

  const sidebar = qs("#sidebar");
  const main = qs("#main");
  const statusDot = qs("#status-dot");
  const statusText = qs("#status-text");

  /** @type {Array<{id:string,name:string,category:string,description:string}>} */
  let templateList = [];
  /** @type {string|null} */
  let currentTemplateId = null;
  /** @type {object|null} 現在選択中のテンプレート詳細（vars含む） */
  let currentTemplate = null;
  /** @type {{txt:string, ttl:string}|null} */
  let lastRender = null;

  function setStatus(kind, label) {
    statusDot.className = `dot ${kind}`;
    statusText.textContent = label;
  }

  async function init() {
    try {
      templateList = await api("/api/templates");
    } catch (_) {
      renderSidebarError();
      return;
    }
    renderSidebar();
  }

  function renderSidebarError() {
    sidebar.innerHTML = `<div class="empty">
      <div class="empty-icon">!</div>
      <p>テンプレート一覧の取得に失敗しました。</p>
    </div>`;
  }

  function renderSidebar() {
    if (templateList.length === 0) {
      sidebar.innerHTML = `<div class="empty">
        <div class="empty-icon">◌</div>
        <p>テンプレートがまだ登録されていません。</p>
      </div>`;
      return;
    }

    const byCategory = new Map();
    for (const t of templateList) {
      if (!byCategory.has(t.category)) byCategory.set(t.category, []);
      byCategory.get(t.category).push(t);
    }

    const html = [];
    for (const [category, items] of byCategory) {
      html.push(`<div class="tpl-category">${escapeHtml(category)}</div>`);
      for (const t of items) {
        const active = t.id === currentTemplateId ? "active" : "";
        html.push(`
          <button class="tpl-item ${active}" data-id="${escapeHtml(t.id)}" type="button">
            <span class="tpl-name">${escapeHtml(t.name)}</span>
            <span class="tpl-desc">${escapeHtml(t.description)}</span>
          </button>
        `);
      }
    }
    sidebar.innerHTML = html.join("");

    qsa(".tpl-item", sidebar).forEach((btn) => {
      btn.addEventListener("click", () => selectTemplate(btn.dataset.id));
    });
  }

  async function selectTemplate(id) {
    if (id === currentTemplateId) return;
    try {
      currentTemplate = await api(`/api/templates/${encodeURIComponent(id)}`);
    } catch (_) {
      return;
    }
    currentTemplateId = id;
    lastRender = null;
    renderSidebar();
    renderWorkArea();
    setStatus("idle", currentTemplate.name);
    triggerRender();
  }

  function fieldHtml(v) {
    const req = v.required ? "required" : "";
    const label = `<label for="f-${v.name}">${escapeHtml(v.label)}${v.required ? " <span class=\"faint\">*</span>" : ""}</label>`;
    let control = "";

    if (v.type === "list") {
      control = `<textarea class="textarea mono" id="f-${v.name}" name="${v.name}" placeholder="${escapeHtml(v.placeholder || "")}" ${req}></textarea>
        <span class="list-hint">1行に1項目を入力してください</span>`;
    } else if (v.type === "choice") {
      const opts = (v.choices || [])
        .map((c) => `<option value="${escapeHtml(c)}" ${c === v.default ? "selected" : ""}>${escapeHtml(c)}</option>`)
        .join("");
      control = `<select class="select" id="f-${v.name}" name="${v.name}">${opts}</select>`;
    } else {
      const monoTypes = ["ip", "cidr", "int", "vlan", "asn"];
      const monoClass = monoTypes.includes(v.type) ? "mono" : "";
      const inputType = ["int", "vlan", "asn"].includes(v.type) ? "text" : "text";
      control = `<input class="input ${monoClass}" type="${inputType}" id="f-${v.name}" name="${v.name}"
        placeholder="${escapeHtml(v.placeholder || "")}" value="${escapeHtml(v.default ?? "")}" ${req}>`;
    }

    return `<div class="field" data-field="${v.name}">
      ${label}
      ${control}
      <span class="error-msg hidden" id="err-${v.name}"></span>
    </div>`;
  }

  function renderWorkArea() {
    const tpl = currentTemplate;
    const fieldsHtml = tpl.vars.map(fieldHtml).join("");

    main.innerHTML = `
      <div class="tpl-header">
        <div class="tpl-title">${escapeHtml(tpl.name)}</div>
        <div class="tpl-summary">${escapeHtml(tpl.description)}</div>
      </div>
      <div class="work-grid">
        <div class="card form-card">
          <div class="card-title">変数入力</div>
          <form id="var-form" novalidate>
            <div class="col">${fieldsHtml}</div>
          </form>
        </div>
        <div class="card preview-card">
          <div class="card-title">プレビュー</div>
          <pre class="code" id="preview-txt">ここに生成結果が表示されます</pre>
          <div class="preview-actions">
            <button class="btn btn-ghost" id="btn-copy" type="button">コピー</button>
            <button class="btn btn-ghost" id="btn-dl-txt" type="button">.txtダウンロード</button>
            <button class="btn btn-ghost" id="btn-dl-ttl" type="button">.ttlダウンロード</button>
          </div>
        </div>
      </div>
    `;

    const form = qs("#var-form", main);
    const debouncedRender = debounce(() => triggerRender(), 300);
    form.addEventListener("input", debouncedRender);
    form.addEventListener("change", debouncedRender);

    qs("#btn-copy", main).addEventListener("click", onCopy);
    qs("#btn-dl-txt", main).addEventListener("click", onDownloadTxt);
    qs("#btn-dl-ttl", main).addEventListener("click", onDownloadTtl);
  }

  function collectFormVars() {
    const tpl = currentTemplate;
    const values = {};
    for (const v of tpl.vars) {
      const el = qs(`#f-${v.name}`, main);
      if (!el) continue;
      values[v.name] = el.value;
    }
    return values;
  }

  function clearFieldErrors() {
    qsa(".error-msg", main).forEach((el) => {
      el.textContent = "";
      el.classList.add("hidden");
    });
    qsa(".input, .textarea, .select", main).forEach((el) => el.removeAttribute("aria-invalid"));
  }

  function applyFieldErrors(errors) {
    clearFieldErrors();
    for (const [name, msg] of Object.entries(errors)) {
      const errEl = qs(`#err-${name}`, main);
      const inputEl = qs(`#f-${name}`, main);
      if (errEl) {
        errEl.textContent = msg;
        errEl.classList.remove("hidden");
      }
      if (inputEl) inputEl.setAttribute("aria-invalid", "true");
      if (!errEl && name === "_template") {
        toast(msg, "err");
      }
    }
  }

  async function triggerRender() {
    if (!currentTemplateId) return;
    const vars = collectFormVars();
    setStatus("idle", "生成中…");

    let res;
    try {
      res = await api("/api/render", {
        method: "POST",
        body: { template_id: currentTemplateId, vars },
      });
    } catch (_) {
      setStatus("err", "生成失敗");
      return;
    }

    if (!res.ok) {
      applyFieldErrors(res.errors);
      lastRender = null;
      setStatus("err", "入力エラー");
      const previewEl = qs("#preview-txt", main);
      if (previewEl) previewEl.textContent = "入力を修正してください";
      return;
    }

    clearFieldErrors();
    lastRender = { txt: res.txt, ttl: res.ttl };
    const previewEl = qs("#preview-txt", main);
    if (previewEl) previewEl.textContent = res.txt;
    setStatus("ok", "生成完了");
  }

  async function onCopy() {
    if (!lastRender) {
      toast("先に有効な入力でプレビューを生成してください", "warn");
      return;
    }
    try {
      await navigator.clipboard.writeText(lastRender.txt);
      toast("コピーしました", "ok");
    } catch (_) {
      toast("コピーに失敗しました", "err");
    }
  }

  function onDownloadTxt() {
    if (!lastRender) {
      toast("先に有効な入力でプレビューを生成してください", "warn");
      return;
    }
    download(`${currentTemplateId}.txt`, lastRender.txt);
    toast(".txtをダウンロードしました", "ok");
  }

  function onDownloadTtl() {
    if (!lastRender) {
      toast("先に有効な入力でプレビューを生成してください", "warn");
      return;
    }
    download(`${currentTemplateId}.ttl`, lastRender.ttl);
    toast(".ttlをダウンロードしました", "ok");
  }

  init();
})();
