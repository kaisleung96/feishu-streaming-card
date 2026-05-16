"""JSON-builder helpers for streaming and final v2 cards.

You can pass your own card_json to ``StreamingCard.open(initial_card=...)``
or ``StreamingCard.close(final_card=...)`` if you need a layout we don't
provide; these helpers are exported because ~95% of callers want the
default shape with just title/colour overrides.
"""

from __future__ import annotations

from typing import Any, Dict


def build_streaming_card_json(
    *,
    title: str,
    element_id: str,
    streaming_summary: str = "[生成中...]",
    print_step: int = 1,
    print_frequency_ms: int = 50,
    print_strategy: str = "delay",
) -> Dict[str, Any]:
    """Build the v2 card JSON for the streaming phase.

    Returns a dict — caller is responsible for ``json.dumps`` when it
    feeds this to lark_oapi's CreateCardRequestBody.data().

    Notes:
        * schema must be "2.0"; CardKit rejects v1 cards.
        * exactly one markdown element with ``element_id`` is allowed
          during streaming. Don't add buttons / panels here — swap to a
          richer card via ``StreamingCard.close(final_card=...)``.
    """
    return {
        "schema": "2.0",
        "header": {
            "title": {"tag": "plain_text", "content": title},
        },
        "config": {
            "streaming_mode": True,
            "summary": {"content": streaming_summary},
            "streaming_config": {
                "print_frequency_ms": {"default": print_frequency_ms},
                "print_step": {"default": print_step},
                "print_strategy": print_strategy,
            },
        },
        "body": {
            "elements": [
                {
                    "tag": "markdown",
                    "element_id": element_id,
                    "content": "",
                }
            ]
        },
    }


def build_final_rich_card(
    *,
    title: str,
    body_markdown: str,
    header_template: str = "blue",
    max_body_chars: int = 28_000,
) -> Dict[str, Any]:
    """Build a v2 card to swap in once streaming completes.

    Unlike the streaming card, this one supports the full v2 surface:
    coloured header, multiple elements, buttons, collapsible panels.
    The default template is intentionally minimal — coloured header +
    a single markdown body — because most callers customise from there.
    """
    capped = body_markdown
    if len(capped) > max_body_chars:
        capped = capped[:max_body_chars] + "\n\n…(truncated)"
    return {
        "schema": "2.0",
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "template": header_template,
        },
        "config": {
            "streaming_mode": False,
            "enable_forward": True,
            "wide_screen_mode": True,
        },
        "body": {
            "elements": [
                {"tag": "markdown", "content": capped},
            ]
        },
    }
