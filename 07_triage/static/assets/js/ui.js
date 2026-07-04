/* ============================================================
   ui.js — 画面制御。入力→解析→スレッド表示、相棒ループ、
   セッション保存/読込/削除、空状態。
   NT（base.js）と MD（markdown.js）と TriageStream（stream.js）に依存。
   ============================================================ */
"use strict";

(() => {
  const { qs, qsa, escapeHtml, api, toast, confirm: confirmDialog, fmtTime } = NT;

  // ---- 状態 ----
  // history: これまでの user/assistant 全文（{role, content}）。API へ毎回送る。
  const state = {
    history: [],
    streaming: false,
    activeStream: null,
    activeSessionId: null,
  };

  // ---- 要素参照 ----
  const el = {
    notice: qs("#notice-bar"),
    noticeClose: qs("#notice-close"),
    modelName: qs("#model-name"),
    modelDot: qs("#model-dot"),
    sessionList: qs("#session-list"),
    sessionEmpty: qs("#session-empty"),
    btnNew: qs("#btn-new"),
    inputPanel: qs("#input-panel"),
    inputBody: qs("#input-body"),
    inputCollapsed: qs("#input-collapsed"),
    btnExpand: qs("#btn-expand-input"),
    inSymptoms: qs("#in-symptoms"),
    inEvidence: qs("#in-evidence"),
    inContext: qs("#in-context"),
    btnAnalyze: qs("#btn-analyze"),
    thread: qs("#thread"),
    threadEmpty: qs("#thread-empty"),
    tplTurn: qs("#tpl-turn"),
  };

  // ---- 告知バー ----
  const NOTICE_KEY = "nt_triage_notice_dismissed";
  if (localStorage.getItem(NOTICE_KEY) === "1") el.notice.classList.add("hidden");
  el.noticeClose.addEventListener("click", () => {
    el.notice.classList.add("hidden");
    try { localStorage.setItem(NOTICE_KEY, "1"); } catch (_e) {}
  });

  // ---- meta 読み込み（モデル名・認証状態） ----
  async function loadMeta() {
    try {
      const meta = await api("/api/meta");
      el.modelName.textContent = meta.model || "unknown";
      el.modelDot.className = meta.credentials ? "dot ok" : "dot err";
      el.modelDot.title = meta.credentials ? "API認証あり" : "API認証なし";
      if (!meta.credentials) {
        toast("ANTHROPIC_API_KEY が未設定です。解析を実行するとエラーになります。", "warn", 5000);
      }
    } catch (_e) {
      el.modelName.textContent = "接続不可";
      el.modelDot.className = "dot err";
    }
  }

  // ---- 入力パネルの折りたたみ ----
  function collapseInput() {
    el.inputBody.classList.add("hidden");
    el.inputCollapsed.classList.remove("hidden");
  }
  function expandInput() {
    el.inputBody.classList.remove("hidden");
    el.inputCollapsed.classList.add("hidden");
  }
  el.btnExpand.addEventListener("click", expandInput);

  function updateThreadEmpty() {
    const has = state.history.length > 0;
    el.threadEmpty.classList.toggle("hidden", has);
  }

  // ---- ターン（1問1答）DOM生成 ----
  function createTurn(userText) {
    const frag = el.tplTurn.content.cloneNode(true);
    const turn = frag.querySelector(".turn");
    const userEl = frag.querySelector('[data-el="user"]');
    userEl.innerHTML = `<span class="tu-label">送信内容</span>${escapeHtml(userText)}`;
    userEl.addEventListener("click", () => userEl.classList.toggle("expanded"));

    el.thread.appendChild(frag);
    updateThreadEmpty();
    turn.scrollIntoView({ behavior: "smooth", block: "start" });
    return turn;
  }

  // 確認コマンドのコピーを委譲でハンドリング（1度だけ登録）
  el.thread.addEventListener("click", (e) => {
    const btn = e.target.closest(".cmd");
    if (!btn) return;
    const cmd = btn.dataset.cmd || btn.textContent;
    navigator.clipboard?.writeText(cmd).then(
      () => {
        btn.classList.add("copied");
        const prev = btn.textContent;
        btn.textContent = "コピーしました";
        setTimeout(() => {
          btn.textContent = prev;
          btn.classList.remove("copied");
        }, 1100);
      },
      () => toast("コピーに失敗しました", "err")
    );
  });

  // ---- 解析実行（共通） ----
  // userText: 今回 user として送るテキスト。turn: 表示先。
  function runAnalysis(body, turn, userText) {
    if (state.streaming) return;
    state.streaming = true;
    el.btnAnalyze.disabled = true;

    const thinkingWrap = turn.querySelector('[data-el="thinking-wrap"]');
    const thinkingEl = turn.querySelector('[data-el="thinking"]');
    const answerEl = turn.querySelector('[data-el="answer"]');
    const statusEl = turn.querySelector('[data-el="status"]');
    const followupWrap = turn.querySelector('[data-el="followup-wrap"]');

    answerEl.classList.add("empty");
    answerEl.textContent = "";
    statusEl.hidden = false;

    let thinkingBuf = "";
    let answerBuf = "";
    let hadError = false;

    // 履歴へ user を積む
    state.history.push({ role: "user", content: userText });

    const rerender = () => {
      answerEl.classList.remove("empty");
      answerEl.innerHTML = MD.render(answerBuf);
    };

    state.activeStream = TriageStream.start(body, {
      onThinking: (t) => {
        thinkingBuf += t;
        if (thinkingWrap.hidden) {
          thinkingWrap.hidden = false;
          thinkingWrap.classList.add("live");
          thinkingWrap.open = true;
        }
        thinkingEl.textContent = thinkingBuf;
        thinkingEl.scrollTop = thinkingEl.scrollHeight;
      },
      onText: (t) => {
        answerBuf += t;
        rerender();
      },
      onError: (msg) => {
        hadError = true;
        toast(msg, "err", 5000);
        answerEl.classList.remove("empty");
        answerEl.innerHTML =
          MD.render(answerBuf) +
          `<p class="err-text">⚠ ${escapeHtml(msg)}</p>`;
      },
      onDone: () => {
        state.streaming = false;
        state.activeStream = null;
        el.btnAnalyze.disabled = false;
        statusEl.hidden = true;
        thinkingWrap.classList.remove("live");
        if (thinkingWrap && !thinkingBuf) thinkingWrap.hidden = true;
        if (thinkingWrap && thinkingBuf) thinkingWrap.open = false;

        if (hadError && !answerBuf) {
          // 完全失敗: user 履歴を巻き戻し、再試行できるようにする
          state.history.pop();
        } else {
          // assistant 応答を履歴へ積む（次回の相棒ループで送る）
          state.history.push({ role: "assistant", content: answerBuf });
          // フォローアップ欄を出す（このターンのみ有効化、旧ターンは隠す）
          activateFollowup(turn, followupWrap);
        }
        updateSaveAvailability();
      },
    });
  }

  // ---- 相棒ループ: フォローアップ欄 ----
  function activateFollowup(turn, followupWrap) {
    // 既存の全フォローアップを隠し、最新ターンのみ表示（会話は末尾で続ける）
    qsa(".followup", el.thread).forEach((f) => f.classList.add("hidden"));
    followupWrap.classList.remove("hidden");
    const ta = followupWrap.querySelector('[data-el="followup"]');
    const btn = followupWrap.querySelector('[data-act="continue"]');

    const submit = () => {
      const text = ta.value.trim();
      if (!text) {
        toast("確認結果を入力してください", "warn");
        return;
      }
      if (state.streaming) return;
      followupWrap.classList.add("hidden");
      // 新 user メッセージは「確認コマンドの結果」見出し付きの1テキスト。
      // API 側は history + この user 本文を組んで送る。フォローアップ本文は
      // 症状欄に載せて「確認結果」であることを明示する。
      const userText = `# 確認コマンドの結果\n${text}`;
      const newTurn = createTurn(userText);
      const body = {
        symptoms: `確認コマンドの結果:\n${text}`,
        evidence: "",
        context: "",
        history: state.history.slice(),
      };
      runAnalysis(body, newTurn, userText);
    };

    btn.addEventListener("click", submit);
    ta.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        submit();
      }
    });
  }

  // ---- 「解析」ボタン ----
  function analyze() {
    const symptoms = el.inSymptoms.value.trim();
    const evidence = el.inEvidence.value.trim();
    const context = el.inContext.value.trim();
    if (!symptoms && !evidence) {
      toast("症状か証拠のどちらかは入力してください", "warn");
      return;
    }
    const parts = [];
    if (symptoms) parts.push(`# 症状\n${symptoms}`);
    if (evidence) parts.push(`# 証拠（show出力・ログ・状態）\n${evidence}`);
    if (context) parts.push(`# 補足（機器/ベンダー/変更履歴）\n${context}`);
    const userText = parts.join("\n\n");

    const turn = createTurn(userText);
    collapseInput();

    const body = {
      symptoms,
      evidence,
      context,
      history: state.history.slice(),
    };
    runAnalysis(body, turn, userText);
  }

  el.btnAnalyze.addEventListener("click", analyze);
  // Cmd/Ctrl+Enter で解析
  [el.inSymptoms, el.inEvidence, el.inContext].forEach((node) => {
    node.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        analyze();
      }
    });
  });

  // ---- 新規（入力クリア＋スレッドリセット） ----
  el.btnNew.addEventListener("click", () => {
    if (state.streaming && state.activeStream) state.activeStream.abort();
    state.history = [];
    state.streaming = false;
    state.activeSessionId = null;
    el.thread.innerHTML = "";
    el.inSymptoms.value = "";
    el.inEvidence.value = "";
    el.inContext.value = "";
    expandInput();
    updateThreadEmpty();
    setActiveSessionItem(null);
    updateSaveAvailability();
    el.inSymptoms.focus();
  });

  // ---- 保存ボタン（入力アクション列へ動的挿入） ----
  let btnSave = null;
  function ensureSaveButton() {
    if (btnSave) return;
    btnSave = document.createElement("button");
    btnSave.className = "btn btn-sm btn-ghost";
    btnSave.id = "btn-save";
    btnSave.textContent = "このセッションを保存";
    btnSave.disabled = true;
    btnSave.addEventListener("click", saveCurrent);
    // トップバー右側（spacer の後、モデルバッジの前）へ入れる
    const spacer = qs(".topbar .spacer");
    spacer.after(btnSave);
  }
  function updateSaveAvailability() {
    ensureSaveButton();
    btnSave.disabled = state.history.length === 0 || state.streaming;
  }

  async function saveCurrent() {
    if (state.history.length === 0) return;
    // タイトルは最初の user 本文の先頭行から抽出
    const first = state.history.find((m) => m.role === "user");
    let title = "トリアージ";
    if (first) {
      const line = first.content
        .replace(/^#.*$/gm, "")
        .split("\n")
        .map((s) => s.trim())
        .find((s) => s.length > 0);
      if (line) title = line.slice(0, 60);
    }
    try {
      const res = await api("/api/sessions", {
        method: "POST",
        body: { title, messages: state.history },
      });
      state.activeSessionId = res.id;
      toast("セッションを保存しました", "ok");
      await loadSessions();
      setActiveSessionItem(res.id);
    } catch (_e) {
      /* api ラッパが既にトーストを出す */
    }
  }

  // ---- セッション一覧 ----
  function setActiveSessionItem(id) {
    qsa(".session-item", el.sessionList).forEach((item) => {
      item.classList.toggle("active", item.dataset.id === id);
    });
  }

  async function loadSessions() {
    let list;
    try {
      list = await api("/api/sessions");
    } catch (_e) {
      return;
    }
    el.sessionList.innerHTML = "";
    if (!list.length) {
      el.sessionEmpty.classList.remove("hidden");
      return;
    }
    el.sessionEmpty.classList.add("hidden");
    for (const s of list) {
      const item = document.createElement("div");
      item.className = "session-item";
      item.dataset.id = s.id;
      const when = fmtTime(new Date(s.mtime * 1000));
      item.innerHTML =
        `<div class="si-body">` +
        `<div class="si-title">${escapeHtml(s.title || "（無題）")}</div>` +
        `<div class="si-time mono">${escapeHtml(when)}</div>` +
        `</div>` +
        `<button class="si-del" title="削除" aria-label="削除">✕</button>`;
      item.addEventListener("click", (e) => {
        if (e.target.closest(".si-del")) return;
        openSession(s.id);
      });
      item.querySelector(".si-del").addEventListener("click", async (e) => {
        e.stopPropagation();
        const ok = await confirmDialog("このセッションを削除しますか？", {
          okLabel: "削除",
          danger: true,
          title: "セッション削除",
        });
        if (!ok) return;
        try {
          await api(`/api/sessions/${s.id}`, { method: "DELETE" });
          if (state.activeSessionId === s.id) state.activeSessionId = null;
          toast("削除しました", "ok");
          await loadSessions();
        } catch (_err) {}
      });
      el.sessionList.appendChild(item);
    }
    setActiveSessionItem(state.activeSessionId);
  }

  // 保存済みセッションを読み込み、スレッドを復元する（読み取り専用に表示）
  async function openSession(id) {
    let detail;
    try {
      detail = await api(`/api/sessions/${id}`);
    } catch (_e) {
      return;
    }
    if (state.streaming && state.activeStream) state.activeStream.abort();
    state.history = detail.messages.map((m) => ({ role: m.role, content: m.content }));
    state.streaming = false;
    state.activeSessionId = id;
    el.thread.innerHTML = "";
    collapseInput();

    // user/assistant のペアを順に描画
    let pendingUser = null;
    for (const m of detail.messages) {
      if (m.role === "user") {
        pendingUser = m.content;
      } else if (m.role === "assistant" && pendingUser !== null) {
        const turn = createTurn(pendingUser);
        const answerEl = turn.querySelector('[data-el="answer"]');
        answerEl.classList.remove("empty");
        answerEl.innerHTML = MD.render(m.content);
        pendingUser = null;
      }
    }
    updateThreadEmpty();
    setActiveSessionItem(id);
    updateSaveAvailability();
    toast("セッションを読み込みました", "ok");
  }

  // ---- 初期化 ----
  ensureSaveButton();
  updateThreadEmpty();
  loadMeta();
  loadSessions();
})();
