/* app.js — 事後ログ取得・管理アプリ */
"use strict";

(() => {
  const { qs, qsa, escapeHtml, api, toast, modal } = NT;

  const state = {
    devices: [],
    commandSets: [],
    activePhase: "before",
    runPollTimer: null,
    currentRunId: null,
    currentLogPath: null,
    diffMode: "side",
  };

  /* ============================================================
     タブ切替
     ============================================================ */
  function initTabs() {
    qsa("#main-tabs .tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        qsa("#main-tabs .tab").forEach((b) => b.classList.toggle("active", b === btn));
        qsa(".tab-panel").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== target));
        if (target === "logs") loadLogsTree();
        if (target === "diff") loadDiffSelectors();
      });
    });
  }

  /* ============================================================
     デバイス管理
     ============================================================ */
  async function loadDevices() {
    state.devices = await api("/api/devices");
    renderDeviceList();
  }

  function renderDeviceList() {
    const root = qs("#device-list");
    root.innerHTML = "";
    if (state.devices.length === 0) {
      root.innerHTML = `<div class="empty"><div class="empty-icon">◌</div><p>デバイスがありません。「追加」から登録してください。</p></div>`;
      return;
    }
    for (const d of state.devices) {
      const row = document.createElement("label");
      row.className = "device-item";
      row.innerHTML = `
        <input type="checkbox" class="device-check" data-id="${d.id}">
        <span class="device-meta">
          <span class="device-name">${escapeHtml(d.name)}</span><br>
          <span class="device-host">${escapeHtml(d.host)}:${d.port}</span>
        </span>
        <span class="device-actions">
          <button class="btn btn-sm btn-ghost" data-act="edit" data-id="${d.id}" type="button">編集</button>
        </span>`;
      root.appendChild(row);
    }
    qsa("[data-act='edit']", root).forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        openDeviceModal(Number(btn.dataset.id));
      });
    });
  }

  function getSelectedDeviceIds() {
    return qsa(".device-check:checked").map((el) => Number(el.dataset.id));
  }

  function openDeviceModal(deviceId /* number | null */) {
    const existing = deviceId ? state.devices.find((d) => d.id === deviceId) : null;
    const content = document.createElement("div");
    content.innerHTML = `
      <div class="modal-title">${existing ? "デバイス編集" : "デバイス追加"}</div>
      <div class="col" style="gap:10px">
        <div class="field">
          <label for="m-name">デバイス名</label>
          <input class="input" id="m-name" value="${existing ? escapeHtml(existing.name) : ""}">
        </div>
        <div class="row" style="gap:8px">
          <div class="field grow">
            <label for="m-host">ホスト</label>
            <input class="input mono" id="m-host" value="${existing ? escapeHtml(existing.host) : ""}">
          </div>
          <div class="field" style="width:90px">
            <label for="m-port">ポート</label>
            <input class="input mono" id="m-port" value="${existing ? existing.port : 22}">
          </div>
        </div>
        <div class="row" style="gap:8px">
          <div class="field grow">
            <label for="m-type">device_type</label>
            <select class="select" id="m-type">
              <option value="cisco_ios">cisco_ios</option>
              <option value="cisco_xe">cisco_xe</option>
              <option value="cisco_nxos">cisco_nxos</option>
              <option value="cisco_asa">cisco_asa</option>
              <option value="juniper_junos">juniper_junos</option>
              <option value="arista_eos">arista_eos</option>
            </select>
          </div>
          <div class="field grow">
            <label for="m-username">ユーザー名</label>
            <input class="input mono" id="m-username" value="${existing ? escapeHtml(existing.username) : ""}">
          </div>
        </div>
        <div class="field">
          <label for="m-password">パスワード</label>
          <input class="input" id="m-password" type="password" placeholder="${existing && existing.has_password ? "保存済み（変更する場合のみ入力）" : ""}">
        </div>
        <div class="field">
          <label for="m-secret">enable secret（任意）</label>
          <input class="input" id="m-secret" type="password" placeholder="${existing && existing.has_password ? "変更する場合のみ入力" : ""}">
        </div>
      </div>
      <div class="modal-actions">
        ${existing ? '<button class="btn btn-danger" id="m-delete" type="button">削除</button>' : ""}
        <button class="btn" id="m-cancel" type="button">キャンセル</button>
        <button class="btn btn-primary" id="m-save" type="button">保存</button>
      </div>`;

    const close = modal(content, { label: existing ? "デバイス編集" : "デバイス追加" });
    if (existing) qs("#m-type", content).value = existing.device_type;

    qs("#m-cancel", content).addEventListener("click", () => close());
    if (existing) {
      qs("#m-delete", content).addEventListener("click", async () => {
        const confirmed = await NT.confirm(`「${existing.name}」を削除しますか？`, { danger: true, okLabel: "削除" });
        if (!confirmed) return;
        await api(`/api/devices/${existing.id}`, { method: "DELETE" });
        toast("削除しました", "ok");
        close();
        loadDevices();
      });
    }
    qs("#m-save", content).addEventListener("click", async () => {
      const body = {
        name: qs("#m-name", content).value.trim(),
        host: qs("#m-host", content).value.trim(),
        port: Number(qs("#m-port", content).value) || 22,
        device_type: qs("#m-type", content).value,
        username: qs("#m-username", content).value.trim(),
        password: qs("#m-password", content).value || null,
        secret: qs("#m-secret", content).value || null,
      };
      if (!body.name || !body.host) {
        toast("デバイス名とホストは必須です", "err");
        return;
      }
      if (existing) {
        await api(`/api/devices/${existing.id}`, { method: "PUT", body });
      } else {
        await api("/api/devices", { method: "POST", body });
      }
      toast("保存しました", "ok");
      close();
      loadDevices();
    });
  }

  /* ============================================================
     コマンドセット
     ============================================================ */
  async function loadCommandSets() {
    state.commandSets = await api("/api/command-sets");
    const sel = qs("#select-cmdset");
    sel.innerHTML = state.commandSets
      .map((cs) => `<option value="${cs.id}">${escapeHtml(cs.name)}</option>`)
      .join("");
  }

  /* ============================================================
     フェーズ切替
     ============================================================ */
  function initPhaseTabs() {
    qsa("#phase-tabs .tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activePhase = btn.dataset.phase;
        qsa("#phase-tabs .tab").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });
  }

  /* ============================================================
     実行
     ============================================================ */
  async function startCollect() {
    const caseName = qs("#input-case").value.trim();
    const workName = qs("#input-work").value.trim();
    const deviceIds = getSelectedDeviceIds();
    const cmdSetId = Number(qs("#select-cmdset").value);

    if (!caseName || !workName) {
      toast("案件名と作業名を入力してください", "err");
      return;
    }
    if (deviceIds.length === 0) {
      toast("デバイスを1つ以上選択してください", "err");
      return;
    }
    if (!cmdSetId) {
      toast("コマンドセットを選択してください", "err");
      return;
    }

    const res = await api("/api/collect", {
      method: "POST",
      body: {
        case_name: caseName,
        work_name: workName,
        phase: state.activePhase,
        device_ids: deviceIds,
        command_set_id: cmdSetId,
      },
    });
    state.currentRunId = res.run_id;
    qs("#run-progress-card").style.display = "";
    startRunPolling(res.run_id);
    toast("収集を開始しました", "ok");
  }

  function startRunPolling(runId) {
    if (state.runPollTimer) clearInterval(state.runPollTimer);
    const poll = async () => {
      const run = await api(`/api/runs/${runId}`);
      renderRunProgress(run);
      if (run.status !== "running") {
        clearInterval(state.runPollTimer);
        state.runPollTimer = null;
        loadRuns();
      }
    };
    poll();
    state.runPollTimer = setInterval(poll, 1000);
  }

  function renderRunProgress(run) {
    const root = qs("#run-progress-list");
    root.innerHTML = "";
    for (const item of run.items) {
      const row = document.createElement("div");
      row.className = "progress-item";
      const dotClass = item.status === "ok" ? "ok" : "err";
      row.innerHTML = `
        <span class="dot ${dotClass}"></span>
        <span class="progress-name">${escapeHtml(item.device_name)}</span>
        <span class="badge ${item.status === "ok" ? "ok" : "err"}">${item.status === "ok" ? "成功" : "失敗"}</span>
        ${item.error ? `<span class="progress-error">${escapeHtml(item.error)}</span>` : ""}`;
      root.appendChild(row);
    }
    if (run.status === "running" && run.items.length === 0) {
      root.innerHTML = `<div class="row" style="gap:8px"><span class="spinner"></span><span class="muted">開始しています…</span></div>`;
    }
  }

  const STATUS_LABEL = { running: "実行中", done: "完了", partial: "一部失敗", failed: "失敗" };
  const STATUS_DOT = { running: "idle", done: "ok", partial: "warn", failed: "err" };

  async function loadRuns() {
    const runs = await api("/api/runs");
    const tbody = qs("#runs-tbody");
    const empty = qs("#runs-empty");
    tbody.innerHTML = "";
    if (runs.length === 0) {
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");
    for (const r of runs) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${r.id}</td>
        <td>${escapeHtml(r.case_name)}</td>
        <td>${escapeHtml(r.work_name)}</td>
        <td>${r.phase === "before" ? "作業前" : "作業後"}</td>
        <td class="mono">${escapeHtml(r.started_at)}</td>
        <td><span class="dot ${STATUS_DOT[r.status]}"></span> ${STATUS_LABEL[r.status] || r.status}</td>`;
      tbody.appendChild(tr);
    }
  }

  /* ============================================================
     ログ閲覧
     ============================================================ */
  async function loadLogsTree() {
    const tree = await api("/api/logs/tree");
    const root = qs("#logs-tree");
    root.innerHTML = "";
    const cases = Object.keys(tree);
    if (cases.length === 0) {
      root.innerHTML = `<div class="empty"><div class="empty-icon">◌</div><p>まだログがありません。</p></div>`;
      return;
    }
    for (const caseName of cases) {
      const caseEl = document.createElement("div");
      caseEl.className = "tree-case";
      const worksHtml = Object.entries(tree[caseName])
        .map(([workName, files]) => {
          const filesHtml = files
            .map((f) => {
              const relPath = `${caseName}/${workName}/${f}`;
              return `<button class="tree-file" data-path="${escapeHtml(relPath)}" type="button">${escapeHtml(f)}</button>`;
            })
            .join("");
          return `<div class="tree-work-name">${escapeHtml(workName)}</div>${filesHtml}`;
        })
        .join("");
      caseEl.innerHTML = `<div class="tree-case-name">${escapeHtml(caseName)}</div>${worksHtml}`;
      root.appendChild(caseEl);
    }
    qsa(".tree-file", root).forEach((btn) => {
      btn.addEventListener("click", () => openLogFile(btn.dataset.path));
    });
  }

  async function openLogFile(path) {
    const res = await api(`/api/logs/content?path=${encodeURIComponent(path)}`);
    state.currentLogPath = path;
    qs("#logs-current-path").textContent = path;
    qs("#logs-content").textContent = res.content;
    qs("#logs-empty").classList.add("hidden");
    qsa(".tree-file").forEach((el) => el.classList.toggle("active", el.dataset.path === path));
  }

  async function runSearch(q) {
    const root = qs("#search-results");
    if (!q) {
      root.innerHTML = "";
      return;
    }
    const hits = await api(`/api/logs/search?q=${encodeURIComponent(q)}`);
    root.innerHTML = "";
    if (hits.length === 0) {
      root.innerHTML = `<div class="muted" style="font-size:var(--t-sm)">一致なし</div>`;
      return;
    }
    for (const hit of hits) {
      const btn = document.createElement("button");
      btn.className = "search-hit";
      btn.type = "button";
      btn.innerHTML = `<span class="hit-path">${escapeHtml(hit.path)}:${hit.line_no}</span><span class="hit-line">${escapeHtml(hit.line)}</span>`;
      btn.addEventListener("click", () => openLogFile(hit.path));
      root.appendChild(btn);
    }
  }

  /* ============================================================
     差分
     ============================================================ */
  async function loadDiffSelectors() {
    const tree = await api("/api/logs/tree");
    const paths = [];
    for (const [caseName, works] of Object.entries(tree)) {
      for (const [workName, files] of Object.entries(works)) {
        for (const f of files) paths.push(`${caseName}/${workName}/${f}`);
      }
    }
    const options = paths.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
    qs("#select-diff-a").innerHTML = options;
    qs("#select-diff-b").innerHTML = options;
  }

  async function runDiff() {
    const a = qs("#select-diff-a").value;
    const b = qs("#select-diff-b").value;
    if (!a || !b) {
      toast("2つのログファイルを選んでください", "err");
      return;
    }
    const res = await api(`/api/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
    qs("#diff-empty").classList.add("hidden");
    renderDiffSide(res.pairs);
    qs("#diff-unified").textContent = res.unified || "(差分なし)";
  }

  function renderDiffSide(pairs) {
    const table = document.createElement("table");
    table.className = "diff-table";
    const rows = pairs
      .map((p) => {
        const rowClass = `diff-${p.tag}`;
        const leftNo = p.left_no ?? "";
        const rightNo = p.right_no ?? "";
        const leftText = p.left_text != null ? escapeHtml(p.left_text) : "";
        const rightText = p.right_text != null ? escapeHtml(p.right_text) : "";
        return `<tr class="${rowClass}">
          <td class="lineno">${leftNo}</td><td class="left-cell">${leftText}</td>
          <td class="lineno">${rightNo}</td><td class="right-cell">${rightText}</td>
        </tr>`;
      })
      .join("");
    table.innerHTML = `<tbody>${rows}</tbody>`;
    const root = qs("#diff-side");
    root.innerHTML = "";
    root.appendChild(table);
  }

  function initDiffModeTabs() {
    qsa("#diff-mode-tabs .tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.diffMode = btn.dataset.mode;
        qsa("#diff-mode-tabs .tab").forEach((b) => b.classList.toggle("active", b === btn));
        qs("#diff-side").classList.toggle("hidden", state.diffMode !== "side");
        qs("#diff-unified").classList.toggle("hidden", state.diffMode !== "unified");
      });
    });
  }

  /* ============================================================
     初期化
     ============================================================ */
  function init() {
    initTabs();
    initPhaseTabs();
    initDiffModeTabs();

    qs("#btn-device-add").addEventListener("click", () => openDeviceModal(null));
    qs("#btn-collect").addEventListener("click", startCollect);
    qs("#btn-diff-run").addEventListener("click", runDiff);
    qs("#input-search").addEventListener("input", NT.debounce((e) => runSearch(e.target.value.trim()), 300));

    loadDevices();
    loadCommandSets();
    loadRuns();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
