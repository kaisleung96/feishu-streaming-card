"""StreamingCard — the public class.

Lifecycle:

    async with StreamingCard.open(client, chat_id, ...) as card:
        async for delta in llm_stream:
            buffer += delta
            await card.push(buffer)
        # `close` runs implicitly on context-manager exit; pass
        # final_card=... here if you want to swap in a richer card.

The class wraps a `lark_oapi.Client` (sync API) and runs every CardKit
call on a worker thread via ``asyncio.to_thread`` so it composes cleanly
with async producers (LLM SDKs, websocket loops).

Threading & ordering guarantees:
    * Every push acquires an internal asyncio.Lock so the cardkit
      `sequence` counter is monotonic even under concurrent producers.
    * Pushes are throttled per ``min_push_interval_s``; intermediate
      duplicates within the throttle window are dropped silently.
    * `close()` always force-flushes the latest text once before swapping
      in the final card, so no characters are lost on early termination.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Optional

from .cards import build_final_rich_card, build_streaming_card_json
from .config import StreamingCardConfig
from .errors import StreamingCardError

logger = logging.getLogger("feishu_streaming_card")


class StreamingCard:
    """Single streaming-card session.

    Construct via the async classmethod ``StreamingCard.open(...)`` —
    the constructor itself is internal because the SDK calls that
    create the card and deliver the message must succeed before a
    usable instance exists.
    """

    def __init__(
        self,
        *,
        client: Any,
        config: StreamingCardConfig,
        card_id: str,
        message_id: str,
        chat_id: str,
    ) -> None:
        self._client = client
        self._config = config
        self._card_id = card_id
        self._message_id = message_id
        self._chat_id = chat_id

        # CardKit's `sequence` is strictly monotonic; the implicit
        # create reserves 1, so updates start at 2.
        self._seq = 1
        self._buffer = ""
        self._last_push_ts = 0.0
        self._lock = asyncio.Lock()
        self._closed = False

    # ------------------------------------------------------------------ properties

    @property
    def card_id(self) -> str:
        """The CardKit card_id created for this session."""
        return self._card_id

    @property
    def message_id(self) -> str:
        """The IM message_id of the delivered card (use it to thread replies)."""
        return self._message_id

    @property
    def chat_id(self) -> str:
        return self._chat_id

    @property
    def closed(self) -> bool:
        return self._closed

    # ------------------------------------------------------------------ classmethod open

    @classmethod
    async def open(
        cls,
        *,
        client: Any,
        chat_id: str,
        receive_id_type: str = "open_id",
        config: Optional[StreamingCardConfig] = None,
        initial_card: Optional[Dict[str, Any]] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> "StreamingCard":
        """Create a CardKit card entity and deliver it to ``chat_id``.

        Args:
            client:                 a built ``lark_oapi.Client``.
            chat_id:                ``open_id`` (DM) or ``chat_id`` (group);
                                    pick the matching ``receive_id_type``.
            receive_id_type:        "open_id" / "chat_id" / "user_id" /
                                    "union_id" / "email".
            config:                 tuning knobs; defaults to ``StreamingCardConfig()``.
            initial_card:           full v2 card JSON dict; defaults to a
                                    minimal markdown-only streaming card.
                                    Must contain a markdown element with
                                    config.element_id.
            reply_to_message_id:    if set, send the card as a reply.

        Raises:
            StreamingCardError: when card creation or message send fails.
        """
        cfg = config or StreamingCardConfig()
        card_json = initial_card or build_streaming_card_json(
            title=cfg.title,
            element_id=cfg.element_id,
            streaming_summary=cfg.streaming_summary,
            print_step=cfg.print_step,
            print_frequency_ms=cfg.print_frequency_ms,
            print_strategy=cfg.print_strategy,
        )

        card_id = await _create_card(client, card_json)
        message_id = await _send_card_message(
            client,
            chat_id=chat_id,
            receive_id_type=receive_id_type,
            card_id=card_id,
            reply_to_message_id=reply_to_message_id,
        )
        return cls(
            client=client,
            config=cfg,
            card_id=card_id,
            message_id=message_id,
            chat_id=chat_id,
        )

    # ------------------------------------------------------------------ push

    async def push(self, text: str, *, force: bool = False) -> bool:
        """Push the **cumulative** answer text into the streaming card.

        Pass full accumulated text, NOT a delta — when the new text shares
        a prefix with the previous content the client renders a typewriter
        effect; otherwise the markdown element re-renders wholesale.

        Returns:
            True if a CardKit call landed; False if the push was throttled,
            duplicate, or rejected (transient — caller can keep streaming).
        """
        if self._closed:
            raise StreamingCardError("push() on a closed StreamingCard")

        async with self._lock:
            now = time.monotonic()
            if not force:
                if text == self._buffer:
                    return False
                if now - self._last_push_ts < self._config.min_push_interval_s:
                    return False

            self._seq += 1
            seq = self._seq
            ok = await _push_content(
                self._client,
                card_id=self._card_id,
                element_id=self._config.element_id,
                content=text,
                seq=seq,
            )
            if not ok:
                # Roll the sequence back so a retry with the same uuid
                # is accepted as idempotent by CardKit.
                self._seq -= 1
                return False

            self._buffer = text
            self._last_push_ts = now
            return True

    # ------------------------------------------------------------------ close

    async def close(
        self,
        *,
        final_text: Optional[str] = None,
        final_card: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Flush the final text, swap in the rich card, and disable streaming.

        Args:
            final_text:  if provided, the cumulative text used both for the
                         very last typewriter frame and for the rich card's
                         markdown body. Defaults to the last buffer pushed.
            final_card:  full v2 card JSON dict to swap in. Defaults to a
                         non-streaming card with a coloured header and the
                         final text rendered as a single markdown element.

        Returns:
            True if the rich card swap succeeded; False if only the
            streaming-mode disable fallback ran (the card is still usable
            but stays minimal).
        """
        if self._closed:
            return True

        body_text = final_text if final_text is not None else self._buffer
        if body_text:
            await self.push(body_text, force=True)

        async with self._lock:
            self._seq += 1
            seq = self._seq
            card_json = final_card or build_final_rich_card(
                title=self._config.title,
                body_markdown=body_text or "",
                header_template=self._config.final_header_template,
                max_body_chars=self._config.final_max_body_chars,
            )
            update_ok = await _update_card(
                self._client,
                card_id=self._card_id,
                seq=seq,
                card_json=card_json,
            )
            if not update_ok:
                # Best-effort: at minimum drop streaming_mode so the chat
                # preview unsticks and the user can forward the card.
                self._seq += 1
                await _disable_streaming(
                    self._client, card_id=self._card_id, seq=self._seq,
                )
            self._closed = True
            return update_ok

    # ------------------------------------------------------------------ async context manager

    async def __aenter__(self) -> "StreamingCard":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        # Always close — even on exception we want streaming_mode off so
        # the card doesn't stay stuck at "[生成中...]".
        try:
            await self.close()
        except Exception:
            logger.exception("StreamingCard.close raised during __aexit__")


# ---------------------------------------------------------------------- driver helpers

async def stream_into_card(
    *,
    client: Any,
    chat_id: str,
    deltas: AsyncIterator[str],
    config: Optional[StreamingCardConfig] = None,
    receive_id_type: str = "open_id",
    reply_to_message_id: Optional[str] = None,
) -> StreamingCard:
    """One-shot helper: open a card, drive it from an async delta stream, close.

    Returns the closed StreamingCard so callers can read .message_id /
    .card_id (e.g. to thread follow-ups).
    """
    card = await StreamingCard.open(
        client=client,
        chat_id=chat_id,
        receive_id_type=receive_id_type,
        config=config,
        reply_to_message_id=reply_to_message_id,
    )
    try:
        buffer = ""
        async for delta in deltas:
            if not delta:
                continue
            buffer += delta
            await card.push(buffer)
    finally:
        await card.close(final_text=buffer if buffer else None)
    return card


# ---------------------------------------------------------------------- internal: lark_oapi calls

# These small wrappers exist for two reasons:
#   1) they keep the public class focused on lifecycle/state, not SDK plumbing
#   2) tests mock these names directly without monkey-patching lark_oapi


async def _create_card(client: Any, card_json: Dict[str, Any]) -> str:
    from lark_oapi.api.cardkit.v1 import (
        CreateCardRequest,
        CreateCardRequestBody,
    )

    body = (
        CreateCardRequestBody.builder()
        .type("card_json")
        .data(json.dumps(card_json, ensure_ascii=False))
        .build()
    )
    request = CreateCardRequest.builder().request_body(body).build()

    response = await asyncio.to_thread(client.cardkit.v1.card.create, request)
    if not _ok(response):
        raise StreamingCardError(
            f"cardkit.card.create failed: code={getattr(response, 'code', None)} "
            f"msg={getattr(response, 'msg', None)}"
        )
    card_id = getattr(getattr(response, "data", None), "card_id", None)
    if not card_id:
        raise StreamingCardError("cardkit.card.create returned no card_id")
    return card_id


async def _send_card_message(
    client: Any,
    *,
    chat_id: str,
    receive_id_type: str,
    card_id: str,
    reply_to_message_id: Optional[str],
) -> str:
    import uuid

    from lark_oapi.api.im.v1 import (
        CreateMessageRequest,
        CreateMessageRequestBody,
        ReplyMessageRequest,
        ReplyMessageRequestBody,
    )

    content = json.dumps(
        {"type": "card", "data": {"card_id": card_id}},
        ensure_ascii=False,
    )

    if reply_to_message_id:
        body = (
            ReplyMessageRequestBody.builder()
            .content(content)
            .msg_type("interactive")
            .uuid(str(uuid.uuid4()))
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(reply_to_message_id)
            .request_body(body)
            .build()
        )
        response = await asyncio.to_thread(client.im.v1.message.reply, request)
    else:
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(chat_id)
            .msg_type("interactive")
            .content(content)
            .uuid(str(uuid.uuid4()))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = await asyncio.to_thread(client.im.v1.message.create, request)

    if not _ok(response):
        raise StreamingCardError(
            f"im.message.create failed: code={getattr(response, 'code', None)} "
            f"msg={getattr(response, 'msg', None)}"
        )
    message_id = getattr(getattr(response, "data", None), "message_id", None)
    if not message_id:
        raise StreamingCardError("im.message.create returned no message_id")
    return message_id


async def _push_content(
    client: Any,
    *,
    card_id: str,
    element_id: str,
    content: str,
    seq: int,
) -> bool:
    from lark_oapi.api.cardkit.v1 import (
        ContentCardElementRequest,
        ContentCardElementRequestBody,
    )

    body = (
        ContentCardElementRequestBody.builder()
        .uuid(f"{card_id}-{seq}")
        .content(content)
        .sequence(seq)
        .build()
    )
    request = (
        ContentCardElementRequest.builder()
        .card_id(card_id)
        .element_id(element_id)
        .request_body(body)
        .build()
    )
    try:
        response = await asyncio.to_thread(
            client.cardkit.v1.card_element.content, request
        )
    except Exception as exc:
        logger.debug("cardkit.card_element.content raised: %s", exc)
        return False
    if not _ok(response):
        logger.debug(
            "cardkit.card_element.content rejected: code=%s msg=%s",
            getattr(response, "code", None),
            getattr(response, "msg", None),
        )
        return False
    return True


async def _update_card(
    client: Any,
    *,
    card_id: str,
    seq: int,
    card_json: Dict[str, Any],
) -> bool:
    from lark_oapi.api.cardkit.v1 import (
        Card,
        UpdateCardRequest,
        UpdateCardRequestBody,
    )

    body = (
        UpdateCardRequestBody.builder()
        .card(
            Card.builder()
            .type("card_json")
            .data(json.dumps(card_json, ensure_ascii=False))
            .build()
        )
        .uuid(f"{card_id}-final-{seq}")
        .sequence(seq)
        .build()
    )
    request = (
        UpdateCardRequest.builder()
        .card_id(card_id)
        .request_body(body)
        .build()
    )
    try:
        response = await asyncio.to_thread(client.cardkit.v1.card.update, request)
    except Exception as exc:
        logger.warning("cardkit.card.update raised: %s", exc)
        return False
    if not _ok(response):
        logger.warning(
            "cardkit.card.update rejected: code=%s msg=%s",
            getattr(response, "code", None),
            getattr(response, "msg", None),
        )
        return False
    return True


async def _disable_streaming(client: Any, *, card_id: str, seq: int) -> bool:
    from lark_oapi.api.cardkit.v1 import (
        SettingsCardRequest,
        SettingsCardRequestBody,
    )

    body = (
        SettingsCardRequestBody.builder()
        .settings(json.dumps(
            {"config": {"streaming_mode": False}},
            ensure_ascii=False,
        ))
        .uuid(f"{card_id}-close-{seq}")
        .sequence(seq)
        .build()
    )
    request = (
        SettingsCardRequest.builder()
        .card_id(card_id)
        .request_body(body)
        .build()
    )
    try:
        response = await asyncio.to_thread(client.cardkit.v1.card.settings, request)
    except Exception:
        return False
    return _ok(response)


def _ok(response: Any) -> bool:
    """lark_oapi responses expose .success() — fall back to .code == 0."""
    success_attr = getattr(response, "success", None)
    if callable(success_attr):
        try:
            return bool(success_attr())
        except Exception:
            return False
    return getattr(response, "code", None) == 0
