/* ============================================================
   stream.js — /api/triage/stream への POST + 手動SSEパース。
   EventSource は GET 専用なので使えない。fetch(POST) のレスポンス body を
   getReader() で読み、"data: {json}" 行を JSON.parse してコールバックへ渡す。
   コールバック: onThinking(text) / onText(text) / onError(msg) / onDone()
   戻り値: abort() を持つハンドル。
   ============================================================ */
"use strict";

const TriageStream = (() => {
  /**
   * @param {object} body  {symptoms, evidence, context, history}
   * @param {object} cb    {onThinking, onText, onError, onDone}
   * @returns {{abort: () => void}}
   */
  function start(body, cb) {
    const controller = new AbortController();
    const onThinking = cb.onThinking || (() => {});
    const onText = cb.onText || (() => {});
    const onError = cb.onError || (() => {});
    const onDone = cb.onDone || (() => {});
    let done = false;

    const finish = () => {
      if (done) return;
      done = true;
      onDone();
    };

    const handleEvent = (dataStr) => {
      // keepalive コメント行や空行はここには来ない（呼び出し側で除外）
      let obj;
      try {
        obj = JSON.parse(dataStr);
      } catch (_e) {
        return; // 壊れた行は黙って捨てる
      }
      switch (obj.type) {
        case "thinking":
          onThinking(obj.text || "");
          break;
        case "text":
          onText(obj.text || "");
          break;
        case "error":
          onError(obj.msg || obj.text || "エラーが発生しました");
          break;
        case "done":
          finish();
          break;
        default:
          break;
      }
    };

    (async () => {
      let res;
      try {
        res = await fetch("/api/triage/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal: controller.signal,
        });
      } catch (e) {
        if (controller.signal.aborted) return;
        onError("サーバに接続できません");
        finish();
        return;
      }

      if (!res.ok || !res.body) {
        onError(`サーバエラー（${res.status}）`);
        finish();
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      try {
        while (true) {
          const { value, done: readerDone } = await reader.read();
          if (readerDone) break;
          buffer += decoder.decode(value, { stream: true });

          // SSE はイベント間を空行（\n\n）で区切る。
          let sep;
          while ((sep = buffer.indexOf("\n\n")) !== -1) {
            const chunk = buffer.slice(0, sep);
            buffer = buffer.slice(sep + 2);
            // chunk 内の各行を走査し、"data:" 行だけ取り出す
            for (const line of chunk.split("\n")) {
              const trimmed = line.replace(/\r$/, "");
              if (trimmed.startsWith(":")) continue; // keepalive コメント
              if (trimmed.startsWith("data:")) {
                const dataStr = trimmed.slice(5).replace(/^\s/, "");
                handleEvent(dataStr);
              }
            }
          }
        }
      } catch (e) {
        if (!controller.signal.aborted) {
          onError("ストリームが中断されました");
        }
      } finally {
        finish();
      }
    })();

    return { abort: () => controller.abort() };
  }

  return { start };
})();
