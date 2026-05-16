---
name: hermes-feishu-streaming-card
description: |
  Patch an existing Hermes Agent installation so its Feishu gateway
  renders LLM responses as CardKit streaming cards (typewriter effect
  + rich-card swap-in on completion). Wraps the feishu-streaming-card
  PyPI package; reversible via the auto-generated backup.

  Trigger phrases: "/hermes-feishu-streaming-card", "add streaming
  cards to my hermes feishu bot", "give hermes typewriter effect on
  feishu", "patch hermes for feishu cardkit".
---

# What this skill does

This skill modifies an existing Hermes Agent installation to use the
[`feishu-streaming-card`](https://pypi.org/project/feishu-streaming-card/)
package for Feishu output. The result: AI responses appear in a Feishu
interactive card that animates character-by-character (CardKit
streaming) and ends as a coloured rich card the user can forward.

It does NOT install Hermes itself, NOT create a Feishu app, NOT grant
Feishu API permissions. The user must have:

  * a working Hermes Agent install with at least one Feishu profile
  * a Feishu app with `cardkit:card:write` scope already enabled

# When to invoke

Run when the user asks for any of:
  * "give my hermes feishu bot a typewriter effect"
  * "patch hermes to use feishu-streaming-card"
  * the literal slash command `/hermes-feishu-streaming-card`
  * "add cardkit streaming to hermes"
  * a generic ask like "improve my hermes feishu output" — confirm
    intent before patching.

DO NOT invoke if the user does not have Hermes installed; instead point
them at the `feishu-streaming-card` PyPI package directly.

# Steps

The skill is interactive. At every decision point, surface the choice
to the user via AskUserQuestion (or accept defaults via "yes/no" if it's
a confirm-style step). Do NOT mutate any file before getting confirmation.

## Step A — Locate the installation

Run `tools/detect.py` (relative to this skill's directory) to discover:

  * `hermes_install`: the directory containing `gateway/platforms/feishu.py`
  * `hermes_home`: where profiles + backups live (default `~/.hermes`)
  * `profiles`: a list of profile names with their `config.yaml` paths
  * `gateway_services`: matching `hermes-gateway-*.service` units

If the host is a remote SSH machine, use the SSH manager MCP to run the
script there. Otherwise run locally with the user's preferred Python.

If `hermes_install_found` is False, STOP and ask the user where the
installation lives — do not guess.

Print a one-screen summary so the user sees the targets:

> Found Hermes at /usr/local/lib/hermes-agent
> Profiles: cs-fundamentals, ai-generalist, …
> Services: hermes-gateway-cs-fundamentals.service (active), …

## Step B — Confirm scope

Use AskUserQuestion to ask:

1. "Which profiles should get streaming cards enabled?" — multi-select
   from the detected profiles list (default: all).
2. "Restart the gateway services after patching?" — yes/no (default yes).
3. "Proceed?" — final confirmation listing the files about to be
   modified.

## Step C — Install the package into Hermes's venv

Use the Python interpreter that runs Hermes (typically
`<install>/../venv/bin/python` or whatever `pip show hermes-agent`
revealed). Run:

    <python> -m pip install feishu-streaming-card

If the install fails because the host has a private mirror, retry with
`--index-url https://pypi.org/simple/`. Validate with:

    <python> -c "import feishu_streaming_card"

Abort with a clear message if both attempts fail.

## Step D — Patch source files

Run `tools/apply.py --install <path> --backup-root <hermes_home>/backups
--python <python>`. The tool:

  * Validates the target files look like Hermes (sanity probe).
  * Creates `<hermes_home>/backups/hermes-feishu-streaming-card-<TS>/`
    with byte-for-byte copies of the originals.
  * Inserts named code blocks at regex-anchored positions, each wrapped
    in `# >>> hermes-feishu-streaming-card: <slot> BEGIN/END <<<` markers.
  * Re-runs idempotently — already-patched slots are skipped.
  * Validates the result via `python -m py_compile`. On any failure the
    files are restored from the backup and the tool exits non-zero.

Print the JSON result to the user. Highlight `backup_dir` so they can
roll back manually if needed.

## Step E — Update profile configs

For each selected profile, run `tools/profile_config.py --config <path>`
which sets:

    streaming:
      enabled: true
      edit_interval: 0.2
      buffer_threshold: 4

The tool preserves the rest of the file verbatim (no YAML reformat).

## Step F — Restart services and verify

If the user opted to restart, run `systemctl restart` on each selected
gateway service, then `systemctl is-active` to confirm. On any service
that fails to come back up, surface the latest journal lines and offer
to restore from the backup.

Then prompt the user to send a test message to one of the patched bots
to confirm the typewriter effect.

# Rollback

There are two paths:

  1) **Byte-faithful**: copy back from
     `<hermes_home>/backups/hermes-feishu-streaming-card-<TS>/` onto
     `gateway/platforms/feishu.py` and `gateway/stream_consumer.py`,
     then restart services.
  2) **Marker-based** (`tools/restore.py`): strips every BEGIN/END
     block we wrote. Useful if the user has made unrelated edits since
     the apply and wants to keep those.

Both paths leave the user's profile `config.yaml` files alone — restore
only touches the source files. To revert config too, the user copies
the per-profile `<profile>.config.yaml` back from the backup directory.

# Idempotency contract

  * `apply.py` is safe to re-run: no slot is ever patched twice.
  * `restore.py` after `apply.py` is also safe to re-run: missing
    markers are simply ignored.
  * `apply ∘ restore`: produces a syntactically valid file with no
    skill markers; whitespace may differ slightly from the original
    (use the backup directory for byte-perfect rollback).

# Refusal cases

Refuse to run on a target that:
  * Does not contain `class FeishuAdapter` in `feishu.py`.
  * Does not contain `class GatewayStreamConsumer` in `stream_consumer.py`.
  * Has been patched by a different version of this skill (different
    marker prefix); ask the user to roll back first.
