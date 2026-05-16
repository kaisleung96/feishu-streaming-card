"""All code blocks injected into hermes-agent's gateway/platforms/feishu.py.

Each block is a snippet WITHOUT leading indentation; the patcher
auto-indents it to match the anchor line's indentation when inserting.

Snippets that go at module level (column 0) are written with no leading
spaces and auto-indent will be a no-op.

Snippets that go inside class/method bodies are written WITHOUT leading
spaces; the patcher adds 4-space (or whatever) indentation based on the
anchor.
"""

# Module-level: streaming-card import + availability flag.
IMPORTS = '''\
try:
    from feishu_streaming_card import (
        StreamingCard,
        StreamingCardConfig,
        StreamingCardError,
    )
    FEISHU_STREAMING_CARD_AVAILABLE = True
except ImportError:
    FEISHU_STREAMING_CARD_AVAILABLE = False
    StreamingCard = None  # type: ignore[assignment]
    StreamingCardConfig = None  # type: ignore[assignment]
    StreamingCardError = Exception  # type: ignore[assignment]
'''


# Module-level: streaming card tunables.
CONSTANTS = '''\
_FEISHU_CARD_STREAM_MIN_INTERVAL_S = 0.12
_FEISHU_CARD_STREAM_ELEMENT_ID = "answer"
_FEISHU_CARD_STREAM_PRINT_FREQUENCY_MS = 50
_FEISHU_CARD_STREAM_PRINT_STEP = 1
_FEISHU_CARD_STREAM_PRINT_STRATEGY = "delay"
_FEISHU_CARD_STREAM_SUMMARY = "[生成中...]"
_FEISHU_CARD_STREAM_FINAL_HEADER_TEMPLATE = "blue"
_FEISHU_CARD_STREAM_FINAL_TITLE = "Hermes"
_FEISHU_CARD_STREAM_FINAL_MAX_BODY = 28_000
'''


# Inserted into the FeishuAdapterSettings dataclass body (4-space indent
# applied by the patcher).
SETTINGS_FIELD = '''\
streaming_card_enabled: bool = True
'''


# Inserted as a kwarg of FeishuAdapterSettings(...) inside _load_settings.
# 12-space indent applied by the patcher (matches the surrounding kwargs).
SETTINGS_LOADER = '''\
streaming_card_enabled=_to_boolean(
    extra.get(
        "streaming_card",
        os.getenv("FEISHU_STREAMING_CARD", "true"),
    )
),
'''


# Inserted as the first body line of _apply_settings.
SETTINGS_APPLY = '''\
self._streaming_card_enabled = settings.streaming_card_enabled
'''


# Inserted at FeishuAdapter class body (just under MAX_MESSAGE_LENGTH).
CLASS_ATTRS = '''\
REQUIRES_EDIT_FINALIZE: bool = True
'''


# Inserted at the end of __init__.
INIT_STATE = '''\
self._streaming_cards: Dict[str, "StreamingCard"] = {}
self._streaming_msg_finalized: "OrderedDict[str, float]" = OrderedDict()
self._streaming_cards_lock = asyncio.Lock()
'''


# Inserted at the very top of `async def send(...)` after the connection
# guard (8-space indent applied by the patcher).
SEND_HOOK = '''\
if (
    getattr(self, "_streaming_card_enabled", False)
    and metadata
    and metadata.get("hermes_streaming")
):
    stream_result = await self._send_streaming_card_first(
        chat_id=chat_id,
        content=content,
        reply_to=reply_to,
        metadata=metadata,
    )
    if stream_result is not None:
        return stream_result
    logger.info(
        "[Feishu] streaming-card first-send unavailable; "
        "falling back to plain message"
    )
'''


# Inserted at the very top of `async def edit_message(...)` after the
# connection guard.
EDIT_HOOK = '''\
async with self._streaming_cards_lock:
    has_streaming_card = message_id in self._streaming_cards
    already_finalized = message_id in self._streaming_msg_finalized
if already_finalized:
    return SendResult(success=True, message_id=message_id, raw_response=None)
if has_streaming_card:
    if finalize:
        ok = await self._stop_streaming_card(
            message_id=message_id,
            final_text=content,
        )
        return SendResult(
            success=ok,
            message_id=message_id if ok else None,
            error=None if ok else "stop_streaming_card failed",
        )
    await self._stream_card_text(
        message_id=message_id,
        text=self.format_message(content),
    )
    return SendResult(
        success=True,
        message_id=message_id,
        raw_response=None,
    )
'''


# Five new methods on FeishuAdapter, inserted before `async def send_exec_approval`.
# 4-space indent applied (class-method level).
METHODS = '''\
def _make_streaming_card_config(self):
    if not FEISHU_STREAMING_CARD_AVAILABLE:
        return None
    return StreamingCardConfig(
        title=_FEISHU_CARD_STREAM_FINAL_TITLE,
        final_header_template=_FEISHU_CARD_STREAM_FINAL_HEADER_TEMPLATE,
        streaming_summary=_FEISHU_CARD_STREAM_SUMMARY,
        element_id=_FEISHU_CARD_STREAM_ELEMENT_ID,
        print_step=_FEISHU_CARD_STREAM_PRINT_STEP,
        print_frequency_ms=_FEISHU_CARD_STREAM_PRINT_FREQUENCY_MS,
        print_strategy=_FEISHU_CARD_STREAM_PRINT_STRATEGY,
        min_push_interval_s=_FEISHU_CARD_STREAM_MIN_INTERVAL_S,
        final_max_body_chars=_FEISHU_CARD_STREAM_FINAL_MAX_BODY,
    )

async def _send_streaming_card_first(
    self,
    *,
    chat_id: str,
    content: str,
    reply_to,
    metadata,
):
    if not FEISHU_STREAMING_CARD_AVAILABLE:
        return None
    cfg = self._make_streaming_card_config()
    if cfg is None:
        return None
    receive_id_type = "open_id" if chat_id.startswith("ou_") else "chat_id"
    try:
        card = await StreamingCard.open(
            client=self._client,
            chat_id=chat_id,
            receive_id_type=receive_id_type,
            config=cfg,
            reply_to_message_id=reply_to,
        )
    except StreamingCardError as exc:
        logger.warning("[Feishu] streaming-card open failed: %s", exc)
        return None
    except Exception as exc:
        logger.warning(
            "[Feishu] streaming-card open raised: %s", exc, exc_info=True,
        )
        return None
    async with self._streaming_cards_lock:
        self._streaming_cards[card.message_id] = card
    if content:
        try:
            await card.push(self.format_message(content), force=True)
        except StreamingCardError:
            pass
    return SendResult(
        success=True,
        message_id=card.message_id,
        raw_response=None,
    )

async def _stream_card_text(self, *, message_id: str, text: str) -> bool:
    async with self._streaming_cards_lock:
        card = self._streaming_cards.get(message_id)
    if card is None or card.closed:
        return False
    try:
        return await card.push(text)
    except StreamingCardError:
        return False
    except Exception as exc:
        logger.debug("[Feishu] stream_card push raised: %s", exc)
        return False

async def _stop_streaming_card(
    self,
    *,
    message_id: str,
    final_text,
) -> bool:
    async with self._streaming_cards_lock:
        card = self._streaming_cards.get(message_id)
    if card is None:
        return False
    if card.closed:
        self._mark_finalized(message_id)
        return True
    text = self.format_message(final_text) if final_text is not None else None
    try:
        ok = await card.close(final_text=text)
    except Exception as exc:
        logger.warning("[Feishu] streaming-card close raised: %s", exc)
        ok = False
    async with self._streaming_cards_lock:
        self._streaming_cards.pop(message_id, None)
    self._mark_finalized(message_id)
    return ok

def _mark_finalized(self, message_id: str) -> None:
    self._streaming_msg_finalized[message_id] = time.monotonic()
    while len(self._streaming_msg_finalized) > 128:
        self._streaming_msg_finalized.popitem(last=False)
'''


# Inserted into stream_consumer.py _send_new_chunk(): right after
# `meta = dict(self.metadata) if self.metadata else {}`.
STREAM_NEW_CHUNK = '''\
meta["hermes_streaming"] = True
'''


# Replace the `metadata=self.metadata,` kwarg in the first-send branch
# with a 4-line dict that adds the streaming marker. The before-string
# matches indentation as it actually appears in stream_consumer.py.
STREAM_FIRST_SEND_BEFORE = "                    metadata=self.metadata,\n                )"
STREAM_FIRST_SEND_AFTER = '''                    metadata={
                        **(dict(self.metadata) if self.metadata else {}),
                        "hermes_streaming": True,
                    },
                )'''
