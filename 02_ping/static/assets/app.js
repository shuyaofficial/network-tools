"use strict";

/* ============================================================
   app.js — Ping実行・確認アプリ
   ============================================================ */

const SPARK_MAX_SAMPLES = 120;
const RECONNECT_DELAY_MS = 3000;

/** target_id -> { target, running, samples: [], canvas, els } */
const state = {
  targets: new Map(),
};

let eventSource = null;

function main() {
  wireTopbar();
  loadAll();
}

/* ---------- データ読み込み ---------- */

async function loadAll() {
  const [targets, status] = await Promise.all([
    NT.api("/api/targets"),
    NT.api("/api/status"),
  ]);

  state.targets.clear();
  for (const t of targets) {
    state.targets.set(t.id, {
      target: t,
      running: !!status[t.id]?.running,
      lastSample: status[t.id]?.last_sample || null,
      lossPct60: status[t.id]?.loss_pct_60 ?? null,
      samples: [],
      outageCount: 0,
      inOutage: false,
    });
  }

  render();
  connectStream();
  if (typeof NTSession !== "undefined") NTSession.init();
}

/* ---------- 選択ヘルパ（他モジュールから利用） ---------- */

function getSelectedTargetIds() {
  return [...state.targets.values()]
    .filter((e) => e.els?.select?.checked)
    .map((e) => e.target.id);
}

function getAllTargetIds() {
  return [...state.targets.keys()];
}

/* ---------- 描画 ---------- */

function render() {
  const grid = NT.qs("#target-grid");
  const empty = NT.qs("#empty-state");
  grid.innerHTML = "";

  if (state.targets.size === 0) {
    empty.classList.remove("hidden");
  } else {
    empty.classList.add("hidden");
  }

  for (const entry of state.targets.values()) {
    grid.appendChild(buildCard(entry));
  }

  updateRunningBadge();
}

function updateRunningBadge() {
  const count = [...state.targets.values()].filter((e) => e.running).length;
  NT.qs("#running-badge").textContent = `実行中 ${count}`;
}

function buildCard(entry) {
  const tpl = NT.qs("#tpl-target-card");
  const node = tpl.content.firstElementChild.cloneNode(true);
  node.dataset.targetId = entry.target.id;

  const els = {
    select: NT.qs('[data-el="select"]', node),
    dot: NT.qs('[data-el="dot"]', node),
    name: NT.qs('[data-el="name"]', node),
    host: NT.qs('[data-el="host"]', node),
    rtt: NT.qs('[data-el="rtt"]', node),
    loss: NT.qs('[data-el="loss"]', node),
    canvas: NT.qs('[data-el="canvas"]', node),
    outageBadge: NT.qs('[data-el="outage-badge"]', node),
    outageCount: NT.qs('[data-el="outage-count"]', node),
  };

  els.name.textContent = entry.target.name;
  els.host.textContent = entry.target.host;

  const toggleBtn = NT.qs('[data-act="toggle"]', node);
  toggleBtn.addEventListener("click", () => toggleTarget(entry.target.id));
  NT.qs('[data-act="csv"]', node).addEventListener("click", () => downloadCsv(entry.target));
  NT.qs('[data-act="delete"]', node).addEventListener("click", () => deleteTarget(entry.target));
  NT.qs('[data-act="menu-delete"]', node).addEventListener("click", () => deleteTarget(entry.target));
  NT.qs('[data-act="traceroute"]', node).addEventListener("click", () => {
    if (typeof NTModals !== "undefined") NTModals.runTraceroute(entry.target);
  });
  els.outageCount.addEventListener("click", () => {
    if (typeof NTModals !== "undefined") NTModals.showOutages(entry.target);
  });

  entry.els = els;
  applyCardState(entry);
  return node;
}

function applyCardState(entry) {
  const { els } = entry;
  if (!els) return;

  const dotClass = entry.running
    ? (entry.lastSample && entry.lastSample.ok ? "ok" : entry.lastSample ? "err" : "idle")
    : "idle";
  els.dot.className = `dot ${dotClass}`;

  if (entry.lastSample && entry.lastSample.ok && entry.lastSample.rtt_ms != null) {
    els.rtt.innerHTML = `${entry.lastSample.rtt_ms.toFixed(1)}<small>ms</small>`;
  } else if (entry.running) {
    els.rtt.innerHTML = `--<small>ms</small>`;
  } else {
    els.rtt.innerHTML = `--<small>ms</small>`;
  }

  const lossText = entry.lossPct60 != null ? `loss ${entry.lossPct60}%` : "loss --%";
  els.loss.textContent = lossText;

  const node = els.canvas.closest(".target-card");
  const toggleBtn = NT.qs('[data-act="toggle"]', node);
  toggleBtn.textContent = entry.running ? "停止" : "開始";

  els.outageBadge.classList.toggle("hidden", !entry.inOutage);
  const outageCount = entry.outageCount || 0;
  els.outageCount.textContent = `断${outageCount}`;
  els.outageCount.classList.toggle("hidden", outageCount === 0);

  drawSparkline(entry);
}

function drawSparkline(entry) {
  const canvas = entry.els?.canvas;
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const samples = entry.samples.slice(-SPARK_MAX_SAMPLES);
  if (samples.length === 0) return;

  const okRtts = samples.filter((s) => s.ok && s.rtt_ms != null).map((s) => s.rtt_ms);
  const maxRtt = okRtts.length ? Math.max(...okRtts, 1) : 1;
  const stepX = w / Math.max(SPARK_MAX_SAMPLES - 1, 1);
  const offset = SPARK_MAX_SAMPLES - samples.length;

  const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#34D399";
  const err = getComputedStyle(document.documentElement).getPropertyValue("--err").trim() || "#F87171";

  ctx.beginPath();
  ctx.strokeStyle = accent;
  ctx.lineWidth = 1.5;
  let started = false;
  samples.forEach((s, i) => {
    if (!s.ok || s.rtt_ms == null) return;
    const x = (offset + i) * stepX;
    const y = h - 6 - (s.rtt_ms / maxRtt) * (h - 12);
    if (!started) {
      ctx.moveTo(x, y);
      started = true;
    } else {
      ctx.lineTo(x, y);
    }
  });
  if (started) ctx.stroke();

  ctx.fillStyle = err;
  samples.forEach((s, i) => {
    if (s.ok) return;
    const x = (offset + i) * stepX;
    ctx.beginPath();
    ctx.arc(x, h - 4, 2, 0, Math.PI * 2);
    ctx.fill();
  });
}

/* ---------- アクション ---------- */

async function toggleTarget(id) {
  const entry = state.targets.get(id);
  if (!entry) return;
  if (entry.running) {
    await NT.api(`/api/targets/${id}/stop`, { method: "POST" });
    entry.running = false;
  } else {
    await NT.api(`/api/targets/${id}/start`, { method: "POST" });
    entry.running = true;
  }
  applyCardState(entry);
  updateRunningBadge();
}

async function deleteTarget(target) {
  const ok = await NT.confirm(`「${target.name}」を削除しますか？監視も停止されます。`, {
    okLabel: "削除",
    danger: true,
    title: "ターゲット削除",
  });
  if (!ok) return;
  await NT.api(`/api/targets/${target.id}`, { method: "DELETE" });
  state.targets.delete(target.id);
  render();
  NT.toast(`「${target.name}」を削除しました`, "ok");
}

function downloadCsv(target) {
  const url = `/api/history.csv?target_id=${encodeURIComponent(target.id)}`;
  const a = document.createElement("a");
  a.href = url;
  a.download = `history_${target.id}.csv`;
  a.click();
}

async function startAll() {
  await NT.api("/api/start-all", { method: "POST" });
  for (const entry of state.targets.values()) entry.running = true;
  render();
}

async function stopAll() {
  await NT.api("/api/stop-all", { method: "POST" });
  for (const entry of state.targets.values()) entry.running = false;
  render();
}

/* ---------- 追加モーダル ---------- */

function openAddModal() {
  const wrap = document.createElement("div");
  wrap.innerHTML = `
    <div class="modal-title">ターゲットを追加</div>
    <div class="target-form">
      <div class="field">
        <label for="f-name">名前</label>
        <input class="input" id="f-name" placeholder="例: 本社ルータ">
      </div>
      <div class="field">
        <label for="f-host">ホスト（IP / ホスト名）</label>
        <input class="input mono" id="f-host" placeholder="例: 192.168.1.1">
        <span class="error-msg hidden" id="f-host-err"></span>
      </div>
      <div class="field">
        <label for="f-group">グループ（任意）</label>
        <input class="input" id="f-group" placeholder="例: 拠点A">
      </div>
      <div class="field">
        <label for="f-interval">監視間隔（秒・0.2〜10）</label>
        <input class="input mono" id="f-interval" type="number" min="0.2" max="10" step="0.1" value="1.0">
      </div>
      <div class="field">
        <label for="f-src-ip">送信元IP（任意）</label>
        <input class="input mono" id="f-src-ip" placeholder="例: 192.168.1.10">
        <span class="error-msg hidden" id="f-src-ip-err"></span>
      </div>
      <div class="field">
        <label for="f-size">パケットサイズ（任意・既定56）</label>
        <input class="input mono" id="f-size" type="number" min="1" max="65500" step="1" placeholder="56">
      </div>
    </div>
    <div class="modal-actions">
      <button class="btn" data-act="cancel">キャンセル</button>
      <button class="btn btn-primary" data-act="submit">追加</button>
    </div>
  `;

  const close = NT.modal(wrap, { label: "ターゲットを追加" });

  NT.qs('[data-act="cancel"]', wrap).addEventListener("click", close);
  NT.qs('[data-act="submit"]', wrap).addEventListener("click", async () => {
    const name = NT.qs("#f-name", wrap).value.trim();
    const host = NT.qs("#f-host", wrap).value.trim();
    const group = NT.qs("#f-group", wrap).value.trim();
    const interval = parseFloat(NT.qs("#f-interval", wrap).value) || 1.0;
    const srcIpRaw = NT.qs("#f-src-ip", wrap).value.trim();
    const sizeRaw = NT.qs("#f-size", wrap).value.trim();
    const errEl = NT.qs("#f-host-err", wrap);

    if (!name) {
      NT.toast("名前を入力してください", "err");
      return;
    }
    if (!host) {
      errEl.textContent = "ホストを入力してください";
      errEl.classList.remove("hidden");
      NT.qs("#f-host", wrap).setAttribute("aria-invalid", "true");
      return;
    }

    const body = { name, host, group, interval };
    if (srcIpRaw) body.src_ip = srcIpRaw;
    if (sizeRaw) body.size = parseInt(sizeRaw, 10);

    try {
      const created = await NT.api("/api/targets", {
        method: "POST",
        body,
      });
      state.targets.set(created.id, {
        target: created,
        running: false,
        lastSample: null,
        lossPct60: null,
        samples: [],
        outageCount: 0,
        inOutage: false,
      });
      render();
      close();
      NT.toast(`「${created.name}」を追加しました`, "ok");
    } catch (e) {
      // NT.api がトースト表示済み
    }
  });
}

/* ---------- SSE ---------- */

function connectStream() {
  if (eventSource) {
    eventSource.close();
  }
  eventSource = new EventSource("/api/stream");

  eventSource.onmessage = (ev) => {
    let data;
    try {
      data = JSON.parse(ev.data);
    } catch (_) {
      return;
    }
    if (data.type === "sample") {
      onSample(data);
    } else if (data.type === "outage") {
      onOutage(data);
    }
  };

  eventSource.onerror = () => {
    eventSource.close();
    eventSource = null;
    setTimeout(connectStream, RECONNECT_DELAY_MS);
    NT.toast("サーバとの接続が切れました。再接続します…", "warn");
  };
}

function onSample(data) {
  const entry = state.targets.get(data.target_id);
  if (!entry) return;
  entry.lastSample = { ts: data.ts, rtt_ms: data.rtt_ms, ok: data.ok };
  entry.samples.push({ ts: data.ts, rtt_ms: data.rtt_ms, ok: data.ok });
  if (entry.samples.length > SPARK_MAX_SAMPLES) {
    entry.samples.splice(0, entry.samples.length - SPARK_MAX_SAMPLES);
  }
  entry.running = true;

  const recent60 = entry.samples.slice(-60);
  if (recent60.length) {
    const okCount = recent60.filter((s) => s.ok).length;
    entry.lossPct60 = Math.round(((recent60.length - okCount) / recent60.length) * 1000) / 10;
  }

  applyCardState(entry);
  updateRunningBadge();
}

function onOutage(data) {
  const entry = state.targets.get(data.target_id);
  if (!entry) return;
  if (data.event === "start") {
    entry.inOutage = true;
    entry.outageCount = (entry.outageCount || 0) + 1;
  } else if (data.event === "end") {
    entry.inOutage = false;
  }
  applyCardState(entry);
}

/* ---------- topbar配線 ---------- */

function wireTopbar() {
  NT.qs("#btn-add-target").addEventListener("click", openAddModal);
  NT.qs("#btn-add-target-empty").addEventListener("click", openAddModal);
  NT.qs("#btn-start-all").addEventListener("click", startAll);
  NT.qs("#btn-stop-all").addEventListener("click", stopAll);
}

document.addEventListener("DOMContentLoaded", main);
