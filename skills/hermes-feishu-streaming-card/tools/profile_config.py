"""Toggle ``streaming.enabled`` + tunables in a Hermes profile config.yaml.

We deliberately avoid `pyyaml` (which strips comments and reorders keys).
Hermes config files are hand-edited by users; preserving structure matters.
The config files we've seen all have a top-level ``streaming:`` block of
the form:

    streaming:
      enabled: false

This tool rewrites it (or appends one if absent) using minimal sed-like
edits so unrelated content is preserved verbatim.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List


_STREAMING_BLOCK = re.compile(
    r"(?ms)^streaming:\s*\n((?:[ \t]+[^\n]*\n)*)"
)


_DEFAULT_VALUES = {
    "edit_interval": 0.2,
    "buffer_threshold": 4,
    "enabled": True,
}


def _format_block(values: Dict[str, object]) -> str:
    out = ["streaming:"]
    for k, v in values.items():
        if isinstance(v, bool):
            out.append(f"  {k}: {'true' if v else 'false'}")
        elif isinstance(v, float):
            out.append(f"  {k}: {v}")
        else:
            out.append(f"  {k}: {v}")
    return "\n".join(out) + "\n"


def update(path: Path, values: Dict[str, object] | None = None) -> bool:
    """Set the streaming block to ``values``. Returns True if file changed."""
    text = path.read_text(encoding="utf-8")
    merged = dict(_DEFAULT_VALUES)
    if values:
        merged.update(values)
    new_block = _format_block(merged)

    m = _STREAMING_BLOCK.search(text)
    if m:
        new_text = text[: m.start()] + new_block + text[m.end():]
    else:
        # Append at end of file.
        if not text.endswith("\n"):
            text += "\n"
        new_text = text + new_block

    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Enable streaming.* in a Hermes profile config.",
    )
    ap.add_argument("--config", action="append", required=True,
                    help="Path to a profile config.yaml; pass multiple times.")
    ap.add_argument("--enabled", default="true", choices=("true", "false"))
    ap.add_argument("--edit-interval", type=float, default=0.2)
    ap.add_argument("--buffer-threshold", type=int, default=4)
    args = ap.parse_args()

    values = {
        "edit_interval": args.edit_interval,
        "buffer_threshold": args.buffer_threshold,
        "enabled": args.enabled == "true",
    }
    results: List[Dict[str, object]] = []
    for c in args.config:
        p = Path(c).expanduser()
        if not p.exists():
            results.append({"config": str(p), "ok": False, "error": "missing"})
            continue
        changed = update(p, values)
        results.append({"config": str(p), "ok": True, "changed": changed})

    print(json.dumps({"results": results}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
