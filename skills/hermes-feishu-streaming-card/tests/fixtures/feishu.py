"""Stripped-down Hermes feishu.py just rich enough to host every patch slot.

Mirrors the structural anchors the patcher matches against. Keep this in
sync with snippets/feishu_blocks.py if either side changes.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Optional

try:
    import lark_oapi as lark
    FEISHU_AVAILABLE = True
except ImportError:
    FEISHU_AVAILABLE = False
    lark = None  # type: ignore[assignment]

FEISHU_WEBSOCKET_AVAILABLE = False
FEISHU_WEBHOOK_AVAILABLE = False


_FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS = 15 * 60


def _to_boolean(v) -> bool:
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class FeishuAdapterSettings:
    app_id: str = ""
    app_secret: str = ""
    require_mention: bool = True


class SendResult:
    def __init__(self, *, success: bool, message_id: Optional[str] = None,
                 error: Optional[str] = None, raw_response: Any = None):
        self.success = success
        self.message_id = message_id
        self.error = error
        self.raw_response = raw_response


class BasePlatformAdapter:
    pass


class FeishuAdapter(BasePlatformAdapter):
    MAX_MESSAGE_LENGTH = 8000
    _SPLIT_THRESHOLD = 4000

    def __init__(self) -> None:
        self._client = None
        self._streaming_card_enabled = True
        self._chat_locks: Dict[str, asyncio.Lock] = {}
        self._load_seen_message_ids()

    def _load_seen_message_ids(self) -> None:
        return None

    @staticmethod
    def _load_settings(extra: Dict[str, Any]) -> FeishuAdapterSettings:
        return FeishuAdapterSettings(
            app_id=str(extra.get("app_id") or os.getenv("FEISHU_APP_ID", "")),
            app_secret=str(extra.get("app_secret") or os.getenv("FEISHU_APP_SECRET", "")),
            require_mention=_to_boolean(
                extra.get("require_mention", os.getenv("FEISHU_REQUIRE_MENTION", "true"))
            ),
        )

    def _apply_settings(self, settings: FeishuAdapterSettings) -> None:
        self._app_id = settings.app_id

    def format_message(self, content: str) -> str:
        return content

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SendResult:
        if not self._client:
            return SendResult(success=False, error="Not connected")
        return SendResult(success=True, message_id="om_fixture")

    async def edit_message(
        self,
        chat_id: str,
        message_id: str,
        content: str,
        *,
        finalize: bool = False,
    ) -> SendResult:
        if not self._client:
            return SendResult(success=False, error="Not connected")
        return SendResult(success=True, message_id=message_id)

    async def send_exec_approval(self, *args, **kwargs) -> SendResult:
        return SendResult(success=True, message_id="om_fixture_approval")
