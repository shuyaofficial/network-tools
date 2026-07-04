/* ============================================================
   app.js — App4 FWポリシー管理 フロントエンド
   NT 名前空間（base.js）を利用。状態は最小限に保つ。
   ============================================================ */
"use strict";

(() => {
  const { qs, qsa, escapeHtml, api, toast, confirm: confirmDialog, modal, download } = NT;

  /* ---- 状態 ---- */
  const state = {
    rules: [],
    analysis: { findings: [], counts: { err: 0, warn: 0, info: 0 }, total: 0 },
    matchHitIds: new Set(),
  };

  const SEV_LABEL = { err: "重大", warn: "警告", info: "確認" };
  const TYPE_LABEL = {
    shadowed: "遮蔽（到達不能）",
    redundant: "冗長",
    duplicate: "重複",
    overlap: "部分交差",
  };

  /* ============================================================
     初期ロード
     ============================================================ */
  async function boot() {
    bindTopbar();
    bindMatchBar();
    bindPanel();
    bindImport();
    await refresh();
  }

  async function refresh() {
    const [rules, analysis] = await Promise.all([
      api("/api/rules"),
      api("/api/analysis"),
    ]);
    state.rules = rules;
    state.analysis = analysis;
    renderRules();
    renderAnalysisBadge();
    renderAnalysisPanel();
  }

  /* ============================================================
     ルール表の描画
     ============================================================ */
  function svcLabel(rule) {
    const proto = rule.proto;
    const port = rule.port;
    if (proto === "icmp" || proto === "any") return `${proto}`;
    return `${proto}/${port}`;
  }

  function renderRules() {
    const body = qs("#rules-body");
    const emptyWrap = qs("#rules-empty");
    const tbl = qs("#rules-tbl");
    const count = qs("#rules-count");

    if (state.rules.length === 0) {
      tbl.classList.add("hidden");
      count.textContent = "";
      emptyWrap.innerHTML = `
        <div class="empty">
          <div class="empty-icon">▚</div>
          <p>まだルールがありません。最初のFWルールを追加してください。上から順（seq 昇順）に評価されます。</p>
          <button class="btn btn-primary" id="empty-add">ルールを追加</button>
        </div>`;
      qs("#empty-add").addEventListener("click", () => openRuleModal(null));
      return;
    }

    tbl.classList.remove("hidden");
    emptyWrap.innerHTML = "";
    count.textContent = `${state.rules.length} 件`;

    body.innerHTML = state.rules.map((r, idx) => rowHtml(r, idx)).join("");

    // イベント委譲
    qsa("tr[data-id]", body).forEach((tr) => {
      const id = Number(tr.dataset.id);
      qs(".sw-enabled", tr).addEventListener("change", (e) => toggleEnabled(id, e.target.checked));
      qs("[data-act='up']", tr)?.addEventListener("click", () => moveRule(id, -1));
      qs("[data-act='down']", tr)?.addEventListener("click", () => moveRule(id, +1));
      qs("[data-act='edit']", tr).addEventListener("click", () => openRuleModal(id));
      qs("[data-act='del']", tr).addEventListener("click", () => deleteRule(id));
    });
  }

  function rowHtml(r, idx) {
    const isFirst = idx === 0;
    const isLast = idx === state.rules.length - 1;
    const actionBadge = r.action === "permit"
      ? `<span class="badge ok">permit</span>`
      : `<span class="badge err">deny</span>`;
    const hit = state.matchHitIds.has(r.id) ? " match-hit" : "";
    const disabledCls = r.enabled ? "" : " disabled";
    return `
      <tr data-id="${r.id}" class="${disabledCls}${hit}">
        <td class="col-seq">${r.seq}</td>
        <td class="col-en">
          <label class="switch">
            <input type="checkbox" class="sw-enabled" ${r.enabled ? "checked" : ""} aria-label="有効/無効">
            <span class="track"></span>
          </label>
        </td>
        <td>${escapeHtml(r.name) || '<span class="faint">—</span>'}</td>
        <td class="mono">${escapeHtml(r.src)}</td>
        <td class="mono">${escapeHtml(r.dst)}</td>
        <td class="mono">${escapeHtml(svcLabel(r))}</td>
        <td>${actionBadge}</td>
        <td class="muted">${escapeHtml(r.comment) || ""}</td>
        <td class="col-ops">
          <button class="btn btn-ghost btn-sm" data-act="up" ${isFirst ? "disabled" : ""} aria-label="上へ">↑</button>
          <button class="btn btn-ghost btn-sm" data-act="down" ${isLast ? "disabled" : ""} aria-label="下へ">↓</button>
          <button class="btn btn-ghost btn-sm" data-act="edit">編集</button>
          <button class="btn btn-ghost btn-sm" data-act="del" aria-label="削除">削除</button>
        </td>
      </tr>`;
  }

  /* ============================================================
     ルール操作（有効切替・並び替え・削除）
     ============================================================ */
  async function toggleEnabled(id, enabled) {
    const rule = state.rules.find((r) => r.id === id);
    if (!rule) return;
    try {
      await api(`/api/rules/${id}`, { method: "PUT", body: { ...ruleToInput(rule), enabled } });
      toast(enabled ? "ルールを有効化しました" : "ルールを無効化しました", "ok");
      await refresh();
    } catch (_) { await refresh(); }
  }

  async function moveRule(id, dir) {
    const ids = state.rules.map((r) => r.id);
    const pos = ids.indexOf(id);
    const target = pos + dir;
    if (target < 0 || target >= ids.length) return;
    [ids[pos], ids[target]] = [ids[target], ids[pos]];
    try {
      await api("/api/rules/reorder", { method: "POST", body: { ordered_ids: ids } });
      await refresh();
    } catch (_) { /* トーストは api 側 */ }
  }

  async function deleteRule(id) {
    const rule = state.rules.find((r) => r.id === id);
    const label = rule?.name || `seq ${rule?.seq}`;
    const ok = await confirmDialog(`ルール「${label}」を削除しますか？`, { okLabel: "削除", danger: true });
    if (!ok) return;
    try {
      await api(`/api/rules/${id}`, { method: "DELETE" });
      toast("ルールを削除しました", "ok");
      await refresh();
    } catch (_) { /* noop */ }
  }

  function ruleToInput(r) {
    return {
      name: r.name, src: r.src, dst: r.dst, proto: r.proto,
      port: r.port, action: r.action, enabled: r.enabled, comment: r.comment,
    };
  }

  /* ============================================================
     ルール編集モーダル
     ============================================================ */
  function openRuleModal(id) {
    const editing = id != null ? state.rules.find((r) => r.id === id) : null;
    const form = document.createElement("div");
    form.className = "rule-form";
    form.innerHTML = `
      <div class="modal-title">${editing ? "ルールを編集" : "ルールを追加"}</div>
      <div class="field">
        <label for="f-name">名前</label>
        <input class="input" id="f-name" maxlength="120" placeholder="Web許可">
      </div>
      <div class="form-row">
        <div class="field">
          <label for="f-src">送信元（CIDR / any）</label>
          <input class="input mono" id="f-src" placeholder="10.0.0.0/8 または any">
          <span class="error-msg" id="e-src"></span>
        </div>
        <div class="field">
          <label for="f-dst">宛先（CIDR / any）</label>
          <input class="input mono" id="f-dst" placeholder="any">
          <span class="error-msg" id="e-dst"></span>
        </div>
      </div>
      <div class="form-row">
        <div class="field">
          <label for="f-proto">プロトコル</label>
          <select class="select" id="f-proto">
            <option value="any">any</option>
            <option value="tcp">tcp</option>
            <option value="udp">udp</option>
            <option value="icmp">icmp</option>
          </select>
        </div>
        <div class="field">
          <label for="f-port">ポート（80 / 8000-8080 / any）</label>
          <input class="input mono" id="f-port" placeholder="any">
          <span class="error-msg" id="e-port"></span>
        </div>
        <div class="field">
          <label for="f-action">アクション</label>
          <select class="select" id="f-action">
            <option value="permit">permit</option>
            <option value="deny">deny</option>
          </select>
        </div>
      </div>
      <div class="field">
        <label for="f-comment">コメント</label>
        <input class="input" id="f-comment" maxlength="300" placeholder="任意">
      </div>
      <div class="modal-actions">
        <button class="btn" data-act="cancel">キャンセル</button>
        <button class="btn btn-primary" data-act="save">${editing ? "更新" : "追加"}</button>
      </div>`;

    const close = modal(form, { label: editing ? "ルール編集" : "ルール追加" });

    // 初期値
    const src = editing || { src: "any", dst: "any", proto: "any", port: "any", action: "permit" };
    qs("#f-name", form).value = editing?.name || "";
    qs("#f-src", form).value = src.src;
    qs("#f-dst", form).value = src.dst;
    qs("#f-proto", form).value = src.proto;
    qs("#f-port", form).value = src.port;
    qs("#f-action", form).value = src.action;
    qs("#f-comment", form).value = editing?.comment || "";

    const protoSel = qs("#f-proto", form);
    const portInput = qs("#f-port", form);
    const syncPortEnabled = () => {
      const p = protoSel.value;
      const disabled = p === "icmp" || p === "any";
      portInput.disabled = disabled;
      if (disabled) portInput.value = "any";
    };
    protoSel.addEventListener("change", syncPortEnabled);
    syncPortEnabled();

    qs("#f-name", form).focus();

    qs("[data-act='cancel']", form).addEventListener("click", () => close());
    qs("[data-act='save']", form).addEventListener("click", async () => {
      qsa(".error-msg", form).forEach((el) => (el.textContent = ""));
      qsa(".input[aria-invalid]", form).forEach((el) => el.removeAttribute("aria-invalid"));

      const payload = {
        name: qs("#f-name", form).value,
        src: qs("#f-src", form).value,
        dst: qs("#f-dst", form).value,
        proto: qs("#f-proto", form).value,
        port: qs("#f-port", form).value || "any",
        action: qs("#f-action", form).value,
        enabled: editing ? editing.enabled : true,
        comment: qs("#f-comment", form).value,
      };
      try {
        if (editing) {
          await api(`/api/rules/${editing.id}`, { method: "PUT", body: payload });
          toast("ルールを更新しました", "ok");
        } else {
          await api("/api/rules", { method: "POST", body: payload });
          toast("ルールを追加しました", "ok");
        }
        close();
        await refresh();
      } catch (e) {
        applyFieldErrors(form, e);
      }
    });
  }

  /* サーバの ValidationError / CIDR エラーをフィールド横に反映 */
  function applyFieldErrors(form, err) {
    const msg = String(err?.message || "");
    const map = [
      [/CIDR|アドレス/, "src", "dst"],
      [/ポート|port/i, "port"],
    ];
    let shown = false;
    // detail が "src" 等のフィールド名を含む pydantic 形式かをざっくり判定
    for (const [re, ...fields] of map) {
      if (re.test(msg)) {
        for (const f of fields) {
          if (msg.includes(f) || fields.length === 1) {
            const el = qs(`#e-${f}`, form);
            const input = qs(`#f-${f}`, form);
            if (el) { el.textContent = msg; input?.setAttribute("aria-invalid", "true"); shown = true; break; }
          }
        }
        if (shown) break;
      }
    }
    if (!shown) toast(msg || "入力を確認してください", "err");
  }

  /* ============================================================
     パケットマッチ検索
     ============================================================ */
  function bindMatchBar() {
    qs("#btn-match").addEventListener("click", runMatch);
    qs("#btn-match-clear").addEventListener("click", clearMatch);
    ["#m-src", "#m-dst", "#m-port"].forEach((sel) => {
      qs(sel).addEventListener("keydown", (e) => { if (e.key === "Enter") runMatch(); });
    });
    const protoSel = qs("#m-proto");
    const portInput = qs("#m-port");
    protoSel.addEventListener("change", () => {
      const icmp = protoSel.value === "icmp";
      portInput.disabled = icmp;
      if (icmp) portInput.value = "";
    });
  }

  async function runMatch() {
    const src = qs("#m-src").value.trim();
    const dst = qs("#m-dst").value.trim();
    const proto = qs("#m-proto").value;
    const port = qs("#m-port").value.trim() || "any";
    if (!src || !dst) { toast("送信元IPと宛先IPを入力してください", "warn"); return; }

    let res;
    try {
      res = await api("/api/match", {
        method: "POST",
        body: { src_ip: src, dst_ip: dst, proto, port },
      });
    } catch (_) { return; }

    state.matchHitIds = new Set((res.matched || []).map((m) => m.id));
    renderRules();
    renderMatchResult(res, { src, dst, proto, port });
  }

  function renderMatchResult(res, q) {
    const wrap = qs("#match-result-wrap");
    const portText = q.proto === "icmp" ? "" : `:${escapeHtml(q.port)}`;
    const flow = `<span class="mono">${escapeHtml(q.src)} → ${escapeHtml(q.dst)} ${escapeHtml(q.proto)}${portText}</span>`;

    if (res.implicit_deny) {
      wrap.innerHTML = `
        <div class="match-result implicit" role="status">
          <span class="dot warn"></span>
          <span>${flow} は どのルールにもマッチせず <strong>暗黙deny</strong> になります。</span>
        </div>`;
      return;
    }
    const a = res.applied;
    const kind = a.action === "permit" ? "permit" : "deny";
    const dotCls = a.action === "permit" ? "ok" : "err";
    const nameTxt = a.name ? `『${escapeHtml(a.name)}』` : "";
    const extra = res.matched.length > 1
      ? ` <span class="faint">（後続 ${res.matched.length - 1} 件も条件一致：先着で適用）</span>` : "";
    wrap.innerHTML = `
      <div class="match-result ${kind}" role="status">
        <span class="dot ${dotCls}"></span>
        <span>${flow} は ルール #${a.seq} ${nameTxt}にマッチ（<strong>${escapeHtml(a.action)}</strong>）${extra}</span>
      </div>`;
    scrollToRule(a.id);
  }

  function clearMatch() {
    qs("#m-src").value = "";
    qs("#m-dst").value = "";
    qs("#m-port").value = "";
    qs("#match-result-wrap").innerHTML = "";
    state.matchHitIds = new Set();
    renderRules();
  }

  function scrollToRule(id) {
    const tr = qs(`tr[data-id="${id}"]`);
    if (tr) tr.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  /* ============================================================
     分析バッジ・パネル
     ============================================================ */
  function renderAnalysisBadge() {
    const badge = qs("#analysis-badge");
    const text = qs("#analysis-badge-text");
    const dot = qs("#analysis-dot");
    const { total, counts } = state.analysis;

    if (state.rules.length === 0) { badge.hidden = true; return; }
    badge.hidden = false;

    badge.classList.remove("err", "warn", "accent", "ok");
    dot.className = "dot";
    if (total === 0) {
      text.textContent = "問題なし";
      badge.classList.add("ok");
      dot.classList.add("ok");
    } else if (counts.err > 0) {
      text.textContent = `問題 ${total} 件（重大 ${counts.err}）`;
      badge.classList.add("err");
      dot.classList.add("err");
    } else if (counts.warn > 0) {
      text.textContent = `問題 ${total} 件（警告 ${counts.warn}）`;
      badge.classList.add("warn");
      dot.classList.add("warn");
    } else {
      text.textContent = `確認 ${total} 件`;
      badge.classList.add("accent");
      dot.classList.add("warn");
    }
  }

  function renderAnalysisPanel() {
    const body = qs("#analysis-body");
    const findings = state.analysis.findings;
    if (findings.length === 0) {
      body.innerHTML = `
        <div class="empty">
          <div class="empty-icon">✓</div>
          <p>検出された問題はありません。shadow・冗長・重複・部分交差のいずれも見つかりませんでした。</p>
        </div>`;
      return;
    }
    body.innerHTML = findings.map((f) => findingHtml(f)).join("");
    qsa(".finding", body).forEach((el) => {
      el.addEventListener("click", () => {
        const rid = Number(el.dataset.rule);
        closePanel();
        scrollToRule(rid);
        flashRule(rid);
      });
    });
  }

  function findingHtml(f) {
    const dotCls = f.severity;
    return `
      <div class="finding" data-rule="${f.rule_id}" role="button" tabindex="0">
        <div class="finding-head">
          <span class="dot ${dotCls}"></span>
          <span class="finding-type">${escapeHtml(TYPE_LABEL[f.type] || f.type)}</span>
          <span class="badge ${f.severity}">${SEV_LABEL[f.severity] || f.severity}</span>
        </div>
        <div class="finding-detail">${escapeHtml(f.detail)}</div>
      </div>`;
  }

  function flashRule(id) {
    const tr = qs(`tr[data-id="${id}"]`);
    if (!tr) return;
    tr.classList.add("selected");
    setTimeout(() => tr.classList.remove("selected"), 1600);
  }

  function bindPanel() {
    qs("#analysis-badge").addEventListener("click", openPanel);
    qs("#btn-panel-close").addEventListener("click", closePanel);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closePanel();
    });
  }
  function openPanel() {
    const p = qs("#analysis-panel");
    p.classList.add("open");
    p.setAttribute("aria-hidden", "false");
  }
  function closePanel() {
    const p = qs("#analysis-panel");
    p.classList.remove("open");
    p.setAttribute("aria-hidden", "true");
  }

  /* ============================================================
     topbar: 追加・エクスポート・生成プレビュー
     ============================================================ */
  function bindTopbar() {
    qs("#btn-add").addEventListener("click", () => openRuleModal(null));

    const menu = qs("#export-menu");
    qs("#btn-export").addEventListener("click", (e) => {
      e.stopPropagation();
      menu.hidden = !menu.hidden;
    });
    document.addEventListener("click", (e) => {
      if (!menu.hidden && !e.target.closest(".dropdown")) menu.hidden = true;
    });
    qsa("[data-export]", menu).forEach((btn) => {
      btn.addEventListener("click", () => {
        menu.hidden = true;
        handleExport(btn.dataset.export);
      });
    });
  }

  async function handleExport(kind) {
    if (kind === "csv") {
      window.location.href = "/api/export.csv";
      return;
    }
    if (kind === "import") {
      qs("#import-file").click();
      return;
    }
    // asa / fortigate → プレビューモーダル
    if (state.rules.length === 0) { toast("出力するルールがありません", "warn"); return; }
    let text;
    try {
      text = await api(`/api/generate?vendor=${encodeURIComponent(kind)}`);
    } catch (_) { return; }
    openPreviewModal(kind, text);
  }

  function openPreviewModal(vendor, text) {
    const title = vendor === "asa" ? "Cisco ASA 構文" : "FortiGate 構文";
    const filename = vendor === "asa" ? "fwpolicy_asa.txt" : "fwpolicy_fortigate.txt";
    const box = document.createElement("div");
    box.className = "preview-modal";
    box.innerHTML = `
      <div class="modal-title">${escapeHtml(title)}</div>
      <pre class="code" id="preview-pre"></pre>
      <div class="preview-actions">
        <button class="btn" data-act="copy">コピー</button>
        <button class="btn" data-act="download">ダウンロード</button>
        <button class="btn btn-primary" data-act="close">閉じる</button>
      </div>`;
    qs("#preview-pre", box).textContent = text;
    const close = modal(box, { label: title });
    qs("[data-act='copy']", box).addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
        toast("コピーしました", "ok");
      } catch (_) { toast("コピーに失敗しました", "err"); }
    });
    qs("[data-act='download']", box).addEventListener("click", () => {
      download(filename, text, "text/plain");
    });
    qs("[data-act='close']", box).addEventListener("click", () => close());
  }

  /* ============================================================
     CSV インポート
     ============================================================ */
  function bindImport() {
    qs("#import-file").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      e.target.value = ""; // 同名連続選択を許可
      if (!file) return;
      const text = await file.text();
      const rows = Math.max(0, text.split(/\r?\n/).filter((l) => l.trim()).length - 1);
      const ok = await confirmDialog(
        `現在の ${state.rules.length} 件を、CSV の内容（約 ${rows} 件）で置き換えます。よろしいですか？`,
        { okLabel: "置き換える", danger: true, title: "CSVインポート" }
      );
      if (!ok) return;
      try {
        const res = await api("/api/import", {
          method: "POST",
          headers: { "Content-Type": "text/csv" },
          body: text,
        });
        toast(`${res.imported} 件をインポートしました`, "ok");
        clearMatch();
        await refresh();
      } catch (_) { /* エラー詳細は api トースト（行番号つき） */ }
    });
  }

  /* ---- start ---- */
  document.addEventListener("DOMContentLoaded", boot);
})();
