"""Exceptions raised by feishu-streaming-card."""

from __future__ import annotations


class StreamingCardError(Exception):
    """Base exception for unrecoverable CardKit failures.

    Recoverable / throttled outcomes (e.g. a duplicate push, a transient
    network failure on a single frame) are reported via boolean returns
    on ``StreamingCard.push`` instead of raising — losing one frame is
    fine because the next push carries the cumulative text.

    This exception is reserved for hard failures the caller MUST handle:
      * card creation rejected by the Feishu OpenAPI (e.g. permissions)
      * the underlying lark_oapi client is misconfigured / unauthenticated
      * the streaming card has already been closed when ``push`` is called
    """
