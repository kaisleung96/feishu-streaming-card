# 实现规格：Hermes Agent + 飞书 CardKit 流式输出

> English: [SPEC.md](./SPEC.md)

这是一份**自包含**规格文档，可以直接交给任何 AI 编码工具（Claude
Code、Cursor、Copilot Workspace、Devin……）作为输入，让它复现 Hermes
Agent 与 `feishu-streaming-card` 的对接，**不需要看仓库里其他任何文件**。

文档是**规定式**的——明确写出要改哪些文件、改在哪里、塞什么代码进去，
并定义了验收测试，让 AI 知道什么时候算做完了。

如果你想要一键自动化做这件事，跑
[hermes-feishu-streaming-card Claude Code skill](./skills/hermes-feishu-streaming-card/)
就行——那个 skill 是这份 spec 的自动化版本。

---

## 1. 目标

让 Hermes Agent 的飞书 gateway 把 LLM 回复渲染成**飞书 CardKit 流式
卡片**——生成期间是逐字打字机动效，结束后切换为**带彩色 header 的富
文本卡片**。其它 gateway 行为（私聊/群聊路由、回复 thread、审批卡片
等）必须保持不变。

## 2. 不在范围内

- **不动**飞书 app 本身、不改其权限/scope、不动管理后台配置。前提是
  app 已开 `im:message:send_as_bot`、`im:message`、`cardkit:card:write`。
- **不创建**也**不修改** Hermes profile。profile YAML 仅修改一个开
  关（见第 7 节）。
- **不修改**其它平台 adapter（Telegram、Slack、Discord 等）。
- **不引入**新依赖，除了 `feishu-streaming-card>=0.1.0`（其传递依赖
  `lark-oapi>=1.4` Hermes 已经有了）。

## 3. 实施前必须验证的前置条件

在改任何文件之前，先确认：

- `<install>/gateway/platforms/feishu.py` 存在且包含
  `class FeishuAdapter` 和 `class FeishuAdapterSettings`。
- `<install>/gateway/stream_consumer.py` 存在且包含
  `class GatewayStreamConsumer` 和 `_send_or_edit`。
- `<install>/venv/bin/python -m pip show feishu-streaming-card` 要么已经
  成功，要么能通过 `pip install` 让其成功（如果机器有内网 pip 镜像
  且尚未同步，加 `--index-url https://pypi.org/simple/` 重试）。
- Hermes 的 Python 解释器 ≥ 3.11（与 Hermes 自身要求一致）。

任何检查失败就**中止**并报告缺失项，**不要**继续。

## 4. Hermes 安装路径参考

```
<install>/                                 # 通常是 /usr/local/lib/hermes-agent
├── gateway/
│   ├── platforms/
│   │   └── feishu.py                      # 主修改目标
│   └── stream_consumer.py                 # 次要修改目标
└── venv/bin/python                        # Hermes 自己的解释器
~/.hermes/profiles/<profile>/config.yaml   # 每个 profile 改一个开关
```

`<hermes_home>` 默认 `~/.hermes`；如果有 `$HERMES_HOME` 就用它。

## 5. 打补丁后必须满足的四条行为契约

内部布局可以不一样，但下面四条必须满足：

1. **首发路由** —— `stream_consumer` 调
   `adapter.send(metadata=meta)` 且 `meta["hermes_streaming"] is
   True` 时，adapter **必须**调 `StreamingCard.open(...)` 创建一个
   `feishu_streaming_card.StreamingCard`，把它作为机器人回复发出去，
   并在 adapter 内部 dict 里注册 `message_id → StreamingCard`，让
   后续 `edit_message` 能找到它。
2. **流式中编辑路由** —— `stream_consumer` 调
   `adapter.edit_message(chat_id, message_id, content, finalize=False)`
   且 `message_id` 是一个已注册的流式卡片时，adapter **必须**调
   `streaming_card.push(content)`（**累积全文**，不是 delta），并返
   回 `SendResult(success=True, message_id=message_id)`。
3. **finalize 处理** —— `stream_consumer` 调
   `edit_message(..., finalize=True)` 时，adapter **必须**调
   `streaming_card.close(final_text=content)`。某个 message_id 收到
   的**第一次** `finalize=True` 触发富文本卡片切换；**第二次**（因
   为 `REQUIRES_EDIT_FINALIZE = True` 时 stream_consumer 会发两次）
   **必须**返回 `SendResult(success=True)` 空操作——**绝不能**
   下穿到 `im.v1.message.update`，那个 API 编辑不了 interactive 消息。
4. **adapter 能力标志** —— `FeishuAdapter` **必须**设置
   `REQUIRES_EDIT_FINALIZE = True`，让 stream_consumer 即使累积文本
   没变化也会发出 finalize 编辑。

如果包导入失败，所有流式代码路径**必须**优雅 fallback 到原有的
`edit_message` 行为（保留旧效果）。打 warning 日志可以；抛异常不行。

## 6. 在 `<install>/gateway/platforms/feishu.py` 里要插入的精确代码

每一段都要插入到指定位置。每一段都要用唯一的标记注释包裹，以便后
续重跑时检测已应用的补丁并跳过；标记格式不强制（参考 skill 用的是
`# >>> hermes-feishu-streaming-card: <slot> BEGIN/END <<<`）。

### 6.1 模块级：包导入（在 `FEISHU_WEBHOOK_AVAILABLE = ...` 之后）

```python
try:
    from feishu_streaming_card import (
        StreamingCard,
        StreamingCardConfig,
        StreamingCardError,
    )
    FEISHU_STREAMING_CARD_AVAILABLE = True
except ImportError:
    FEISHU_STREAMING_CARD_AVAILABLE = False
    StreamingCard = None  # type: ignore[assignment]
    StreamingCardConfig = None  # type: ignore[assignment]
    StreamingCardError = Exception  # type: ignore[assignment]
```

### 6.2 模块级：调参常量（在 `_FEISHU_CARD_ACTION_DEDUP_TTL_SECONDS = ...` 之后）

```python
_FEISHU_CARD_STREAM_MIN_INTERVAL_S = 0.12
_FEISHU_CARD_STREAM_ELEMENT_ID = "answer"
_FEISHU_CARD_STREAM_PRINT_FREQUENCY_MS = 50
_FEISHU_CARD_STREAM_PRINT_STEP = 1
_FEISHU_CARD_STREAM_PRINT_STRATEGY = "delay"
_FEISHU_CARD_STREAM_SUMMARY = "[生成中...]"
_FEISHU_CARD_STREAM_FINAL_HEADER_TEMPLATE = "blue"
_FEISHU_CARD_STREAM_FINAL_TITLE = "Hermes"
_FEISHU_CARD_STREAM_FINAL_MAX_BODY = 28_000
```

### 6.3 `FeishuAdapterSettings` 字段（追加到 dataclass）

```python
streaming_card_enabled: bool = True
```

### 6.4 `_load_settings(...)` 的 kwarg（在 `FeishuAdapterSettings(...)` 构造调用里，已有的 `require_mention=...` 之后）

```python
streaming_card_enabled=_to_boolean(
    extra.get(
        "streaming_card",
        os.getenv("FEISHU_STREAMING_CARD", "true"),
    )
),
```

### 6.5 `_apply_settings(...)` 的第一行函数体

```python
self._streaming_card_enabled = settings.streaming_card_enabled
```

### 6.6 `FeishuAdapter` 类属性（与其它类级常量同位置）

```python
REQUIRES_EDIT_FINALIZE: bool = True
```

### 6.7 `FeishuAdapter.__init__` —— 追加到末尾（`self._load_seen_message_ids()` 之后）

```python
self._streaming_cards: Dict[str, "StreamingCard"] = {}
self._streaming_msg_finalized: "OrderedDict[str, float]" = OrderedDict()
self._streaming_cards_lock = asyncio.Lock()
```

### 6.8 `FeishuAdapter.send(...)` —— 函数体最顶端（连接判断之后）

```python
if (
    getattr(self, "_streaming_card_enabled", False)
    and metadata
    and metadata.get("hermes_streaming")
):
    stream_result = await self._send_streaming_card_first(
        chat_id=chat_id,
        content=content,
        reply_to=reply_to,
        metadata=metadata,
    )
    if stream_result is not None:
        return stream_result
    logger.info(
        "[Feishu] streaming-card first-send unavailable; "
        "falling back to plain message"
    )
```

### 6.9 `FeishuAdapter.edit_message(...)` —— 函数体最顶端（连接判断之后）

```python
async with self._streaming_cards_lock:
    has_streaming_card = message_id in self._streaming_cards
    already_finalized = message_id in self._streaming_msg_finalized
if already_finalized:
    return SendResult(success=True, message_id=message_id, raw_response=None)
if has_streaming_card:
    if finalize:
        ok = await self._stop_streaming_card(
            message_id=message_id,
            final_text=content,
        )
        return SendResult(
            success=ok,
            message_id=message_id if ok else None,
            error=None if ok else "stop_streaming_card failed",
        )
    await self._stream_card_text(
        message_id=message_id,
        text=self.format_message(content),
    )
    return SendResult(
        success=True,
        message_id=message_id,
        raw_response=None,
    )
```

### 6.10 `FeishuAdapter` 的 5 个新方法（插入到 `async def send_exec_approval` 之前）

```python
def _make_streaming_card_config(self):
    if not FEISHU_STREAMING_CARD_AVAILABLE:
        return None
    return StreamingCardConfig(
        title=_FEISHU_CARD_STREAM_FINAL_TITLE,
        final_header_template=_FEISHU_CARD_STREAM_FINAL_HEADER_TEMPLATE,
        streaming_summary=_FEISHU_CARD_STREAM_SUMMARY,
        element_id=_FEISHU_CARD_STREAM_ELEMENT_ID,
        print_step=_FEISHU_CARD_STREAM_PRINT_STEP,
        print_frequency_ms=_FEISHU_CARD_STREAM_PRINT_FREQUENCY_MS,
        print_strategy=_FEISHU_CARD_STREAM_PRINT_STRATEGY,
        min_push_interval_s=_FEISHU_CARD_STREAM_MIN_INTERVAL_S,
        final_max_body_chars=_FEISHU_CARD_STREAM_FINAL_MAX_BODY,
    )

async def _send_streaming_card_first(
    self,
    *,
    chat_id: str,
    content: str,
    reply_to,
    metadata,
):
    if not FEISHU_STREAMING_CARD_AVAILABLE:
        return None
    cfg = self._make_streaming_card_config()
    if cfg is None:
        return None
    receive_id_type = "open_id" if chat_id.startswith("ou_") else "chat_id"
    try:
        card = await StreamingCard.open(
            client=self._client,
            chat_id=chat_id,
            receive_id_type=receive_id_type,
            config=cfg,
            reply_to_message_id=reply_to,
        )
    except StreamingCardError as exc:
        logger.warning("[Feishu] streaming-card open failed: %s", exc)
        return None
    except Exception as exc:
        logger.warning(
            "[Feishu] streaming-card open raised: %s", exc, exc_info=True,
        )
        return None
    async with self._streaming_cards_lock:
        self._streaming_cards[card.message_id] = card
    if content:
        try:
            await card.push(self.format_message(content), force=True)
        except StreamingCardError:
            pass
    return SendResult(
        success=True,
        message_id=card.message_id,
        raw_response=None,
    )

async def _stream_card_text(self, *, message_id: str, text: str) -> bool:
    async with self._streaming_cards_lock:
        card = self._streaming_cards.get(message_id)
    if card is None or card.closed:
        return False
    try:
        return await card.push(text)
    except StreamingCardError:
        return False
    except Exception as exc:
        logger.debug("[Feishu] stream_card push raised: %s", exc)
        return False

async def _stop_streaming_card(
    self,
    *,
    message_id: str,
    final_text,
) -> bool:
    async with self._streaming_cards_lock:
        card = self._streaming_cards.get(message_id)
    if card is None:
        return False
    if card.closed:
        self._mark_finalized(message_id)
        return True
    text = self.format_message(final_text) if final_text is not None else None
    try:
        ok = await card.close(final_text=text)
    except Exception as exc:
        logger.warning("[Feishu] streaming-card close raised: %s", exc)
        ok = False
    async with self._streaming_cards_lock:
        self._streaming_cards.pop(message_id, None)
    self._mark_finalized(message_id)
    return ok

def _mark_finalized(self, message_id: str) -> None:
    self._streaming_msg_finalized[message_id] = time.monotonic()
    while len(self._streaming_msg_finalized) > 128:
        self._streaming_msg_finalized.popitem(last=False)
```

## 7. 在 `<install>/gateway/stream_consumer.py` 里要插入的精确代码

### 7.1 `_send_new_chunk(...)` —— 给 `meta` 设置流式标志

在已有的初始化 `meta` 这一行之后：
```python
meta = dict(self.metadata) if self.metadata else {}
```
追加：
```python
meta["hermes_streaming"] = True
```

### 7.2 `_send_or_edit(...)` 首发分支 —— 替换 `metadata=` kwarg

在 `async def _send_or_edit` 的 `else` 分支里（创建首条消息走的那条
`self.adapter.send` 路径），把已有的 `metadata=self.metadata,` 改为：

```python
metadata={
    **(dict(self.metadata) if self.metadata else {}),
    "hermes_streaming": True,
},
```

`stream_consumer.py` 只改这一处。**不要**动其它带 `metadata=self.metadata`
的调用点（commentary 发送、fallback-final 发送等等），那些都是对的。

## 8. profile YAML 改动（每个 profile 一份，仅在用户同意时改）

每个 profile 的 `~/.hermes/profiles/<name>/config.yaml`，顶层
`streaming:` 块必须包含：

```yaml
streaming:
  enabled: true
  edit_interval: 0.2
  buffer_threshold: 4
```

如果没有这块就追加；如果有但形态不一样（比如只有 `enabled: false`），
就替换整块。文件其它内容**原封不动**——不要重排 YAML、不要删注释。
（基于行的字符串替换就够；除非能保证 round-trip 完整无损，否则不要
通过 pyyaml/ruamel 解析-再发出。）

## 9. 强制安全流程

每次打补丁会话都必须按下面顺序：

1. **备份**所有要改的文件到
   `<hermes_home>/backups/<descriptive-tag>-<timestamp>/`，**先备份
   再写**。
2. **校验目标文件**：在改之前先检查文件是否包含预期的结构标记
   （`class FeishuAdapter` / `class GatewayStreamConsumer` 等）。
   不符合就拒绝继续。
3. **`python -m py_compile`** 跑每个修改过的 Python 文件。任何编译
   错误都要从备份恢复并中止整个会话。
4. **幂等性**：如果文件里已经有补丁标记，跳过那一段。整份 spec 必
   须支持反复重跑。
5. **重启** gateway service（`systemctl restart
   hermes-gateway-<profile>.service`）只在确认 `is-active` 仍然可行
   后再做（编译没炸、包能 import）。

## 10. 验收测试

下面所有项**全部**在用户机器上、**无需额外修复**通过，才算完成：

### 10.1 静态检查
- 在 Hermes venv 里 `python -c "import feishu_streaming_card"` 成功。
- `python -m py_compile <install>/gateway/platforms/feishu.py` 退出码 0。
- `python -m py_compile <install>/gateway/stream_consumer.py` 退出码 0。
- `python -c "from gateway.platforms.feishu import FeishuAdapter; \
  assert FeishuAdapter.REQUIRES_EDIT_FINALIZE is True"` 退出码 0。

### 10.2 真机验证
重启 `hermes-gateway-<profile>.service` 并发一条会让模型输出 ≥ 200 字
的 prompt 后：

- 用户在聊天里看到**恰好一条**消息——一张飞书 interactive 卡片。
  **不能**有额外的纯文本/post 消息重复同一段回答。
- 流式中：卡片正文 markdown 文字逐字动画显示（打字机效果）。
- 流式结束后：卡片有彩色 header（默认 `blue`），聊天预览文案不再是
  `[生成中...]`，卡片可以转发。

### 10.3 幂等性
对**已经打过补丁**的文件再跑一遍整个流程，**必须**是 no-op（零新
编辑），且**必须**仍然通过 10.1。

### 10.4 反向：不影响其它 adapter
- `gateway/platforms/*.py` 中其它平台文件全部没动。
- 对非飞书平台，`_send_or_edit` 首发会带上
  `metadata={..., "hermes_streaming": True}`，但它们的 adapter 不读
  这个键（无行为变化）。通过读取 Telegram 或 Slack 的 adapter 代码
  并确认它们都没检查 `metadata.get("hermes_streaming")` 来验证。

### 10.5 回滚
- 自动备份目录里有每个被改文件的字节级精确副本。
- 把备份覆盖回去并重启服务后，旧行为完全恢复（在下次 prompt 时观察
  到聊天回到了旧的"闪烁式 update"路径，即可确认）。

## 11. 必须正面处理的常见坑

- **双 finalize** —— 当 `REQUIRES_EDIT_FINALIZE = True` 时
  stream_consumer 会连发两次 `finalize=True` 编辑。第二次到达时流
  式卡片已经被关闭、`message_id` 已从 `_streaming_cards` 删除。如
  果 `edit_message` 在第二次时下穿到老的 `im.v1.message.update`
  路径，用户会收到一条重复的纯文本消息。第 6.9 节里
  `already_finalized` 短路就是处理这个的，**不能**省。
- **CardKit 单元素限制** —— `streaming_mode = true` 期间卡片只能
  含一个 markdown 元素。按钮、折叠面板、多 section 都得等到流式
  结束 swap 之后再加。这是库层强制的，**不要**绕过。
- **单卡 QPS 上限** —— CardKit 单卡上限 10 push/秒。库层用
  `min_push_interval_s`（默认 0.12s）做节流；**不要**降到 ~0.1s
  以下。
- **markdown 与累积 push 语义** —— `card.push(text)` 收的是**累积**
  文本。如果不小心传 delta，每次 push 都会整段重渲染，打字机效果
  失效。
- **预览文案的 Unicode** —— `[生成中...]` 含 CJK 字符；确保你的
  文件是 UTF-8，编辑器不会把括号自动归一化。
- **内网 pip 镜像** —— 很多云 VM 把 pip 走内网镜像，新发的
  `feishu-streaming-card` 可能要几小时才同步过来。默认装失败时
  改用 `--index-url https://pypi.org/simple/` 重试。

## 12. 范围外的加固（加分项，不是必需）

- 单条消息的指标（push 次数、首帧时长）。
- 让 `print_step` / `print_frequency_ms` 可按 profile 配置。
- 多语言摘要文案。
- 端到端打通 `feishu.streaming_card.enabled: false` 配置开关来按
  profile 关闭（dataclass 字段已经有了；把 kill switch 端到端连起
  来留给实施者）。
- 把流式结束的富文本切换换成自定义 JSON 布局（库支持 `final_card=...`
  参数；spec 不要求暴露这个）。

## 13. 本 spec 的版本

这是 **Spec v1**，对应 `feishu-streaming-card 0.1.x` + 任何包含第 3
节列出的结构特征的 Hermes Agent 版本。后续 spec 版本会在以下情况
递增：

- 库发布破坏性的 0.2.0+ API 变更。
- Hermes Agent 重构 `gateway/platforms/feishu.py` 导致第 6 节的锚点
  行不再存在。
- 增加新的行为契约（比如 CardKit 解除单元素限制后，支持多元素流
  式）。

## 14. 术语表

- **CardKit**：飞书开放平台的交互卡片子系统，对外暴露在
  `lark_oapi.api.cardkit.v1`。
- **streaming_mode**：v2 卡片的 config flag，开启后每个卡片可有
  一个 markdown 元素接受打字机式更新。
- **sequence**：每次 CardKit 局部更新调用都必须带的严格单调递增
  整数；库层自己维护。
- **rich-card swap-in**：流式结束后调用的 `cardkit.v1.card.update`，
  用一张可包含彩色 header、多元素、按钮等的卡片替换掉只含 markdown
  的流式卡片。
- **REQUIRES_EDIT_FINALIZE**：stream_consumer 在 adapter 上读取的属
  性，告诉它即使文本没变也必须发一次 `finalize=True` 编辑。
