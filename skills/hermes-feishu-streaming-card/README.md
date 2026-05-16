# hermes-feishu-streaming-card (Claude Code skill)

> 中文版：[README.zh-CN.md](./README.zh-CN.md)

A Claude Code skill that patches a Hermes Agent installation so its
Feishu gateway uses [`feishu-streaming-card`](https://pypi.org/project/feishu-streaming-card/)
for streaming output.

The skill replaces the legacy "edit-the-message-each-tick" flicker with
CardKit's native typewriter effect, then swaps the streaming card for
a coloured rich card on completion.

## Install

Clone the parent repo and symlink the skill into Claude Code's skills
directory:

```bash
git clone https://github.com/kaisleung96/feishu-streaming-card.git
ln -s "$PWD/feishu-streaming-card/skills/hermes-feishu-streaming-card" ~/.claude/skills/
```

Restart Claude Code so it picks up the new skill.

## Use

Inside Claude Code, type:

```
/hermes-feishu-streaming-card
```

Or describe what you want — e.g. *"add typewriter effect to my hermes
feishu bot"* — and Claude will pick this skill up automatically.

The skill will:

1. **Detect** your Hermes install (local or via SSH host) and list
   profiles + gateway services.
2. **Ask** which profiles to enable streaming on (default: all) and
   whether to restart services.
3. **Backup** every file it's about to touch into
   `<hermes_home>/backups/hermes-feishu-streaming-card-<timestamp>/`.
4. **Install** `feishu-streaming-card` into the Hermes venv.
5. **Patch** `gateway/platforms/feishu.py` and `gateway/stream_consumer.py`
   by inserting clearly-marked code blocks at named anchor points. The
   patcher refuses to mutate anything that doesn't look like a Hermes
   file, validates the result via `py_compile`, and auto-rolls-back
   the file on any compile failure.
6. **Update** each selected profile's `config.yaml` to enable streaming
   with sensible defaults (`edit_interval: 0.2`, `buffer_threshold: 4`).
7. **Restart** the gateway services and walk you through a manual
   verification ("send a long question to your bot, watch for the
   typewriter").

## Out of scope

- The skill does **not** create a Feishu app, grant API permissions,
  or configure a profile from scratch. You need an existing working
  Hermes install with a Feishu profile that already authenticates.
- The skill does **not** install Hermes Agent.
- The skill does **not** write the package itself; it just consumes
  the published PyPI version. To customise behaviour, fork
  `feishu-streaming-card` and `pip install` your fork instead.

## Idempotency

`apply.py` is safe to re-run any number of times. Each patch slot has
a unique BEGIN/END marker; if the marker is already present the slot
is left alone. So re-running the skill (or the underlying tools) does
not double-patch.

## Rollback

Two paths, both reversible:

```bash
# Byte-faithful (recommended) — copy from the auto-backup dir:
BACKUP=<hermes_home>/backups/hermes-feishu-streaming-card-YYYYMMDD_HHMMSS
cp $BACKUP/feishu.py          <install>/gateway/platforms/feishu.py
cp $BACKUP/stream_consumer.py <install>/gateway/stream_consumer.py

# Or strip markers in place (preserves any unrelated edits):
python tools/restore.py --install <install>
```

Profile YAML changes are NOT undone by either path; the auto-backup
directory contains a `*.config.yaml` per profile so you can copy them
back manually.

## Layout

```
hermes-feishu-streaming-card/
├── SKILL.md                          # frontmatter + flow Claude follows
├── README.md                         # this file
├── snippets/
│   ├── markers.py                    # BEGIN/END marker scheme
│   └── feishu_blocks.py              # the code we inject
├── tools/
│   ├── detect.py                     # find Hermes install + profiles
│   ├── apply.py                      # idempotent anchor-based patcher
│   ├── restore.py                    # marker-based unpatcher
│   └── profile_config.py             # ruamel-free config.yaml editor
└── tests/
    ├── test_patcher.py               # apply / restore / idempotency
    └── fixtures/                     # stripped-down feishu.py + stream_consumer.py
```

## Manual use (without Claude Code)

The tools are self-contained CLIs:

```bash
python tools/detect.py
python tools/apply.py --install /usr/local/lib/hermes-agent \
                     --backup-root ~/.hermes/backups \
                     --python /usr/local/lib/hermes-agent/venv/bin/python
python tools/profile_config.py --config ~/.hermes/profiles/cs-fundamentals/config.yaml
python tools/restore.py --install /usr/local/lib/hermes-agent
```

## License

MIT — see the parent repo's LICENSE.
