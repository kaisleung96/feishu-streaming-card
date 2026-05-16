"""Apply / strip / round-trip tests against a synthetic fixture installation.

We can't depend on a real hermes-agent here, so we ship trimmed-down
versions of feishu.py and stream_consumer.py that reproduce every
anchor the patcher matches against.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from snippets.markers import begin, end  # noqa: E402
from tools import apply, restore  # noqa: E402


FIXTURES = ROOT / "tests" / "fixtures"


def _make_install(tmp: Path) -> Path:
    install = tmp / "hermes-agent"
    (install / "gateway" / "platforms").mkdir(parents=True)
    shutil.copy2(FIXTURES / "feishu.py", install / "gateway" / "platforms" / "feishu.py")
    shutil.copy2(FIXTURES / "stream_consumer.py", install / "gateway" / "stream_consumer.py")
    return install


@pytest.fixture
def install(tmp_path):
    return _make_install(tmp_path)


@pytest.fixture
def backup_root(tmp_path):
    return tmp_path / "backups"


def test_dry_run_does_not_write(install, backup_root):
    feishu = install / "gateway" / "platforms" / "feishu.py"
    streamc = install / "gateway" / "stream_consumer.py"
    before_a = feishu.read_text()
    before_b = streamc.read_text()

    result = apply.apply(
        install=install, backup_root=backup_root, python=sys.executable,
        dry_run=True,
    )
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["feishu_changed"] is True
    assert result["stream_consumer_changed"] is True
    assert feishu.read_text() == before_a
    assert streamc.read_text() == before_b


def test_apply_injects_all_slots(install, backup_root):
    result = apply.apply(
        install=install, backup_root=backup_root, python=sys.executable,
    )
    assert result["ok"] is True, result
    feishu_text = (install / "gateway" / "platforms" / "feishu.py").read_text()
    streamc_text = (install / "gateway" / "stream_consumer.py").read_text()
    expected_feishu = {
        "feishu_imports", "feishu_constants", "feishu_settings_field",
        "feishu_settings_loader", "feishu_settings_apply", "feishu_class_attrs",
        "feishu_init_state", "feishu_send_hook", "feishu_edit_hook",
        "feishu_methods",
    }
    for slot in expected_feishu:
        assert begin(slot) in feishu_text, f"missing BEGIN marker for {slot}"
        assert end(slot) in feishu_text, f"missing END marker for {slot}"
    for slot in {"stream_consumer_send_new_chunk", "stream_consumer_first_send"}:
        assert begin(slot) in streamc_text
        assert end(slot) in streamc_text


def test_apply_is_idempotent(install, backup_root):
    apply.apply(install=install, backup_root=backup_root, python=sys.executable)
    after_first = (install / "gateway" / "platforms" / "feishu.py").read_text()

    result2 = apply.apply(install=install, backup_root=backup_root, python=sys.executable)
    assert result2["ok"] is True
    assert result2["feishu_slots"] == []
    assert result2["stream_consumer_slots"] == []

    after_second = (install / "gateway" / "platforms" / "feishu.py").read_text()
    assert after_first == after_second


def test_restore_removes_all_markers_and_leaves_valid_python(
    install, backup_root, tmp_path,
):
    """Round-trip contract: after apply+restore, no skill markers remain
    and both files still py_compile cleanly.

    Byte-for-byte identity is NOT required; users who need a perfect
    rollback should use the backup directory created by apply (the
    canonical recovery path). This test asserts the weaker but still
    actionable property: ``restore`` removes every patch we wrote and
    doesn't leave broken syntax behind.
    """
    feishu = install / "gateway" / "platforms" / "feishu.py"
    streamc = install / "gateway" / "stream_consumer.py"

    apply.apply(install=install, backup_root=backup_root, python=sys.executable)
    restore.restore(install)

    for p in (feishu, streamc):
        text = p.read_text()
        assert "hermes-feishu-streaming-card:" not in text, (
            f"restore left a marker in {p}"
        )
        # py_compile sanity check
        import py_compile
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as exc:
            raise AssertionError(f"restore produced invalid {p}:\n{exc}")


def test_apply_validates_target(install, backup_root):
    # Sabotage the file so the validator rejects it.
    feishu = install / "gateway" / "platforms" / "feishu.py"
    feishu.write_text("# not a hermes file\n")
    with pytest.raises(apply.PatchError):
        apply.apply(
            install=install, backup_root=backup_root, python=sys.executable,
        )


def test_profile_config_update(tmp_path):
    from tools import profile_config

    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "agent:\n  name: cs-fundamentals\n"
        "streaming:\n  enabled: false\n"
        "platform_toolsets:\n  cli:\n  - hermes-cli\n",
        encoding="utf-8",
    )
    changed = profile_config.update(cfg)
    assert changed
    text = cfg.read_text()
    assert "streaming:" in text
    assert "  enabled: true" in text
    assert "  edit_interval: 0.2" in text
    assert "  buffer_threshold: 4" in text
    # Other content preserved
    assert "platform_toolsets:" in text
    assert "agent:" in text


def test_profile_config_appends_when_absent(tmp_path):
    from tools import profile_config

    cfg = tmp_path / "config.yaml"
    cfg.write_text("agent:\n  name: cs-fundamentals\n", encoding="utf-8")
    assert profile_config.update(cfg)
    text = cfg.read_text()
    assert "streaming:" in text
    assert text.endswith("\n")
