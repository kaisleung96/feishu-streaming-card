# Implementation Spec: Hermes Agent + Feishu CardKit Streaming

> 中文版：[SPEC.zh-CN.md](./SPEC.zh-CN.md)

This document is a self-contained specification you can hand to an AI
coding assistant (Claude Code, Cursor, Copilot Workspace, Devin, …) so
it can reproduce the Hermes Agent ↔ feishu-streaming-card integration
without reading any other file in this repo.

The spec is **prescriptive** — it states exactly which files to modify,
where, and what code to insert. It also defines acceptance tests so the
assistant knows when it's done.

If you'd rather use a turnkey patcher, run the
[hermes-feishu-streaming-card Claude Code skill](./skills/hermes-feishu-streaming-card/)
instead. The skill is what this spec describes, automated.

---

## 1. Goal

Make Hermes Agent's Feishu gateway render LLM responses as a **CardKit
streaming card** — typewriter-animated text during generation,
followed by a **rich (coloured-header) card swap-in** once the LLM
finishes. All other gateway behaviour (DM/group routing, reply
threading, approval cards, etc.) must continue to work unchanged.

## 2. Non-goals

- **Do not** change the Feishu app, its scopes, or its admin-console
  config. The spec assumes the app already has scopes
  `im:message:send_as_bot`, `im:message`, and `cardkit:card:write`.
- **Do not** create or modify Hermes profiles. Profile YAML is touched
  only to flip a single config switch (Section 7).
- **Do not** modify any other platform adapter (Telegram, Slack,
  Discord, etc.).
- **Do not** add new dependencies beyond `feishu-streaming-card>=0.1.0`
  (and its transitive `lark-oapi>=1.4`, which Hermes already has).

## 3. Preconditions the implementer must verify

Before mutating anything, confirm:

- `<install>/gateway/platforms/feishu.py` exists and contains
  `class FeishuAdapter` and `class FeishuAdapterSettings`.
- `<install>/gateway/stream_consumer.py` exists and contains
  `class GatewayStreamConsumer` and `_send_or_edit`.
- `<install>/venv/bin/python -m pip show feishu-streaming-card` either
  succeeds or can be made to succeed by `pip install` (with
  `--index-url https://pypi.org/simple/` if the host has a private
  mirror that hasn't synced yet).
- The Hermes Python interpreter is 3.11+ (matches what Hermes itself
  requires).

If any check fails, abort and report the missing precondition. Do not
proceed.

## 4. Where Hermes is installed (reference layout)

```
<install>/                                 # typically /usr/local/lib/hermes-agent
├── gateway/
│   ├── platforms/
│   │   └── feishu.py                      # main edit target
│   └── stream_consumer.py                 # secondary edit target
└── venv/bin/python                        # Hermes's own interpreter
~/.hermes/profiles/<profile>/config.yaml   # one config to flip per profile
```

`<hermes_home>` defaults to `~/.hermes`; honour `$HERMES_HOME` if set.

## 5. The four behavioural rules the patched code must satisfy

These are the contracts. Internal layout can differ; what matters is:

1. **First-send routing** — When `stream_consumer` calls
   `adapter.send(metadata=meta)` with `meta["hermes_streaming"] is
   True`, the adapter MUST create a `feishu_streaming_card.StreamingCard`
   via `StreamingCard.open(...)`, deliver it as the bot's reply, and
   register the resulting `message_id → StreamingCard` in an
   adapter-local dict so subsequent `edit_message` calls can find it.
2. **Mid-stream edit routing** — When `stream_consumer` calls
   `adapter.edit_message(chat_id, message_id, content, finalize=False)`
   AND `message_id` is registered as a streaming card, the adapter MUST
   call `streaming_card.push(content)` (cumulative text, not delta) and
   return `SendResult(success=True, message_id=message_id)`.
3. **Finalize handling** — When `stream_consumer` calls
   `edit_message(..., finalize=True)`, the adapter MUST call
   `streaming_card.close(final_text=content)`. The first `finalize=True`
   for a given message_id triggers the rich-card swap-in. A SECOND
   `finalize=True` for the same message_id (which `stream_consumer`
   does send when `REQUIRES_EDIT_FINALIZE = True`) MUST be a no-op
   `SendResult(success=True)` — never fall through to
   `im.v1.message.update`, which can't edit interactive messages.
4. **Adapter capability flag** — `FeishuAdapter` MUST set
   `REQUIRES_EDIT_FINALIZE = True` so `stream_consumer` always issues
   the finalize edit, even when the cumulative text hasn't changed.

If the package isn't importable, every streaming code path MUST fall
back gracefully to the legacy edit_message path (current behaviour).
Logged warnings are fine; raised exceptions are not.

## 6. Exact code to introduce in `<install>/gateway/platforms/feishu.py`

The implementer MUST insert each of the following blocks at the
location given. Wrap each block with a unique sentinel comment so a
later pass can detect already-applied patches and skip them; sentinel
form is left to the implementer (the reference skill uses
`# >>> hermes-feishu-streaming-card: <slot> BEGIN/END <<<`).

### 6.1 Module-level: package import (after `FEISHU_WEBHOOK_AVAILABLE = ...`)

```python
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
```

### 6.2 Module-level: tunables (after `_FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS = ...`)

```python
_FEISHU_CARD_STREAM_MIN_INTERVAL_S = 0.12
_FEISHU_CARD_STREAM_ELEMENT_ID = "answer"
_FEISHU_CARD_STREAM_PRINT_FREQUENCY_MS = 50
_FEISHU_CARD_STREAM_PRINT_STEP = 1
_FEISHU_CARD_STREAM_PRINT_STRATEGY = "delay"
_FEISHU_CARD_STREAM_SUMMARY = "[生成中...]"
_FEISHU_CARD_STREAM_FINAL_HEADER_TEMPLATE = "blue"
_FEISHU_CARD_STREAM_FINAL_TITLE = "Hermes"
_FEISHU_CARD_STREAM_FINAL_MAX_BODY = 28_000
```

### 6.3 `FeishuAdapterSettings` field (append to the dataclass)

```python
streaming_card_enabled: bool = True
```

### 6.4 `_load_settings(...)` kwarg (inside the `FeishuAdapterSettings(...)` constructor call, after the existing `require_mention=...` kwarg)

```python
streaming_card_enabled=_to_boolean(
    extra.get(
        "streaming_card",
        os.getenv("FEISHU_STREAMING_CARD", "true"),
    )
),
```

### 6.5 `_apply_settings(...)` first body line

```python
self._streaming_card_enabled = settings.streaming_card_enabled
```

### 6.6 `FeishuAdapter` class attribute (with the other class-level constants)

```python
REQUIRES_EDIT_FINALIZE: bool = True
```

### 6.7 `FeishuAdapter.__init__` — append at end (after `self._load_seen_message_ids()`)

```python
self._streaming_cards: Dict[str, "StreamingCard"] = {}
self._streaming_msg_finalized: "OrderedDict[str, float]" = OrderedDict()
self._streaming_cards_lock = asyncio.Lock()
```

### 6.8 `FeishuAdapter.send(...)` — at the very top of the body (after the connection guard)

```python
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
```

### 6.9 `FeishuAdapter.edit_message(...)` — at the very top of the body (after the connection guard)

```python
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
```

### 6.10 New methods on `FeishuAdapter` (insert before `async def send_exec_approval`)

```python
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
```

## 7. Exact code to introduce in `<install>/gateway/stream_consumer.py`

### 7.1 `_send_new_chunk(...)` — set the streaming flag in `meta`

After the existing line that initialises `meta`:
```python
meta = dict(self.metadata) if self.metadata else {}
```
insert:
```python
meta["hermes_streaming"] = True
```

### 7.2 `_send_or_edit(...)` first-send branch — replace the `metadata=` kwarg

Inside `async def _send_or_edit`'s `else` branch (the path that creates
the very first message via `self.adapter.send`), change the existing
`metadata=self.metadata,` kwarg to:

```python
metadata={
    **(dict(self.metadata) if self.metadata else {}),
    "hermes_streaming": True,
},
```

This is the only change to `stream_consumer.py`. Do NOT modify any
other call site that passes `metadata=self.metadata` (commentary
sends, fallback-final sends, etc.); those are correct as-is.

## 8. Profile YAML changes (per profile, only if user opts in)

Inside each profile's `~/.hermes/profiles/<name>/config.yaml`, the
top-level `streaming:` block must have:

```yaml
streaming:
  enabled: true
  edit_interval: 0.2
  buffer_threshold: 4
```

If the block doesn't exist, append it. If it exists with a different
shape (e.g. just `enabled: false`), replace the whole block. Preserve
all other content in the file verbatim — do not reformat YAML, do not
strip comments. (A line-based string-replace is sufficient; do not
parse and re-emit through pyyaml/ruamel unless you can guarantee
round-trip fidelity.)

## 9. Mandatory safety procedure

The implementer MUST follow this sequence for every patch session:

1. **Backup** every file about to be modified into
   `<hermes_home>/backups/<descriptive-tag>-<timestamp>/` BEFORE any
   write.
2. **Validate the target file** before mutating: refuse to proceed if
   the file does not contain expected structural markers
   (`class FeishuAdapter`, `class GatewayStreamConsumer`, etc.).
3. **Run `python -m py_compile`** on every modified Python file. On any
   compile error, restore from the backup and abort the whole session.
4. **Idempotency**: if the patch sentinels are already present in a
   file, skip that block. The whole spec must be safe to re-apply.
5. **Restart** affected gateway services (`systemctl restart
   hermes-gateway-<profile>.service`) only after the implementer has
   confirmed `is-active` would still be feasible (no `py_compile`
   failures, package importable).

## 10. Acceptance tests

The implementation passes if and only if all of the following hold,
on the user's actual machine, without further fixes:

### 10.1 Static checks
- `python -c "import feishu_streaming_card"` succeeds inside the
  Hermes venv.
- `python -m py_compile <install>/gateway/platforms/feishu.py` exits 0.
- `python -m py_compile <install>/gateway/stream_consumer.py` exits 0.
- `python -c "from gateway.platforms.feishu import FeishuAdapter; \
  assert FeishuAdapter.REQUIRES_EDIT_FINALIZE is True"` exits 0.

### 10.2 Live verification
After restarting `hermes-gateway-<profile>.service` and sending a
prompt that produces ≥ 200 characters of model output to the bot:

- The user sees **exactly one** message in the chat — a Feishu
  interactive card. There must be NO additional plain-text or post-
  type message duplicating the same response.
- Mid-stream: the card's body markdown text animates character-by-
  character (typewriter effect).
- After streaming completes: the card has a coloured header
  (template = `blue` by default), the chat-preview summary is no
  longer `[生成中...]`, and the card is forwardable.

### 10.3 Idempotency
Running the entire patch process a second time, against the now-patched
files, MUST be a no-op (zero new edits) and MUST still pass 10.1.

### 10.4 Negative: no side effects on other adapters
- All other `gateway/platforms/*.py` files are unchanged.
- For platforms other than Feishu, `_send_or_edit` first-send still
  picks up `metadata={..., "hermes_streaming": True}`, but their
  adapters ignore it (no behavioural change). Verified by reading
  the Telegram or Slack adapter and confirming neither inspects
  `metadata.get("hermes_streaming")`.

### 10.5 Rollback
- The auto-backup directory contains an exact byte-for-byte copy of
  every modified file from before the patch.
- Copying those backups back over the modified files and restarting
  the services restores the legacy behaviour fully (verified by
  observing the chat reverts to the flicker-update path on the next
  prompt).

## 11. Common pitfalls (must be handled, not discovered)

- **Double finalize** — `stream_consumer` issues two `finalize=True`
  edits in a row when `REQUIRES_EDIT_FINALIZE = True`. The second one
  arrives after the streaming card has already been closed and its
  `message_id` removed from `_streaming_cards`. If `edit_message`
  fall-throughs to the legacy `im.v1.message.update` path on this
  second edit, the user gets a duplicate plain-text message. Section
  6.9 (`already_finalized` short-circuit) handles this; do not omit
  it.
- **CardKit single-element constraint** — While `streaming_mode = true`,
  the card may contain only ONE markdown element. Buttons, panels,
  multiple sections must wait for the post-stream rich-card swap.
  This is enforced by the library; do not work around it.
- **Per-card QPS cap** — CardKit caps a single card at 10 pushes/s.
  The library throttles via `min_push_interval_s` (0.12s default);
  do not lower this below ~0.1s.
- **Markdown vs cumulative push semantics** — `card.push(text)` takes
  CUMULATIVE text. If you accidentally pass deltas, every push will
  re-render the whole element instead of animating, defeating the
  typewriter effect.
- **Unicode in bot summary** — the "[生成中...]" summary contains CJK
  characters; ensure your file is UTF-8 and your editor doesn't
  normalise the brackets.
- **Internal pip mirrors** — many cloud VMs proxy pip through an
  internal mirror that may not have `feishu-streaming-card` indexed
  for hours after a release. Always retry with
  `--index-url https://pypi.org/simple/` if the default install
  fails.

## 12. Out-of-scope hardening (nice-to-haves, NOT required to pass)

- Per-message metrics (push count, time-to-first-frame).
- Configurable `print_step` / `print_frequency_ms` per profile.
- Multilingual summary strings.
- A `feishu.streaming_card.enabled: false` config knob to disable per
  profile (the dataclass field is already there; wiring the kill
  switch end-to-end is left to the implementer).
- Replacing the rich-card final swap-in with a custom JSON layout
  (the library accepts `final_card=...` but the spec does not require
  exposing this).

## 13. Versioning of this spec

This is **Spec v1** for `feishu-streaming-card 0.1.x` against any
Hermes Agent that has the structural elements listed in Section 3.
Future spec versions will increment when:

- The library publishes a breaking 0.2.0+ API change.
- Hermes Agent restructures `gateway/platforms/feishu.py` such that
  the anchor lines in Section 6 no longer exist.
- A new behavioural rule is needed (e.g. multi-element streaming once
  CardKit lifts that restriction).

## 14. Glossary

- **CardKit**: Feishu Open Platform's interactive-card subsystem
  exposed under `lark_oapi.api.cardkit.v1`.
- **streaming_mode**: a v2 card config flag that enables typewriter
  updates of one markdown element per card.
- **sequence**: a strictly-monotonic integer required on every CardKit
  patch call; the library manages it internally.
- **rich-card swap-in**: the post-streaming `cardkit.v1.card.update`
  call that replaces the streaming markdown-only card with a card
  that may contain coloured header, multiple elements, action buttons,
  etc.
- **REQUIRES_EDIT_FINALIZE**: an attribute the stream_consumer reads
  on the adapter to know whether it must always send a final
  `finalize=True` edit (even when text is unchanged).
