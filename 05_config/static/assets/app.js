/* コンフィグ管理アプリ — フロントエンド */
"use strict";

(() => {
  const { qs, qsa, escapeHtml, api, toast, confirm: confirmDialog, modal } = NT;

  const state = {
    devices: [],
    selectedDeviceId: null,
    snapshots: [],
    diffSelection: [], // 最大2件のスナップショットID
    diffView: "side", // "side" | "unified"
  };

  /* ============================================================
     タブ切替（デバイス / 検索）
     ============================================================ */
  function initTabs() {
    qsa("#view-tabs .tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        qsa("#view-tabs .tab").forEach((t) => {
          t.classList.remove("active");
          t.setAttribute("aria-selected", "false");
        });
        tab.classList.add("active");
        tab.setAttribute("aria-selected", "true");
        const view = tab.dataset.view;
        qs("#view-devices").classList.toggle("hidden", view !== "devices");
        qs("#view-search").classList.toggle("hidden", view !== "search");
      });
    });

    qsa("#diff-view-tabs .tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        qsa("#diff-view-tabs .tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.diffView = tab.dataset.diffview;
        renderDiffPanel();
      });
    });
  }

  /* ============================================================
     デバイス一覧・サイドバー
     ============================================================ */
  async function loadDevices() {
    state.devices = await api("/api/devices");
    renderDeviceList();
    if (state.devices.length === 0) {
      qs("#devices-empty").classList.remove("hidden");
      qs("#device-detail").classList.add("hidden");
      state.selectedDeviceId = null;
    } else {
      qs("#devices-empty").classList.add("hidden");
      if (state.selectedDeviceId == null || !state.devices.some((d) => d.id === state.selectedDeviceId)) {
        selectDevice(state.devices[0].id);
      }
    }
  }

  function renderDeviceList() {
    const root = qs("#device-list");
    root.innerHTML = "";
    for (const d of state.devices) {
      const el = document.createElement("div");
      el.className = "device-item" + (d.id === state.selectedDeviceId ? " active" : "");
      el.dataset.deviceId = String(d.id);
      el.setAttribute("role", "button");
      el.tabIndex = 0;
      el.innerHTML = `
        <span class="dot idle"></span>
        <div class="di-main">
          <span class="di-name">${escapeHtml(d.name)}</span>
          <span class="di-host mono">${escapeHtml(d.host)}</span>
        </div>
        <span class="badge">${d.snapshot_count}</span>
      `;
      el.addEventListener("click", () => selectDevice(d.id));
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter") selectDevice(d.id);
      });
      root.appendChild(el);
    }
  }

  function currentDevice() {
    return state.devices.find((d) => d.id === state.selectedDeviceId) || null;
  }

  async function selectDevice(deviceId) {
    state.selectedDeviceId = deviceId;
    state.diffSelection = [];
    renderDeviceList();
    const device = currentDevice();
    if (!device) return;

    qs("#device-detail").classList.remove("hidden");
    qs("#detail-name").textContent = device.name;
    qs("#detail-host").textContent = `${device.host}:${device.port} (${device.device_type})`;

    await loadSnapshots();
  }

  /* ============================================================
     スナップショット一覧
     ============================================================ */
  async function loadSnapshots() {
    const device = currentDevice();
    if (!device) return;
    state.snapshots = await api(`/api/devices/${device.id}/snapshots`);
    renderSnapshots();
  }

  function renderSnapshots() {
    const tbody = qs("#snapshots-tbody");
    tbody.innerHTML = "";
    const hasSnapshots = state.snapshots.length > 0;
    qs("#snapshots-empty").classList.toggle("hidden", hasSnapshots);
    qs("#snapshots-table").classList.toggle("hidden", !hasSnapshots);

    for (const s of state.snapshots) {
      const tr = document.createElement("tr");
      tr.dataset.snapshotId = String(s.id);
      const checked = state.diffSelection.includes(s.id);
      if (checked) tr.classList.add("selected");
      const diffBadge =
        s.diff_lines == null
          ? '<span class="faint">初版</span>'
          : `<span class="badge ${s.diff_lines > 0 ? "warn" : ""}">${s.diff_lines}行</span>`;
      tr.innerHTML = `
        <td><input type="checkbox" class="snap-select" ${checked ? "checked" : ""} aria-label="比較対象に選択"></td>
        <td class="mono">${escapeHtml(s.ts)}</td>
        <td class="mono">${s.line_count}</td>
        <td>${diffBadge}</td>
        <td>
          <button class="btn btn-sm btn-ghost" data-act="view">表示</button>
          <button class="btn btn-sm btn-danger" data-act="delete">削除</button>
        </td>
      `;
      qs(".snap-select", tr).addEventListener("change", (e) => onDiffCheck(s.id, e.target.checked));
      qs('[data-act="view"]', tr).addEventListener("click", () => viewSnapshot(s.id));
      qs('[data-act="delete"]', tr).addEventListener("click", () => deleteSnapshot(s.id));
      tbody.appendChild(tr);
    }
  }

  function onDiffCheck(snapshotId, checked) {
    if (checked) {
      if (state.diffSelection.length >= 2) {
        // 最も古い選択を捨てて新しいものを追加（常に直近2件を保持）
        state.diffSelection.shift();
      }
      state.diffSelection.push(snapshotId);
    } else {
      state.diffSelection = state.diffSelection.filter((id) => id !== snapshotId);
    }
    renderSnapshots();
    if (state.diffSelection.length === 2) {
      loadDiff();
    } else {
      qs("#diff-toolbar").classList.add("hidden");
      qs("#diff-panel").classList.add("hidden");
    }
  }

  qs("#btn-clear-diff").addEventListener("click", () => {
    state.diffSelection = [];
    renderSnapshots();
    qs("#diff-toolbar").classList.add("hidden");
    qs("#diff-panel").classList.add("hidden");
  });

  async function viewSnapshot(snapshotId) {
    const snap = await api(`/api/snapshots/${snapshotId}`);
    const tpl = qs("#tpl-snapshot-content");
    const frag = tpl.content.cloneNode(true);
    qs('[data-el="ts"]', frag).textContent = snap.ts;
    qs('[data-el="content"]', frag).textContent = snap.content;
    modal(frag, { label: "スナップショット表示" });
  }

  async function deleteSnapshot(snapshotId) {
    const ok = await confirmDialog("このスナップショットを削除しますか？", { danger: true, okLabel: "削除" });
    if (!ok) return;
    await api(`/api/snapshots/${snapshotId}`, { method: "DELETE" });
    toast("削除しました", "ok");
    state.diffSelection = state.diffSelection.filter((id) => id !== snapshotId);
    await loadSnapshots();
  }

  /* ============================================================
     取得 / インポート
     ============================================================ */
  qs("#btn-fetch").addEventListener("click", async () => {
    const device = currentDevice();
    if (!device) return;
    const btn = qs("#btn-fetch");
    const originalText = btn.textContent;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> 取得中…';
    try {
      const result = await api(`/api/fetch/${device.id}`, { method: "POST" });
      toast(`取得しました（${result.line_count}行）`, "ok");
      await loadDevices();
      await loadSnapshots();
    } catch (_) {
      // NT.api がエラートーストを表示済み
    } finally {
      btn.disabled = false;
      btn.textContent = originalText;
    }
  });

  qs("#btn-import").addEventListener("click", () => {
    const device = currentDevice();
    if (!device) return;
    const tpl = qs("#tpl-import-form");
    const frag = tpl.content.cloneNode(true);
    const textarea = qs("#import-content", frag);
    const close = modal(frag, { label: "ファイルから投入" });
    const box = document.querySelector(".modal-backdrop:last-child .modal");
    qs('[data-act="cancel"]', box).addEventListener("click", close);
    qs('[data-act="submit"]', box).addEventListener("click", async () => {
      const content = qs("#import-content", box).value;
      if (!content.trim()) {
        toast("本文を入力してください", "err");
        return;
      }
      try {
        const result = await api("/api/snapshots/import", {
          method: "POST",
          body: { device_id: device.id, content },
        });
        toast(`投入しました（${result.line_count}行）`, "ok");
        close();
        await loadDevices();
        await loadSnapshots();
      } catch (_) {
        /* トースト表示済み */
      }
    });
    textarea.focus?.();
  });

  /* ============================================================
     diff 表示
     ============================================================ */
  async function loadDiff() {
    const [a, b] = state.diffSelection;
    const diff = await api(`/api/diff?a=${a}&b=${b}`);
    state.lastDiff = diff;
    qs("#diff-a-label").textContent = `#${a}`;
    qs("#diff-b-label").textContent = `#${b}`;
    qs("#diff-toolbar").classList.remove("hidden");
    qs("#diff-panel").classList.remove("hidden");
    renderDiffPanel();
  }

  function renderDiffPanel() {
    const diff = state.lastDiff;
    const panel = qs("#diff-panel");
    if (!diff) return;
    if (state.diffView === "unified") {
      panel.innerHTML = `<pre class="diff-unified">${escapeHtml(diff.unified || "(差分なし)")}</pre>`;
      return;
    }
    const rows = diff.pairs
      .map((p) => {
        const leftCls = p.tag === "delete" || p.tag === "replace" ? "diff-del" : p.tag === "equal" ? "" : "diff-ctx";
        const rightCls = p.tag === "insert" || p.tag === "replace" ? "diff-add" : p.tag === "equal" ? "" : "diff-ctx";
        const leftText = p.left_text != null ? escapeHtml(p.left_text) : "";
        const rightText = p.right_text != null ? escapeHtml(p.right_text) : "";
        return `
          <div class="diff-row ${leftCls}"><span class="diff-lineno">${p.left_no ?? ""}</span><span>${leftText}</span></div>
        `.trim() + `__SPLIT__` + `
          <div class="diff-row ${rightCls}"><span class="diff-lineno">${p.right_no ?? ""}</span><span>${rightText}</span></div>
        `.trim();
      });
    const leftRows = rows.map((r) => r.split("__SPLIT__")[0]).join("");
    const rightRows = rows.map((r) => r.split("__SPLIT__")[1]).join("");
    panel.innerHTML = `
      <div class="diff-side">
        <div class="diff-col">${leftRows}</div>
        <div class="diff-col">${rightRows}</div>
      </div>
    `;
  }

  /* ============================================================
     デバイス追加・編集
     ============================================================ */
  function openDeviceForm(device = null) {
    const tpl = qs("#tpl-device-form");
    const frag = tpl.content.cloneNode(true);
    qs('[data-el="title"]', frag).textContent = device ? "デバイス編集" : "デバイス追加";
    qs('[data-el="pw-hint"]', frag).textContent = device ? "（変更する場合のみ入力）" : "";
    if (device) {
      qs("#f-name", frag).value = device.name;
      qs("#f-host", frag).value = device.host;
      qs("#f-port", frag).value = String(device.port);
      qs("#f-type", frag).value = device.device_type;
      qs("#f-username", frag).value = device.username;
    }
    const close = modal(frag, { label: device ? "デバイス編集" : "デバイス追加" });
    const box = document.querySelector(".modal-backdrop:last-child .modal");
    qs('[data-act="cancel"]', box).addEventListener("click", close);
    qs('[data-act="submit"]', box).addEventListener("click", async () => {
      const name = qs("#f-name", box).value.trim();
      const host = qs("#f-host", box).value.trim();
      const port = parseInt(qs("#f-port", box).value, 10) || 22;
      const deviceType = qs("#f-type", box).value.trim() || "cisco_ios";
      const username = qs("#f-username", box).value.trim();
      const password = qs("#f-password", box).value;
      const secret = qs("#f-secret", box).value;

      if (!name) {
        toast("名前を入力してください", "err");
        return;
      }
      if (!host) {
        toast("ホストを入力してください", "err");
        return;
      }

      const body = {
        name,
        host,
        port,
        device_type: deviceType,
        username,
        password: password || null,
        secret: secret || null,
      };

      try {
        if (device) {
          await api(`/api/devices/${device.id}`, { method: "PUT", body });
          toast("更新しました", "ok");
        } else {
          const created = await api("/api/devices", { method: "POST", body });
          toast("追加しました", "ok");
          state.selectedDeviceId = created.id;
        }
        close();
        await loadDevices();
        if (device) await selectDevice(device.id);
      } catch (_) {
        /* トースト表示済み */
      }
    });
    qs("#f-name", box).focus();
  }

  qs("#btn-add-device").addEventListener("click", () => openDeviceForm());
  qs("#btn-add-device-empty").addEventListener("click", () => openDeviceForm());
  qs("#btn-edit-device").addEventListener("click", () => {
    const device = currentDevice();
    if (device) openDeviceForm(device);
  });

  /* ============================================================
     検索
     ============================================================ */
  async function runSearch() {
    const q = qs("#search-input").value.trim();
    if (!q) {
      toast("検索語を入力してください", "err");
      return;
    }
    const hits = await api(`/api/search?q=${encodeURIComponent(q)}`);
    renderSearchResults(hits, q);
  }

  function renderSearchResults(hits, query) {
    const root = qs("#search-results");
    root.innerHTML = "";
    qs("#search-empty").classList.toggle("hidden", hits.length > 0);
    for (const h of hits) {
      const el = document.createElement("div");
      el.className = "card search-hit";
      el.innerHTML = `
        <div class="sh-meta">
          <span class="badge accent">${escapeHtml(h.device_name)}</span>
          <span class="mono">${escapeHtml(h.ts)}</span>
        </div>
        <div class="sh-snippet"></div>
      `;
      // snippet は FTS5 の [ ] マーカー or 生テキストを安全にハイライトへ変換
      const snippetEl = qs(".sh-snippet", el);
      snippetEl.innerHTML = highlightSnippet(h.snippet, query);
      el.addEventListener("click", async () => {
        await selectDevice(h.device_id);
        qsa("#view-tabs .tab").forEach((t) => {
          t.classList.toggle("active", t.dataset.view === "devices");
          t.setAttribute("aria-selected", t.dataset.view === "devices" ? "true" : "false");
        });
        qs("#view-devices").classList.remove("hidden");
        qs("#view-search").classList.add("hidden");
        viewSnapshot(h.snapshot_id);
      });
      root.appendChild(el);
    }
  }

  function highlightSnippet(snippet, query) {
    // FTS5 snippet() は [hit] 形式でマーカーを付ける。LIKEフォールバック時はマーカーが無いので生テキストのまま。
    const escaped = escapeHtml(snippet);
    if (escaped.includes("[") && escaped.includes("]")) {
      return escaped.replace(/\[([^\]]*)\]/g, "<mark>$1</mark>");
    }
    return escaped;
  }

  qs("#btn-search").addEventListener("click", runSearch);
  qs("#search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runSearch();
  });

  /* ============================================================
     初期化
     ============================================================ */
  initTabs();
  loadDevices().catch(() => {
    /* トースト表示済み */
  });
})();
