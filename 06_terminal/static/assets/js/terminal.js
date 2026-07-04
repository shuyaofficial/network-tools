/* ============================================================
   terminal.js — 1 セッション分の xterm + WebSocket ラッパ
   グローバル TermSession を公開。sessions.js が生成・管理する。
   ============================================================ */
"use strict";

/* ダーク背景で視認性を確保した ANSI 16 色パレット（DESIGN トークン整合） */
const TERM_THEME = {
  background: "#0B0F1A",
  foreground: "#E5E7EB",
  cursor: "#22D3EE",
  cursorAccent: "#0B0F1A",
  selectionBackground: "rgba(34, 211, 238, 0.35)",
  black: "#1F2937",
  red: "#F87171",
  green: "#34D399",
  yellow: "#FBBF24",
  blue: "#60A5FA",
  magenta: "#C084FC",
  cyan: "#22D3EE",
  white: "#E5E7EB",
  brightBlack: "#4B5563",
  brightRed: "#FCA5A5",
  brightGreen: "#6EE7B7",
  brightYellow: "#FDE68A",
  brightBlue: "#93C5FD",
  brightMagenta: "#D8B4FE",
  brightCyan: "#67E8F9",
  brightWhite: "#F9FAFB",
};

const WS_BASE = `ws://${location.host}/ws/session`;

/**
 * 1 つの端末セッション。DOM 要素 (.term-pane) を保持し、xterm と WS を束ねる。
 * イベントはコールバックで sessions.js に伝える（描画/状態更新はそちら）。
 */
class TermSession {
  /**
   * @param {object} opts
   * @param {string} opts.params  WS クエリ文字列（例 "type=local&log=1"）
   * @param {string} opts.title   タブ表示名（暫定）
   * @param {object} opts.hooks   { onState, onMeta, onMacro }
   */
  constructor({ params, title, hooks }) {
    this.id = `s${Date.now()}${Math.floor(Math.random() * 1000)}`;
    this.params = params;
    this.title = title || "セッション";
    this.hooks = hooks || {};
    this.state = "connecting"; // connecting|open|exited|error
    this.meta = { type: "", host: "", log: null, cols: 0, rows: 0 };
    this.ws = null;
    this._closedByUser = false;

    this.el = document.createElement("div");
    this.el.className = "term-pane hidden";
    this.el.dataset.sid = this.id;

    this.term = new Terminal({
      fontFamily: '"SF Mono", ui-monospace, Menlo, Monaco, "Cascadia Mono", monospace',
      fontSize: 13,
      lineHeight: 1.15,
      cursorBlink: true,
      scrollback: 10000,
      allowProposedApi: true,
      theme: TERM_THEME,
    });
    this.fitAddon = new FitAddon.FitAddon();
    this.searchAddon = new SearchAddon.SearchAddon();
    this.term.loadAddon(this.fitAddon);
    this.term.loadAddon(this.searchAddon);
    this.term.loadAddon(new WebLinksAddon.WebLinksAddon());
    this.term.open(this.el);

    this.term.onData((d) => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send("0" + d);
    });

    this._installPasteGuard();
  }

  /* --- 複数行ペーストの安全確認（TeraTerm の多重貼り付け防止） --- */
  _installPasteGuard() {
    const ta = this.term.textarea;
    if (!ta) return;
    ta.addEventListener(
      "paste",
      (e) => {
        const text = (e.clipboardData || window.clipboardData)?.getData("text") ?? "";
        if (!text) return;
        const lines = text.split(/\r\n|\r|\n/);
        // 末尾の空行は行数カウントから除外
        const meaningful = lines.length > 1 && lines[lines.length - 1] === "" ? lines.length - 1 : lines.length;
        if (meaningful < 2) return; // 1 行はそのまま通す
        e.preventDefault();
        this._confirmPaste(text, meaningful);
      },
      true
    );
  }

  async _confirmPaste(text, lineCount) {
    const lines = text.split(/\r\n|\r|\n/);
    const head = lines.slice(0, 10);
    const rest = lineCount - head.length;
    const preview =
      NT.escapeHtml(head.join("\n")) + (rest > 0 ? `\n<span class="muted">…他 ${rest} 行</span>` : "");
    const box = document.createElement("div");
    box.innerHTML = `
      <div class="modal-title">複数行の貼り付け</div>
      <p class="muted" style="margin-bottom:10px">
        <strong>${lineCount} 行</strong>を端末に送信します。内容を確認してください。
      </p>
      <pre class="code" style="max-height:40vh;overflow:auto">${preview}</pre>
      <div class="modal-actions">
        <button class="btn" data-act="cancel">キャンセル</button>
        <button class="btn btn-primary" data-act="ok">${lineCount} 行を送信</button>
      </div>`;
    const close = NT.modal(box, { label: "複数行の貼り付け確認" });
    box.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (!act) return;
      if (act === "ok" && this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send("0" + text);
      }
      close();
      this.term.focus();
    });
    box.querySelector("[data-act='ok']").focus();
  }

  /* --- 接続 --- */
  connect() {
    this._closedByUser = false;
    this._setState("connecting");
    let ws;
    try {
      ws = new WebSocket(`${WS_BASE}?${this.params}`);
    } catch (e) {
      this._setState("error", "WebSocket を開けませんでした");
      return;
    }
    this.ws = ws;

    ws.onmessage = (ev) => this._onFrame(ev.data);
    ws.onerror = () => {
      /* onclose で最終判定する */
    };
    ws.onclose = () => {
      if (this._closedByUser) return;
      if (this.state === "open") {
        this._setState("exited");
      } else if (this.state === "connecting") {
        this._setState("error", "接続できませんでした");
      }
    };
  }

  _onFrame(raw) {
    if (typeof raw !== "string" || raw.length === 0) return;
    const tag = raw[0];
    const body = raw.slice(1);
    if (tag === "0") {
      this.term.write(body);
      return;
    }
    if (tag !== "1") return;
    let msg;
    try {
      msg = JSON.parse(body);
    } catch (_) {
      return;
    }
    switch (msg.t) {
      case "ready":
        // ハンドシェイク: 即 fit して resize を返す → 以降 spawn される
        this._fitAndResize();
        break;
      case "opened":
        this.title = msg.name || this.title;
        this.meta.type = msg.type || this.meta.type;
        this.meta.log = msg.log ?? null;
        this._setState("open");
        this.term.focus();
        break;
      case "exit":
        this._setState("exited");
        break;
      case "error":
        this._setState("error", msg.msg || "エラーが発生しました");
        break;
      case "macro_progress":
        this.hooks.onMacro?.(this, { kind: "progress", index: msg.index, total: msg.total });
        break;
      case "macro_done":
        this.hooks.onMacro?.(this, { kind: "done", total: msg.total });
        break;
      case "macro_error":
        this.hooks.onMacro?.(this, { kind: "error", msg: msg.msg });
        break;
      default:
        break;
    }
  }

  _setState(state, errMsg) {
    this.state = state;
    this.errMsg = errMsg;
    this.hooks.onState?.(this, state, errMsg);
  }

  /* --- リサイズ: fit してサーバへ cols/rows を通知 --- */
  _fitAndResize() {
    try {
      this.fitAddon.fit();
    } catch (_) {
      return;
    }
    const cols = this.term.cols;
    const rows = this.term.rows;
    this.meta.cols = cols;
    this.meta.rows = rows;
    this.hooks.onMeta?.(this);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send("1" + JSON.stringify({ t: "resize", cols, rows }));
    }
  }

  fit() {
    if (this.state === "connecting" && (!this.ws || this.ws.readyState !== WebSocket.OPEN)) return;
    this._fitAndResize();
  }

  /* --- 表示 / 非表示（DOM は保持したまま切替） --- */
  show() {
    this.el.classList.remove("hidden");
    // 次フレームで fit（display 復帰後のサイズを拾う）
    requestAnimationFrame(() => {
      this.fit();
      this.term.focus();
    });
  }
  hide() {
    this.el.classList.add("hidden");
  }

  /* --- マクロ（スニペット）送信 --- */
  sendMacro(spec) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      NT.toast("接続中のセッションがありません", "warn");
      return false;
    }
    this.ws.send("1" + JSON.stringify({ t: "macro", ...spec }));
    return true;
  }
  cancelMacro() {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send("1" + JSON.stringify({ t: "macro_cancel" }));
    }
  }

  /* --- 検索 --- */
  search(query, opts = {}) {
    if (!query) return true;
    const found = opts.back
      ? this.searchAddon.findPrevious(query, { caseSensitive: false })
      : this.searchAddon.findNext(query, { caseSensitive: false });
    return found;
  }

  /* --- 破棄 --- */
  destroy() {
    this._closedByUser = true;
    try {
      if (this.ws && this.ws.readyState <= WebSocket.OPEN) this.ws.close();
    } catch (_) {}
    try {
      this.term.dispose();
    } catch (_) {}
    this.el.remove();
  }

  isLive() {
    return this.state === "connecting" || this.state === "open";
  }
}
