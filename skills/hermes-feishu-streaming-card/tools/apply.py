"""Anchor-based idempotent patcher for hermes-agent.

Applies the streaming-card patches to a Hermes installation by injecting
named code blocks at regex-anchored insertion points. Each block is
wrapped with BEGIN/END markers so re-running this tool is a no-op.

Safety:
  * Always writes a timestamped backup to <hermes_home>/backups/<ts>/
    before mutating any file.
  * Runs `python -m py_compile` on the result; on failure, restores the
    original byte-for-byte and exits non-zero.
  * Refuses to run if the target file does not look like a Hermes
    feishu.py / stream_consumer.py (sanity probe via known symbols).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Allow `python -m tools.apply` from the skill directory and direct exec.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snippets import feishu_blocks as B  # noqa: E402
from snippets.markers import PATCH_TAG, begin, end  # noqa: E402


# --------------------------------------------------------------------- helpers


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _write(p: Path, text: str) -> None:
    p.write_text(text, encoding="utf-8")


def _has_marker(text: str, slot: str) -> bool:
    return begin(slot) in text and end(slot) in text


def _line_indent(text: str, end_pos: int) -> str:
    """Return the leading whitespace of the matched line.

    ``end_pos`` is typically the position right after a regex match's last
    character; with multiline ``\\s*$`` patterns it lands on (or just past)
    the trailing ``\\n``. We rewind to the previous newline, then forward
    to the start of the matched-content line, then read its indent.
    """
    # Step back over any trailing whitespace/newlines that were inside
    # the match so we land on the LAST non-whitespace character of the
    # content line.
    i = end_pos
    while i > 0 and text[i - 1] in " \t\n\r":
        i -= 1
    # Find the start of THAT line.
    line_start = text.rfind("\n", 0, i) + 1
    line = text[line_start:i]
    return line[: len(line) - len(line.lstrip())]


def _indent_block(body: str, indent: str) -> str:
    if not indent:
        return body
    out = []
    for line in body.splitlines():
        out.append(indent + line if line.strip() else line)
    return "\n".join(out)


def _wrap_indented(slot: str, payload: str, indent: str) -> str:
    """Build a marker-wrapped block. Each of BEGIN, body, and END occupies
    its own line. NO trailing newline — that newline must come from the
    file's existing ``after`` segment so that ``apply ∘ strip`` round-trips.
    """
    inner = _indent_block(payload, indent).rstrip()
    return f"{indent}{begin(slot)}\n{inner}\n{indent}{end(slot)}"


def _insert_after(text: str, anchor_re: str, payload: str, slot: str,
                  indent: Optional[str] = None) -> str:
    """Insert payload immediately after the anchor regex match.

    Layout invariant — `after` is preserved verbatim. Specifically the
    `\\n` that originally separated the anchor's line from the next line
    of code stays put; we slot the wrapped block between them.

    If after happens to NOT start with ``\\n`` (anchor was the last line
    of the file), we manufacture a trailing ``\\n`` so the END marker
    stays on its own line.
    """
    m = re.search(anchor_re, text, flags=re.MULTILINE)
    if not m:
        raise PatchError(f"anchor not found for slot={slot}: {anchor_re!r}")
    before = text[: m.end()]
    after = text[m.end():]
    if not before.endswith("\n"):
        before += "\n"
    indent = _line_indent(text, m.end()) if indent is None else indent
    block = _wrap_indented(slot, payload, indent)
    if not after.startswith("\n"):
        # Anchor was the last line; give END its own newline.
        block = block + "\n"
    return before + block + after


def _insert_before(text: str, anchor_re: str, payload: str, slot: str,
                   indent: Optional[str] = None) -> str:
    m = re.search(anchor_re, text, flags=re.MULTILINE)
    if not m:
        raise PatchError(f"anchor not found for slot={slot}: {anchor_re!r}")
    before = text[: m.start()]
    after = text[m.start():]
    indent = _line_indent(text, m.start()) if indent is None else indent
    block = _wrap_indented(slot, payload, indent)
    # Anchor we're inserting before begins on its own line, so terminate
    # the END marker so it stays on its own line.
    return before + block + "\n" + after


def _replace(text: str, needle: str, replacement: str, slot: str) -> str:
    """Substitute ``needle`` with ``replacement``, wrapping with markers
    AND embedding the original needle as a comment so restore can put
    it back. The wrapper comments use ``###`` so they don't conflict
    with regular code comments.
    """
    if needle not in text:
        raise PatchError(f"replace target not found for slot={slot}")
    # Encode the needle as a single-line base64 string inside the BEGIN
    # marker. restore.py decodes it back to recover the original.
    import base64
    encoded = base64.b64encode(needle.encode("utf-8")).decode("ascii")
    wrapped = (
        f"{begin(slot)} original-b64={encoded}\n"
        f"{replacement}\n"
        f"{end(slot)}"
    )
    return text.replace(needle, wrapped, 1)


def _validate_target(path: Path, must_contain: List[str]) -> None:
    text = _read(path)
    for needle in must_contain:
        if needle not in text:
            raise PatchError(
                f"target {path} does not look like a Hermes file "
                f"(missing marker: {needle!r}). Refusing to patch."
            )


def _py_compile(path: Path, python: str) -> Tuple[bool, str]:
    out = subprocess.run(
        [python, "-m", "py_compile", str(path)],
        capture_output=True, text=True,
    )
    return out.returncode == 0, out.stderr


# --------------------------------------------------------------------- errors


class PatchError(RuntimeError):
    pass


# --------------------------------------------------------------------- feishu.py patches


def patch_feishu_py(text: str) -> Tuple[str, List[str]]:
    """Apply all feishu.py slots to ``text``. Returns (new_text, slots_applied)."""
    applied: List[str] = []

    # 1) imports — placed right after the FEISHU_WEBHOOK_AVAILABLE module-
    #    level assignment, which sits immediately after the lark_oapi
    #    try/except block in every current Hermes version.
    if not _has_marker(text, "feishu_imports"):
        text = _insert_after(
            text,
            r"^FEISHU_WEBHOOK_AVAILABLE\s*=.*$",
            B.IMPORTS,
            "feishu_imports",
        )
        applied.append("feishu_imports")

    # 2) constants — placed right after _FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS
    if not _has_marker(text, "feishu_constants"):
        text = _insert_after(
            text,
            r"^_FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS\s*=.*$",
            B.CONSTANTS,
            "feishu_constants",
        )
        applied.append("feishu_constants")

    # 3) settings field — append to FeishuAdapterSettings class body just
    #    before the next blank line that ends the dataclass body. We anchor
    #    on `require_mention: bool` which exists in all current versions.
    if not _has_marker(text, "feishu_settings_field"):
        text = _insert_after(
            text,
            r"^    require_mention:\s*bool.*$",
            B.SETTINGS_FIELD,
            "feishu_settings_field",
        )
        applied.append("feishu_settings_field")

    # 4) settings loader — inject a kwarg into the FeishuAdapterSettings(...)
    #    constructor inside _load_settings. The require_mention kwarg is
    #    the last existing kwarg on every Hermes version we've seen and
    #    spans 3 lines:
    #
    #        require_mention=_to_boolean(
    #            extra.get("require_mention", os.getenv(...))
    #        ),
    #
    #    Anchor on its closing `),` line so the new kwarg lands AFTER.
    if not _has_marker(text, "feishu_settings_loader"):
        text = _insert_after(
            text,
            (
                r"^            require_mention=_to_boolean\(\s*\n"
                r"^                extra\.get\(\"require_mention\"[^\n]*\n"
                r"^            \),\s*$"
            ),
            B.SETTINGS_LOADER,
            "feishu_settings_loader",
        )
        applied.append("feishu_settings_loader")

    # 5) settings apply — inject as the first body line of _apply_settings.
    #    The anchor line itself is at 4-space indent (class method); the
    #    body goes at 8-space, so override the auto-indent.
    if not _has_marker(text, "feishu_settings_apply"):
        text = _insert_after(
            text,
            r"^    def _apply_settings\(self, settings: FeishuAdapterSettings\) -> None:\s*$",
            B.SETTINGS_APPLY,
            "feishu_settings_apply",
            indent="        ",
        )
        applied.append("feishu_settings_apply")

    # 6) class attribute — REQUIRES_EDIT_FINALIZE
    if not _has_marker(text, "feishu_class_attrs"):
        text = _insert_after(
            text,
            r"^    _SPLIT_THRESHOLD\s*=\s*\d+\s*$",
            B.CLASS_ATTRS,
            "feishu_class_attrs",
        )
        applied.append("feishu_class_attrs")

    # 7) init state — append at the very end of __init__. Anchor on the
    #    last call most __init__'s end with: self._load_seen_message_ids()
    if not _has_marker(text, "feishu_init_state"):
        text = _insert_after(
            text,
            r"^        self\._load_seen_message_ids\(\)\s*$",
            B.INIT_STATE,
            "feishu_init_state",
        )
        applied.append("feishu_init_state")

    # 8) send hook — inject right after the `if not self._client` guard
    #    in `async def send`.
    if not _has_marker(text, "feishu_send_hook"):
        text = _insert_after(
            text,
            (
                r"^    async def send\([\s\S]*?"
                r"^        if not self\._client:\s*\n"
                r"^            return SendResult\(success=False, error=\"Not connected\"\)\s*$"
            ),
            B.SEND_HOOK,
            "feishu_send_hook",
        )
        applied.append("feishu_send_hook")

    # 9) edit_message hook — same shape as send hook, but for edit_message.
    if not _has_marker(text, "feishu_edit_hook"):
        text = _insert_after(
            text,
            (
                r"^    async def edit_message\([\s\S]*?"
                r"^        if not self\._client:\s*\n"
                r"^            return SendResult\(success=False, error=\"Not connected\"\)\s*$"
            ),
            B.EDIT_HOOK,
            "feishu_edit_hook",
        )
        applied.append("feishu_edit_hook")

    # 10) methods — insert before `async def send_exec_approval`
    if not _has_marker(text, "feishu_methods"):
        text = _insert_before(
            text,
            r"^    async def send_exec_approval\(",
            B.METHODS,
            "feishu_methods",
        )
        applied.append("feishu_methods")

    return text, applied


def patch_stream_consumer_py(text: str) -> Tuple[str, List[str]]:
    applied: List[str] = []

    # _send_new_chunk: add `meta["hermes_streaming"] = True` right after
    # the `meta = dict(self.metadata) if self.metadata else {}` line.
    if not _has_marker(text, "stream_consumer_send_new_chunk"):
        text = _insert_after(
            text,
            r"^            meta = dict\(self\.metadata\) if self\.metadata else \{\}\s*$",
            B.STREAM_NEW_CHUNK,
            "stream_consumer_send_new_chunk",
        )
        applied.append("stream_consumer_send_new_chunk")

    # _send_or_edit first-send branch: replace `metadata=self.metadata,` (the
    # ONE that's followed by the closing paren) with the marker-injecting form.
    # We anchor on the literal block to avoid touching other call sites.
    if not _has_marker(text, "stream_consumer_first_send"):
        text = _replace(
            text,
            B.STREAM_FIRST_SEND_BEFORE,
            B.STREAM_FIRST_SEND_AFTER,
            "stream_consumer_first_send",
        )
        applied.append("stream_consumer_first_send")

    return text, applied


# --------------------------------------------------------------------- top-level


def apply(
    *,
    install: Path,
    backup_root: Path,
    python: str,
    dry_run: bool = False,
) -> Dict[str, object]:
    feishu = install / "gateway" / "platforms" / "feishu.py"
    streamc = install / "gateway" / "stream_consumer.py"

    _validate_target(feishu, ["class FeishuAdapter", "async def edit_message"])
    _validate_target(streamc, ["class GatewayStreamConsumer", "_send_or_edit"])

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = backup_root / f"{PATCH_TAG}-{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(feishu, backup_dir / "feishu.py")
    shutil.copy2(streamc, backup_dir / "stream_consumer.py")

    feishu_old = _read(feishu)
    streamc_old = _read(streamc)
    feishu_new, feishu_slots = patch_feishu_py(feishu_old)
    streamc_new, streamc_slots = patch_stream_consumer_py(streamc_old)

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "backup_dir": str(backup_dir),
            "feishu_changed": feishu_new != feishu_old,
            "feishu_slots": feishu_slots,
            "stream_consumer_changed": streamc_new != streamc_old,
            "stream_consumer_slots": streamc_slots,
        }

    # Atomic-ish write + py_compile validation. On any failure, restore
    # both files from the backup.
    try:
        if feishu_new != feishu_old:
            _write(feishu, feishu_new)
            ok, err = _py_compile(feishu, python)
            if not ok:
                raise PatchError(f"py_compile failed for feishu.py:\n{err}")
        if streamc_new != streamc_old:
            _write(streamc, streamc_new)
            ok, err = _py_compile(streamc, python)
            if not ok:
                raise PatchError(f"py_compile failed for stream_consumer.py:\n{err}")
    except Exception as exc:
        # rollback both files
        shutil.copy2(backup_dir / "feishu.py", feishu)
        shutil.copy2(backup_dir / "stream_consumer.py", streamc)
        return {
            "ok": False,
            "error": str(exc),
            "backup_dir": str(backup_dir),
            "feishu_slots": feishu_slots,
            "stream_consumer_slots": streamc_slots,
            "rolled_back": True,
        }

    return {
        "ok": True,
        "backup_dir": str(backup_dir),
        "feishu_changed": feishu_new != feishu_old,
        "feishu_slots": feishu_slots,
        "stream_consumer_changed": streamc_new != streamc_old,
        "stream_consumer_slots": streamc_slots,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Patch a Hermes installation.")
    ap.add_argument("--install", required=True,
                    help="Path to hermes-agent (the dir containing gateway/).")
    ap.add_argument("--backup-root", required=True,
                    help="Where to put the timestamped backup dir.")
    ap.add_argument("--python", default="python3",
                    help="Python interpreter for py_compile validation.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Compute changes but do not write.")
    args = ap.parse_args()

    result = apply(
        install=Path(args.install).expanduser(),
        backup_root=Path(args.backup_root).expanduser(),
        python=args.python,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
