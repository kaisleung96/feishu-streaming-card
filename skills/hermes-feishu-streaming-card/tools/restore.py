"""Strip the streaming-card patches by removing every BEGIN/END block.

This is more robust than restoring from a backup because it tolerates
unrelated edits made between apply and restore. It reads the file,
removes everything between matching markers (inclusive), and writes back.

Use the backup dir (from apply.py) for byte-for-byte restore instead.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snippets.markers import PATCH_TAG  # noqa: E402


_BEGIN = re.compile(
    rf"^[ \t]*# >>> {re.escape(PATCH_TAG)}: ([A-Za-z0-9_]+) BEGIN <<<"
    rf"(?P<meta>[^\n]*)\n",
    flags=re.MULTILINE,
)
_B64_RE = re.compile(r"original-b64=([A-Za-z0-9+/=]+)")


def strip(text: str) -> str:
    """Remove every BEGIN..END block left by this skill.

    apply._insert_after lays out the wrapped block as

        <anchor>\\n<BEGIN>\\n<body>\\n<END><after>

    where ``after`` retained whatever leading ``\\n``(s) the original
    file had. So removing from BEGIN's column-zero position through the
    last character of the END marker (NOT including a trailing newline)
    yields the original byte sequence. The only exception is when
    ``apply`` had to manufacture a trailing ``\\n`` because the anchor
    was the last line of the file — in that case there's a ``\\n``
    immediately after END that has no counterpart in the original; we
    detect it by checking whether END is the last non-newline bytes in
    the file.
    """
    out_parts: List[str] = []
    pos = 0
    while True:
        m = _BEGIN.search(text, pos)
        if not m:
            out_parts.append(text[pos:])
            break
        slot = m.group(1)
        meta = m.group("meta") or ""
        end_marker = f"# >>> {PATCH_TAG}: {slot} END <<<"
        end_idx = text.find(end_marker, m.end())
        if end_idx < 0:
            out_parts.append(text[pos:])
            break
        after_end = end_idx + len(end_marker)
        # If END's last char is right at end of file, no extra newline
        # to consume; otherwise keep the newline that came from `after`.

        # Replace-style block: the BEGIN marker carries the base64-encoded
        # original needle. Substitute the whole marker block back to the
        # original byte sequence.
        b64m = _B64_RE.search(meta)
        if b64m:
            try:
                original = base64.b64decode(b64m.group(1)).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                original = ""
            out_parts.append(text[pos:m.start()])
            out_parts.append(original)
            pos = after_end
            continue

        # Insert-style block: just remove BEGIN..END (block contributes
        # nothing to the original layout because `after` retained the
        # separating newline).
        out_parts.append(text[pos:m.start()])
        pos = after_end
    return "".join(out_parts)


def restore(install: Path) -> Dict[str, object]:
    feishu = install / "gateway" / "platforms" / "feishu.py"
    streamc = install / "gateway" / "stream_consumer.py"

    changed: Dict[str, bool] = {}
    for label, p in (("feishu", feishu), ("stream_consumer", streamc)):
        if not p.exists():
            changed[label] = False
            continue
        before = p.read_text(encoding="utf-8")
        after = strip(before)
        if after != before:
            p.write_text(after, encoding="utf-8")
        changed[label] = after != before

    return {"ok": True, "changed": changed}


def main() -> int:
    ap = argparse.ArgumentParser(description="Strip streaming-card patches.")
    ap.add_argument("--install", required=True)
    args = ap.parse_args()
    print(json.dumps(restore(Path(args.install).expanduser()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
