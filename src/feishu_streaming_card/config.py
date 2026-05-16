"""Tuning knobs for streaming cards.

Defaults are picked to feel like a typewriter for typical LLM throughput
(~80 chars/s) while staying under CardKit's 10 push/s/card QPS ceiling.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StreamingCardConfig:
    # Element id of the markdown block updated mid-stream. CardKit's
    # streaming_mode allows only one markdown element during streaming;
    # this id must exist in the initial card JSON.
    element_id: str = "answer"

    # Header title shown above the streaming markdown. Used by the
    # default initial-card builder.
    title: str = "AI"

    # Header colour template applied to the rich final-card swap-in.
    # See https://open.feishu.cn for valid templates (blue/green/red/...).
    final_header_template: str = "blue"

    # Summary string shown in the chat preview while streaming. Feishu
    # defaults this to "[生成中...]" if you leave it blank.
    streaming_summary: str = "[生成中...]"

    # Client-side typewriter pacing. Smaller print_step / smaller
    # print_frequency_ms = smoother but slower; bigger values feel
    # closer to "show whole sentence at once".
    print_step: int = 1
    print_frequency_ms: int = 50

    # "fast" = newer pushes immediately flush queued characters, then
    #          start animating the new tail.
    # "delay" = each push joins the back of the queue; characters are
    #           never skipped. Recommended for stable typewriter feel.
    print_strategy: str = "delay"

    # Server-side push throttle. CardKit caps a single card at ~10
    # pushes/s; we keep a comfortable margin. The library still honours
    # `force=True` on `push` for the final flush.
    min_push_interval_s: float = 0.12

    # Cap for the markdown body of the final swap-in card to avoid
    # client render slowdowns / API size limits.
    final_max_body_chars: int = 28_000

    def __post_init__(self) -> None:
        if self.print_step < 1:
            raise ValueError("print_step must be >= 1")
        if self.print_frequency_ms < 0:
            raise ValueError("print_frequency_ms must be >= 0")
        if self.print_strategy not in ("fast", "delay"):
            raise ValueError("print_strategy must be 'fast' or 'delay'")
        if self.min_push_interval_s < 0:
            raise ValueError("min_push_interval_s must be >= 0")
