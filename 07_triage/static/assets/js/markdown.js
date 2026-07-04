/* ============================================================
   markdown.js — 障害トリアージ回答用の軽量Markdown整形。
   外部ライブラリ不使用。対応: ## / ### 見出し, **強調**, `インラインコード`,
   - 箇条書き, 段落。さらにこのアプリ固有の整形として:
     ・確認コマンド行（- **確認コマンド**: `...`）はコマンド部を .cmd＋コピー化
     ・確信度（**確信度**: 高/中/低）を色付きバッジ化
   全出力は NT.escapeHtml を通してから限定的にHTMLへ組み立てる（XSS防止）。
   ============================================================ */
"use strict";

const MD = (() => {
  const esc = NT.escapeHtml;

  // インライン整形: **強調** と `code`。入力は既にエスケープ済み文字列を想定。
  function inline(escaped) {
    // `code`
    let s = escaped.replace(/`([^`]+)`/g, (_m, c) => `<code class="inline">${c}</code>`);
    // **strong**
    s = s.replace(/\*\*([^*]+)\*\*/g, (_m, c) => `<strong>${c}</strong>`);
    return s;
  }

  // 確信度ラベルをバッジ化した箇条書き行を返す（該当しなければ null）。
  function renderConfidence(rawLine) {
    const m = rawLine.match(/^\s*-\s*\*\*確信度\*\*\s*[:：]\s*(.+)$/);
    if (!m) return null;
    const val = m[1].trim();
    let cls = "low";
    if (/高/.test(val)) cls = "high";
    else if (/中/.test(val)) cls = "mid";
    return `<li><strong>確信度</strong>: <span class="conf ${cls}">${esc(val)}</span></li>`;
  }

  // 確認コマンド行をコマンドコピー付きに整形する（該当しなければ null）。
  // 例: - **確認コマンド**: `show interface` — CRC増加なら物理層を疑う
  function renderCommand(rawLine) {
    const m = rawLine.match(/^\s*-\s*\*\*確認コマンド\*\*\s*[:：]\s*`([^`]+)`\s*(.*)$/);
    if (!m) return null;
    const cmd = m[1].trim();
    let note = m[2].trim();
    // 先頭の区切り（— や -）を除去して注記のみ残す
    note = note.replace(/^[—\-–]\s*/, "");
    const noteHtml = note ? ` <span class="cmd-note">${inline(esc(note))}</span>` : "";
    return (
      `<div class="cmd-line"><span class="cmd-label">確認コマンド</span>` +
      `<button type="button" class="cmd mono" data-cmd="${esc(cmd)}" title="クリックでコピー">${esc(cmd)}</button>` +
      `${noteHtml}</div>`
    );
  }

  // Markdown 文字列を安全なHTMLへ整形する。
  function render(md) {
    const lines = String(md).split("\n");
    const out = [];
    let inList = false;

    const closeList = () => {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
    };

    for (const rawLine of lines) {
      const line = rawLine.replace(/\s+$/, "");

      if (line.trim() === "") {
        closeList();
        continue;
      }

      // 見出し ###
      let m = line.match(/^###\s+(.*)$/);
      if (m) {
        closeList();
        const text = m[1];
        const isHyp = /^仮説/.test(text.replace(/\*\*/g, "").trim());
        out.push(`<div class="md-h3${isHyp ? " hypothesis" : ""}">${inline(esc(text))}</div>`);
        continue;
      }
      // 見出し ##
      m = line.match(/^##\s+(.*)$/);
      if (m) {
        closeList();
        out.push(`<div class="md-h2">${inline(esc(m[1]))}</div>`);
        continue;
      }
      // 見出し # は ## と同格に落とす（1画面H1は topbar のみ）
      m = line.match(/^#\s+(.*)$/);
      if (m) {
        closeList();
        out.push(`<div class="md-h2">${inline(esc(m[1]))}</div>`);
        continue;
      }

      // 箇条書き
      if (/^\s*[-*]\s+/.test(line)) {
        // 確認コマンド行を優先整形
        const cmd = renderCommand(line);
        if (cmd) {
          closeList();
          out.push(cmd);
          continue;
        }
        const conf = renderConfidence(line);
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        if (conf) {
          out.push(conf);
        } else {
          const item = line.replace(/^\s*[-*]\s+/, "");
          out.push(`<li>${inline(esc(item))}</li>`);
        }
        continue;
      }

      // 通常段落
      closeList();
      out.push(`<p>${inline(esc(line))}</p>`);
    }

    closeList();
    return out.join("");
  }

  return { render };
})();
