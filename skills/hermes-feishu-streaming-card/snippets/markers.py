"""Single source of truth for the BEGIN/END comment markers.

Every patch block is wrapped by:
    # >>> hermes-feishu-streaming-card: <slot> BEGIN <<<
    ...
    # >>> hermes-feishu-streaming-card: <slot> END <<<

The patcher uses these markers to:
  * detect that a slot is already patched (idempotency)
  * locate the block precisely on rollback
"""

PATCH_TAG = "hermes-feishu-streaming-card"

# Each slot has a unique name; the patcher injects exactly one block per slot.
SLOTS = {
    "feishu_imports",
    "feishu_constants",
    "feishu_settings_field",
    "feishu_settings_loader",
    "feishu_settings_apply",
    "feishu_class_attrs",
    "feishu_init_state",
    "feishu_send_hook",
    "feishu_edit_hook",
    "feishu_methods",
    "stream_consumer_send_new_chunk",
    "stream_consumer_first_send",
}


def begin(slot: str) -> str:
    return f"# >>> {PATCH_TAG}: {slot} BEGIN <<<"


def end(slot: str) -> str:
    return f"# >>> {PATCH_TAG}: {slot} END <<<"


def wrap(slot: str, body: str) -> str:
    """Wrap a code body in the BEGIN/END marker pair (with trailing newlines)."""
    return f"{begin(slot)}\n{body.rstrip()}\n{end(slot)}\n"
