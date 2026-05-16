"""Tests for StreamingCard.

These tests intercept the four internal helpers (_create_card,
_send_card_message, _push_content, _update_card, _disable_streaming)
so we don't need a live Feishu app or a mocked lark_oapi client tree.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from feishu_streaming_card import (
    StreamingCard,
    StreamingCardConfig,
    StreamingCardError,
    build_final_rich_card,
    build_streaming_card_json,
)
from feishu_streaming_card import streaming as streaming_mod


@pytest.fixture
def patched(monkeypatch):
    """Replace SDK calls with AsyncMocks; return the mock bag for assertions."""
    bag = {
        "create": AsyncMock(return_value="card_abc"),
        "send": AsyncMock(return_value="msg_123"),
        "push": AsyncMock(return_value=True),
        "update": AsyncMock(return_value=True),
        "disable": AsyncMock(return_value=True),
    }
    monkeypatch.setattr(streaming_mod, "_create_card", bag["create"])
    monkeypatch.setattr(streaming_mod, "_send_card_message", bag["send"])
    monkeypatch.setattr(streaming_mod, "_push_content", bag["push"])
    monkeypatch.setattr(streaming_mod, "_update_card", bag["update"])
    monkeypatch.setattr(streaming_mod, "_disable_streaming", bag["disable"])
    return bag


async def test_open_creates_and_sends(patched):
    card = await StreamingCard.open(client=object(), chat_id="ou_x")
    assert card.card_id == "card_abc"
    assert card.message_id == "msg_123"
    assert card.chat_id == "ou_x"
    assert not card.closed
    patched["create"].assert_awaited_once()
    patched["send"].assert_awaited_once()


async def test_push_is_monotonic_and_drops_dupes(patched):
    cfg = StreamingCardConfig(min_push_interval_s=0)
    card = await StreamingCard.open(client=object(), chat_id="ou_x", config=cfg)

    assert await card.push("a")
    assert await card.push("ab")
    assert await card.push("abc")
    # duplicate text → skipped
    assert not await card.push("abc")

    seqs = [c.kwargs["seq"] for c in patched["push"].await_args_list]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


async def test_push_throttle_skips_within_interval(patched):
    cfg = StreamingCardConfig(min_push_interval_s=10.0)  # absurdly long
    card = await StreamingCard.open(client=object(), chat_id="ou_x", config=cfg)

    assert await card.push("a")
    # within throttle window → skipped, no SDK call
    assert not await card.push("ab")
    assert patched["push"].await_count == 1

    # force=True bypasses throttle
    assert await card.push("abc", force=True)
    assert patched["push"].await_count == 2


async def test_push_failure_rolls_back_seq(patched):
    cfg = StreamingCardConfig(min_push_interval_s=0)
    patched["push"].return_value = False  # simulate transient failure
    card = await StreamingCard.open(client=object(), chat_id="ou_x", config=cfg)

    assert not await card.push("a")
    # Next attempt should reuse the same seq (rolled back)
    patched["push"].return_value = True
    assert await card.push("ab")
    seqs = [c.kwargs["seq"] for c in patched["push"].await_args_list]
    # The failed call and the recovery call use the same seq value.
    assert seqs[0] == seqs[1]


async def test_close_swaps_in_final_card_and_marks_closed(patched):
    cfg = StreamingCardConfig(min_push_interval_s=0)
    card = await StreamingCard.open(client=object(), chat_id="ou_x", config=cfg)
    await card.push("hello")
    ok = await card.close()
    assert ok
    assert card.closed
    patched["update"].assert_awaited_once()
    patched["disable"].assert_not_awaited()  # rich-update succeeded


async def test_close_falls_back_to_disable_when_update_fails(patched):
    cfg = StreamingCardConfig(min_push_interval_s=0)
    patched["update"].return_value = False
    card = await StreamingCard.open(client=object(), chat_id="ou_x", config=cfg)
    ok = await card.close(final_text="done")
    assert not ok
    assert card.closed
    patched["disable"].assert_awaited_once()


async def test_close_is_idempotent(patched):
    card = await StreamingCard.open(client=object(), chat_id="ou_x")
    await card.close()
    # second close must not crash and must not call update again
    await card.close()
    assert patched["update"].await_count == 1


async def test_push_after_close_raises(patched):
    card = await StreamingCard.open(client=object(), chat_id="ou_x")
    await card.close()
    with pytest.raises(StreamingCardError):
        await card.push("late")


async def test_context_manager_closes_on_exception(patched):
    cfg = StreamingCardConfig(min_push_interval_s=0)
    with pytest.raises(RuntimeError):
        async with await StreamingCard.open(
            client=object(), chat_id="ou_x", config=cfg,
        ) as card:
            await card.push("hi")
            raise RuntimeError("boom")
    assert patched["update"].await_count == 1


def test_build_streaming_card_json_shape():
    j = build_streaming_card_json(title="T", element_id="answer")
    assert j["schema"] == "2.0"
    assert j["config"]["streaming_mode"] is True
    assert j["body"]["elements"][0]["element_id"] == "answer"


def test_build_final_rich_card_truncates():
    big = "x" * 50_000
    j = build_final_rich_card(title="T", body_markdown=big, max_body_chars=100)
    body = j["body"]["elements"][0]["content"]
    assert len(body) <= 100 + len("\n\n…(truncated)")
    assert body.endswith("…(truncated)")


def test_config_validates():
    with pytest.raises(ValueError):
        StreamingCardConfig(print_step=0)
    with pytest.raises(ValueError):
        StreamingCardConfig(print_strategy="random")
    with pytest.raises(ValueError):
        StreamingCardConfig(min_push_interval_s=-1)
