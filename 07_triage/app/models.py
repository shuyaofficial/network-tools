"""障害トリアージAI — データモデル定義。"""

from __future__ import annotations

from pydantic import BaseModel, Field

# 入力長の上限。過大な貼り付けでコンテキストを溢れさせないための境界防御。
MAX_SYMPTOMS_LEN = 4_000
MAX_EVIDENCE_LEN = 60_000
MAX_CONTEXT_LEN = 2_000
MAX_HISTORY_MESSAGES = 40
MAX_HISTORY_CONTENT_LEN = 80_000
MAX_TITLE_LEN = 200


class HistoryMessage(BaseModel):
    """会話履歴の1メッセージ。role は user / assistant のみ許可する。"""

    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=MAX_HISTORY_CONTENT_LEN)


class TriageRequest(BaseModel):
    """トリアージ解析のリクエストボディ。"""

    symptoms: str = Field(default="", max_length=MAX_SYMPTOMS_LEN)
    evidence: str = Field(default="", max_length=MAX_EVIDENCE_LEN)
    context: str = Field(default="", max_length=MAX_CONTEXT_LEN)
    history: list[HistoryMessage] = Field(
        default_factory=list, max_length=MAX_HISTORY_MESSAGES
    )


class SessionSaveRequest(BaseModel):
    """セッション保存のリクエストボディ。"""

    title: str = Field(default="", max_length=MAX_TITLE_LEN)
    messages: list[HistoryMessage] = Field(
        default_factory=list, max_length=MAX_HISTORY_MESSAGES
    )


class SessionMeta(BaseModel):
    """セッション一覧に載せるメタ情報（本文は含めない）。"""

    id: str
    title: str
    mtime: float


class SessionDetail(BaseModel):
    """セッション本体（本文込み）。"""

    id: str
    title: str
    mtime: float
    messages: list[HistoryMessage] = Field(default_factory=list)
