"""Stream a real OpenAI response into a Feishu card.

Requires:
    pip install feishu-streaming-card openai
    export OPENAI_API_KEY=...
    export FEISHU_APP_ID=... FEISHU_APP_SECRET=... FEISHU_RECEIVE_ID=...
"""

from __future__ import annotations

import asyncio
import os

import lark_oapi as lark
from openai import AsyncOpenAI

from feishu_streaming_card import StreamingCard, stream_into_card


async def openai_deltas(prompt: str):
    client = AsyncOpenAI()  # picks up OPENAI_API_KEY from env
    stream = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        stream=True,
    )
    async for chunk in stream:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta


async def main():
    feishu = (
        lark.Client.builder()
        .app_id(os.environ["FEISHU_APP_ID"])
        .app_secret(os.environ["FEISHU_APP_SECRET"])
        .build()
    )
    card = await stream_into_card(
        client=feishu,
        chat_id=os.environ["FEISHU_RECEIVE_ID"],
        receive_id_type=os.environ.get("FEISHU_RECEIVE_ID_TYPE", "open_id"),
        deltas=openai_deltas("用 200 字介绍 TCP 三次握手"),
    )
    print(f"final card_id={card.card_id} message_id={card.message_id}")


if __name__ == "__main__":
    asyncio.run(main())
