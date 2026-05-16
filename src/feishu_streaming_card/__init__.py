"""Feishu/Lark CardKit streaming-card helper.

Public API:
    StreamingCard          — async context manager that creates a card,
                             delivers it to a chat, accepts incremental
                             text pushes, and finalizes by swapping in a
                             rich card on close.
    StreamingCardConfig    — dataclass for tuning (interval, print_step,
                             print_frequency_ms, print_strategy, header
                             template, title, element id).
    build_streaming_card_json
    build_final_rich_card  — JSON-builder helpers, exported so callers
                             can customise the rich-card swap-in.
    StreamingCardError     — base exception for explicit error paths.
"""

from .cards import build_final_rich_card, build_streaming_card_json
from .config import StreamingCardConfig
from .errors import StreamingCardError
from .streaming import StreamingCard

__all__ = [
    "StreamingCard",
    "StreamingCardConfig",
    "StreamingCardError",
    "build_streaming_card_json",
    "build_final_rich_card",
]

__version__ = "0.1.0"
