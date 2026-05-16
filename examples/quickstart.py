"""Minimal quickstart — fake LLM stream into a Feishu card.

Set these env vars before running:
    FEISHU_APP_ID
    FEISHU_APP_SECRET
    FEISHU_RECEIVE_ID         (open_id of a user, or chat_id of a group)
    FEISHU_RECEIVE_ID_TYPE    (default "open_id")

Then:
    pip install feishu-streaming-card
    python examples/quickstart.py
"""

from __future__ import annotations

import asyncio
import os

import lark_oapi as lark

from feishu_streaming_card import StreamingCard, StreamingCardConfig


async def fake_llm_stream():
    text = (
        "你好，我是一个支持飞书 CardKit 流式输出的 demo。\n\n"
        "## 这是 markdown 标题\n\n"
        "- 列表项一\n"
        "- 列表项二\n\n"
        "**结尾再来一段加粗文字**。"
    )
    for ch in text:
        yield ch
        await asyncio.sleep(0.02)  # simulate token arrival


async def main():
    client = (
        lark.Client.builder()
        .app_id(os.environ["FEISHU_APP_ID"])
        .app_secret(os.environ["FEISHU_APP_SECRET"])
        .log_level(lark.LogLevel.INFO)
        .build()
    )

    cfg = StreamingCardConfig(title="Demo Bot", final_header_template="green")

    async with await StreamingCard.open(
        client=client,
        chat_id=os.environ["FEISHU_RECEIVE_ID"],
        receive_id_type=os.environ.get("FEISHU_RECEIVE_ID_TYPE", "open_id"),
        config=cfg,
    ) as card:
        buffer = ""
        async for delta in fake_llm_stream():
            buffer += delta
            await card.push(buffer)


if __name__ == "__main__":
    asyncio.run(main())
