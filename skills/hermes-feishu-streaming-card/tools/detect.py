"""Locate a Hermes Agent installation and its profiles.

Used by the SKILL.md flow before any patch is applied. Pure read-only;
returns a JSON-printable dict.

Strategy:
  1) Try `pip show hermes-agent` to get the install location.
  2) Fall back to common paths (/usr/local/lib/hermes-agent,
     ~/.local/lib/python*/site-packages/hermes-agent, ~/hermes-agent).
  3) Validate by checking for gateway/platforms/feishu.py.
  4) Locate hermes home (~/.hermes by default, override with HERMES_HOME).
  5) List profiles + gateway services.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


def _pip_location(python: str) -> Optional[Path]:
    try:
        out = subprocess.run(
            [python, "-m", "pip", "show", "hermes-agent"],
            capture_output=True, text=True, timeout=15,
        )
    except Exception:
        return None
    if out.returncode != 0:
        return None
    for line in out.stdout.splitlines():
        if line.lower().startswith("location:"):
            loc = Path(line.split(":", 1)[1].strip())
            if (loc / "hermes-agent").exists():
                return loc / "hermes-agent"
            # editable installs: location IS the source root
            if (loc / "gateway" / "platforms" / "feishu.py").exists():
                return loc
    return None


def _common_paths() -> List[Path]:
    home = Path.home()
    candidates = [
        Path("/usr/local/lib/hermes-agent"),
        Path("/opt/hermes-agent"),
        home / "hermes-agent",
        home / "EnginProjects" / "hermes-agent",
    ]
    # Try every Python's site-packages
    candidates += list(home.glob(".local/lib/python*/site-packages/hermes-agent"))
    candidates += list(Path("/usr/lib").glob("python*/site-packages/hermes-agent"))
    return candidates


def find_install(python: str = "python3") -> Optional[Path]:
    found = _pip_location(python)
    if found and (found / "gateway" / "platforms" / "feishu.py").exists():
        return found
    for p in _common_paths():
        if (p / "gateway" / "platforms" / "feishu.py").exists():
            return p
    return None


def find_hermes_home() -> Path:
    env = os.environ.get("HERMES_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".hermes"


def list_profiles(hermes_home: Path) -> List[Dict[str, Any]]:
    profiles_dir = hermes_home / "profiles"
    if not profiles_dir.exists():
        return []
    out: List[Dict[str, Any]] = []
    for p in sorted(profiles_dir.iterdir()):
        if not p.is_dir():
            continue
        cfg = p / "config.yaml"
        out.append({
            "name": p.name,
            "config_yaml": str(cfg) if cfg.exists() else None,
        })
    return out


def list_gateway_services() -> List[Dict[str, Any]]:
    if not shutil.which("systemctl"):
        return []
    try:
        out = subprocess.run(
            ["systemctl", "list-units", "--type=service",
             "--all", "--no-legend", "--no-pager",
             "hermes-gateway-*.service"],
            capture_output=True, text=True, timeout=15,
        )
    except Exception:
        return []
    services: List[Dict[str, Any]] = []
    for line in out.stdout.splitlines():
        parts = line.split()
        if not parts:
            continue
        name = parts[0]
        if not name.startswith("hermes-gateway-") or not name.endswith(".service"):
            continue
        # systemctl decorates the unit column with a leading bullet on some distros;
        # strip non-name fragments.
        name = name.lstrip("●*").strip()
        active = ""
        for col in parts:
            if col in ("active", "inactive", "failed", "activating", "deactivating"):
                active = col
                break
        services.append({
            "name": name,
            "profile": name[len("hermes-gateway-"):-len(".service")],
            "active": active,
        })
    return services


def detect(python: str = "python3") -> Dict[str, Any]:
    install = find_install(python)
    home = find_hermes_home()
    return {
        "hermes_install": str(install) if install else None,
        "hermes_install_found": install is not None,
        "feishu_py": str(install / "gateway" / "platforms" / "feishu.py") if install else None,
        "stream_consumer_py": str(install / "gateway" / "stream_consumer.py") if install else None,
        "hermes_home": str(home),
        "profiles": list_profiles(home) if home.exists() else [],
        "gateway_services": list_gateway_services(),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Detect Hermes Agent layout.")
    ap.add_argument("--python", default="python3",
                    help="Python interpreter to query for hermes-agent (default: python3)")
    args = ap.parse_args()
    print(json.dumps(detect(args.python), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
