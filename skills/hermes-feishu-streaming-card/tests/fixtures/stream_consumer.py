"""Stripped-down Hermes stream_consumer.py with the two anchor sites."""

from __future__ import annotations


class GatewayStreamConsumer:
    def __init__(self, adapter, chat_id, *, metadata=None, initial_reply_to_id=None):
        self.adapter = adapter
        self.chat_id = chat_id
        self.metadata = metadata
        self._initial_reply_to_id = initial_reply_to_id
        self._message_id = None

    async def _send_new_chunk(self, text, reply_to_id):
        try:
            meta = dict(self.metadata) if self.metadata else {}
            result = await self.adapter.send(
                chat_id=self.chat_id,
                content=text,
                reply_to=reply_to_id,
                metadata=meta,
            )
            return result.message_id
        except Exception:
            return None

    async def _send_or_edit(self, text, *, finalize=False):
        if self._message_id is not None:
            return True
        else:
            result = await self.adapter.send(
                    chat_id=self.chat_id,
                    content=text,
                    reply_to=self._initial_reply_to_id,
                    metadata=self.metadata,
                )
            return result.success
