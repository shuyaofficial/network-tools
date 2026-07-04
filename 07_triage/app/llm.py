"""Anthropic Claude 連携 — 障害トリアージのストリーミング生成。

セキュリティ上の要点:
- APIキーはコードに書かない。AsyncAnthropic() が環境変数 ANTHROPIC_API_KEY を
  自動解決する。キー値をレスポンス・ログ・例外文字列に一切出さない。
- 例外は握って人間可読メッセージに変換して yield する（キー値を含めない）。
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import AsyncIterator

import anthropic
from anthropic import AsyncAnthropic

from app.prompts import SYSTEM_PROMPT

# 既定モデル。環境変数で上書き可能（"claude-sonnet-5" / "claude-opus-4-8" 等）。
MODEL = os.environ.get("NT_TRIAGE_MODEL", "claude-sonnet-5")

MAX_TOKENS = 8_000


def has_credentials() -> bool:
    """API 認証が利用可能かを判定する。キー値そのものは決して返さない。

    - 環境変数 ANTHROPIC_API_KEY が非空なら True。
    - なければ `ant auth status` の returncode==0 で判定する。
    - いずれも失敗すれば False。
    """
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:  # 非空文字列
        return True
    try:
        result = subprocess.run(
            ["ant", "auth", "status"],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


async def stream_triage(
    messages: list[dict],
) -> AsyncIterator[tuple[str, str]]:
    """トリアージ応答をストリーミングし、(種別, テキスト) を yield する。

    種別: "thinking" | "text" | "error" | "done"
    - content_block_delta の thinking_delta → ("thinking", text)
    - content_block_delta の text_delta     → ("text", text)
    - 例外は握って ("error", 人間可読メッセージ) を1回 yield（キー値は含めない）。
    - 正常完了・エラー完了いずれの後も最後に ("done", "") を1回 yield する。

    messages は [{"role": "user"|"assistant", "content": str}, ...]。
    """
    client = AsyncAnthropic()  # 引数なし = 環境変数から認証情報を自動解決
    errored = False
    try:
        async with client.messages.stream(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": "medium"},
            system=SYSTEM_PROMPT,
            messages=messages,
        ) as stream:
            async for event in stream:
                if event.type == "content_block_delta":
                    delta = event.delta
                    if delta.type == "thinking_delta":
                        yield ("thinking", delta.thinking)
                    elif delta.type == "text_delta":
                        yield ("text", delta.text)

            # stop_reason を確認し、拒否なら安全上の理由として通知する。
            final = await stream.get_final_message()
            if final.stop_reason == "refusal":
                errored = True
                yield ("error", "安全上の理由で応答できませんでした")
    except anthropic.AuthenticationError:
        errored = True
        yield (
            "error",
            "APIキーが未設定/無効です。ANTHROPIC_API_KEY を設定してください",
        )
    except anthropic.APIConnectionError:
        errored = True
        yield ("error", "Anthropic API に接続できませんでした。ネットワークを確認してください")
    except anthropic.APIStatusError as e:
        errored = True
        # ステータスコードのみを露出。キー値やヘッダは含めない。
        yield ("error", f"APIエラーが発生しました（HTTP {e.status_code}）")
    except Exception:  # noqa: BLE001 — 想定外の失敗もアプリを落とさず握る
        errored = True
        yield ("error", "解析中に予期しないエラーが発生しました")
    finally:
        # errored に関わらず必ず完了イベントを送る。
        yield ("done", "")
