# hermes-feishu-streaming-card（Claude Code Skill）

一个 Claude Code 技能，自动给已安装的 **Hermes Agent** 的飞书 Gateway 接入
[`feishu-streaming-card`](https://pypi.org/project/feishu-streaming-card/) 包：把
原来"每次更新整段消息"的闪烁刷新效果替换成飞书 CardKit 原生的**逐字打字机**，并在
回答结束后把卡片**替换为带彩色 header 的富文本卡片**。

> 英文版：[README.md](./README.md)

## 安装

把仓库 clone 下来，把 skill 目录软链到 Claude Code 的 skills 目录：

```bash
git clone https://github.com/kaisleung96/feishu-streaming-card.git
ln -s "$PWD/feishu-streaming-card/skills/hermes-feishu-streaming-card" ~/.claude/skills/
```

重启 Claude Code 让它扫描到这个新 skill。

## 使用

在 Claude Code 里输入：

```
/hermes-feishu-streaming-card
```

或者直接用自然语言描述需求，例如**"给我的 Hermes 飞书机器人加打字机效果"**，
Claude 会自动选这个 skill。

技能会按以下步骤交互式执行：

| 步骤 | 做什么 |
|---|---|
| **1. 探测** | 找到 Hermes 安装位置（本地或 SSH 远端）、列出所有 profile 与 gateway service |
| **2. 询问** | 多选要启用流式的 profile（默认全选）+ 是否重启服务 |
| **3. 备份** | 把所有要改的文件按时间戳备份到 `<hermes_home>/backups/hermes-feishu-streaming-card-<时间>/` |
| **4. 装包** | 在 Hermes 自己的 venv 里 `pip install feishu-streaming-card` |
| **5. 打补丁** | 在 `gateway/platforms/feishu.py` 和 `gateway/stream_consumer.py` 的固定锚点插入带 BEGIN/END 标记的代码块；patch 后跑 `py_compile`，编译失败就自动回滚 |
| **6. 配置** | 给每个被选 profile 的 `config.yaml` 写 `streaming.enabled: true` + 节流参数 |
| **7. 重启 + 验证** | 重启选中的 gateway service，引导你去飞书机器人发一句话验证 |

## 不在范围内

- **不**帮你创建飞书 app
- **不**帮你开通飞书 API 权限（你必须先在飞书开放平台后台手动开 `cardkit:card:write` + `im:message:send_as_bot`）
- **不**帮你装 Hermes Agent
- **不**包含包代码本身（直接装 PyPI 上发布的版本；要改行为请 fork
  `feishu-streaming-card` 然后 `pip install` 你的 fork）

## 幂等性

`apply.py` 任意次重跑都安全。每个补丁块都用唯一的 BEGIN/END 标记包住，已经存在
就跳过，不会重复注入。

## 回滚

两条路径都可逆：

```bash
# 字节级精确回滚（推荐）—— 从自动备份恢复：
BACKUP=<hermes_home>/backups/hermes-feishu-streaming-card-YYYYMMDD_HHMMSS
cp $BACKUP/feishu.py          <install>/gateway/platforms/feishu.py
cp $BACKUP/stream_consumer.py <install>/gateway/stream_consumer.py

# 或者就地剥离标记（保留你之后的其它修改）：
python tools/restore.py --install <install>
```

profile 的 `config.yaml` 改动两条路径都不会动；备份目录里有每个 profile 的
`*.config.yaml`，需要的话手动 cp 回去即可。

## 目录结构

```
hermes-feishu-streaming-card/
├── SKILL.md                          # Claude 看的指令文件（含 frontmatter）
├── README.md                         # 英文说明
├── README.zh-CN.md                   # 本文件
├── snippets/
│   ├── markers.py                    # BEGIN/END 标记常量
│   └── feishu_blocks.py              # 实际注入的代码块
├── tools/
│   ├── detect.py                     # 探测 Hermes 安装与 profile
│   ├── apply.py                      # 锚点式幂等打补丁
│   ├── restore.py                    # 基于标记去补丁
│   └── profile_config.py             # 不动其它内容地编辑 config.yaml
└── tests/
    ├── test_patcher.py               # apply / restore / 幂等性测试
    └── fixtures/                     # 精简版 feishu.py + stream_consumer.py
```

## 不通过 Claude Code 直接用

下面四个工具都是独立 CLI，可以直接在终端里跑：

```bash
# 1. 探测环境（只读，不改任何文件）
python tools/detect.py

# 2. 打补丁
python tools/apply.py \
    --install /usr/local/lib/hermes-agent \
    --backup-root ~/.hermes/backups \
    --python /usr/local/lib/hermes-agent/venv/bin/python

# 3. 启用 profile 流式配置
python tools/profile_config.py \
    --config ~/.hermes/profiles/cs-fundamentals/config.yaml

# 4. 去补丁（基于标记，不依赖备份）
python tools/restore.py --install /usr/local/lib/hermes-agent
```

## 工作原理简述

补丁不是基于 line-number 的 diff（那种 diff 在不同 Hermes 版本上很容易失败），而是
**基于正则锚点**——比如 "找 `_FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS = ...` 这一行，
把流式相关的常量插在它下面"。每个插入位置都有：

- 唯一的 slot 名（`feishu_imports` / `feishu_methods` / …）
- BEGIN/END 标记注释，长这样：
  ```
  # >>> hermes-feishu-streaming-card: feishu_imports BEGIN <<<
  …
  # >>> hermes-feishu-streaming-card: feishu_imports END <<<
  ```
- patch 之前 `py_compile` 失败就字节级回滚的兜底

`_replace` 类型的修改（比如修改 stream_consumer 里 first-send 调用的 `metadata=` kwarg）
还会把原始字符串 base64 编码塞进 BEGIN 标记里，restore 时能精确还原。

## License

MIT —— 见父仓库的 LICENSE。
