# feishu-streaming-card

飞书 / Lark **CardKit 流式卡片** 的最小助手包——只用 10 行代码，给你的 AI 机器人加上原生
打字机效果 + 流式结束后的彩色富文本卡片切换。

> English: [README.md](./README.md)

```python
import lark_oapi as lark
from feishu_streaming_card import StreamingCard

client = lark.Client.builder().app_id(APP_ID).app_secret(APP_SECRET).build()

async with await StreamingCard.open(client=client, chat_id=USER_OPEN_ID) as card:
    buffer = ""
    async for delta in your_llm.stream(...):
        buffer += delta
        await card.push(buffer)
# 上下文管理器退出时自动把卡片切换为彩色富文本卡片
```

不需要自己处理 `card_id`、`sequence`、节流、`cardkit.v1.card.update` 与
`cardkit.v1.card.settings` 的双调用问题——这些都封装在库里了。

---

## 为什么需要这个包

飞书 [CardKit 流式更新](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/feishu-card/streaming-update-instructions)
能给消息卡片做出漂亮的打字机效果，但 SDK 要求你必须：

1. 创建卡片实体（`cardkit.v1.card.create`）
2. 把实体作为 interactive 消息发送（`im.v1.message.create`）
3. 每个 token 推一次累积全文，且 `sequence` 必须严格单调递增（`cardkit.v1.card_element.content`）
4. 节流到 10 QPS/卡 以下，否则会被限流
5. 流式结束时调用 `cardkit.v1.card.update`（或 `.settings`）退出 streaming_mode 并替换为
   富文本卡片——否则聊天预览栏永远停在 `[生成中...]`，且卡片无法被转发

这个包**全部替你做了**。你只要 push 累积文本然后退出 context manager 就行。

---

## 安装

```bash
pip install feishu-streaming-card
```

需要 Python 3.9+ 和 `lark_oapi >= 1.4`。

---

## 准备清单

去 [飞书开放平台后台](https://open.feishu.cn/app)：

- 启用机器人能力
- 开通权限：
  - `im:message:send_as_bot` —— 以应用身份发卡片
  - `im:message` —— 接收 / 回复消息（仅当你需要响应入站消息时）
  - `cardkit:card:write` —— **流式卡片必需**

没有 `cardkit:card:write` 权限的话，`StreamingCard.open()` 会抛 `StreamingCardError`。

飞书**客户端**版本必须 ≥ 7.20——更老的客户端只能看到卡片标题和"请升级"占位符。

---

## 快速开始

### 1) 自定义文本流

```python
import asyncio, os, lark_oapi as lark
from feishu_streaming_card import StreamingCard, StreamingCardConfig

async def main():
    client = (
        lark.Client.builder()
        .app_id(os.environ["FEISHU_APP_ID"])
        .app_secret(os.environ["FEISHU_APP_SECRET"])
        .build()
    )

    cfg = StreamingCardConfig(title="机器人", final_header_template="green")

    async with await StreamingCard.open(
        client=client,
        chat_id=os.environ["FEISHU_RECEIVE_ID"],   # open_id 或 chat_id
        receive_id_type="open_id",                  # 或 "chat_id"
        config=cfg,
    ) as card:
        # 推累积文本，不要推 delta —— 库会自己处理节流
        buffer = ""
        for ch in "你好，我是流式 AI 卡片 demo":
            buffer += ch
            await card.push(buffer)
            await asyncio.sleep(0.03)
```

详见 `examples/quickstart.py`。

### 2) 直接驱动一个 `async for` LLM 流

```python
from feishu_streaming_card import stream_into_card

card = await stream_into_card(
    client=feishu_client,
    chat_id=open_id,
    deltas=your_async_llm_stream(),
)
print(card.message_id)   # 用这个 message_id 来串后续回复
```

`examples/with_openai.py` 是真实的 OpenAI 接入示例。

---

## 公开 API

| 名称 | 类型 | 用途 |
|---|---|---|
| `StreamingCard.open(...)` | classmethod (async) | 创建并发送卡片，返回可用实例 |
| `StreamingCard.push(text, *, force=False)` | async method | 推累积文本；按 `min_push_interval_s` 节流 |
| `StreamingCard.close(*, final_text=None, final_card=None)` | async method | flush 最后一帧 + 替换为富文本卡片，幂等 |
| `StreamingCard.message_id` / `.card_id` / `.chat_id` / `.closed` | properties | 状态查询 |
| `stream_into_card(...)` | async function | 一站式 helper：open → 驱动 → close |
| `StreamingCardConfig` | dataclass | 调参（见下表） |
| `build_streaming_card_json(...)` | function | 自定义流式阶段卡片 JSON |
| `build_final_rich_card(...)` | function | 自定义流式结束后的卡片 |
| `StreamingCardError` | exception | 创建卡片或发消息失败时抛出 |

### 调参（`StreamingCardConfig`）

| 字段 | 默认值 | 作用 |
|---|---|---|
| `element_id` | `"answer"` | 流式期间被更新的 markdown 元素 id |
| `title` | `"AI"` | 流式卡片 header 标题 |
| `final_header_template` | `"blue"` | 富文本卡片 header 颜色 |
| `streaming_summary` | `"[生成中...]"` | 流式期间的聊天预览文案 |
| `print_step` | `1` | 客户端每帧渲染多少字 |
| `print_frequency_ms` | `50` | 客户端两帧之间的间隔（毫秒） |
| `print_strategy` | `"delay"` | `"delay"` 排队不丢字；`"fast"` 收到新 push 立即冲刷队列 |
| `min_push_interval_s` | `0.12` | 服务端节流（CardKit 单卡上限 10 QPS） |
| `final_max_body_chars` | `28000` | 富文本卡片 markdown body 长度上限 |

LLM 输出速度约 80 字/秒时默认配置体验最稳；如果你的 LLM 输出更快，可以
`print_step=2~3` 配 `print_frequency_ms=30` 让客户端跟上。

---

## 自定义卡片布局

`StreamingCard.open(initial_card=...)` 自定义流式期间的卡片，
`close(final_card=...)` 自定义流式结束后的卡片：

```python
async with await StreamingCard.open(
    client=client, chat_id=open_id,
    initial_card={
        "schema": "2.0",
        "header": {"title": {"tag": "plain_text", "content": "Custom"}},
        "config": {
            "streaming_mode": True,
            "summary": {"content": "thinking…"},
        },
        "body": {"elements": [
            {"tag": "markdown", "element_id": "answer", "content": ""},
        ]},
    },
) as card:
    ...
    await card.close(final_card={
        "schema": "2.0",
        "header": {"title": {"tag": "plain_text", "content": "Done"},
                   "template": "purple"},
        "config": {"streaming_mode": False, "enable_forward": True},
        "body": {"elements": [
            {"tag": "markdown", "content": final_text},
            {"tag": "action", "actions": [
                {"tag": "button", "text": {"tag": "plain_text", "content": "👍"},
                 "value": {"vote": "up"}},
                {"tag": "button", "text": {"tag": "plain_text", "content": "👎"},
                 "value": {"vote": "down"}},
            ]},
        ]},
    })
```

> 流式阶段**只能放一个 markdown 元素**——这是飞书 API 限制，不是我们的限制。
> 按钮 / 折叠面板 / 多个 section 都要等到流式结束 swap 之后才能加。

---

## 限制与坑

- **流式期间只能放一个 markdown 元素**。要交互组件就用 `final_card=` 在结束后切换。
- **`message_id` 和 `card_id` 是两个不同的东西**。`message_id` 是 IM 消息 id（用于回复 thread），
  `card_id` 是 CardKit 实体 id（用于直接调 CardKit API）。
- **同一个 card_id 只能发一次**。要发到另一个聊天，重新 `open` 一个。
- **流式期间无法转发**。`close()` 会调 `cardkit.card.update` 关掉 streaming_mode；
  关掉之后用户才能看到转发按钮。
- **`push(text)` 收的是累积文本，不是 delta**。同前缀的累积会触发打字机；
  前缀不同则整段重渲染。
- **CardKit 10 分钟后自动关流**。仍然要主动 `close()`（或用 context manager）——
  残留的 `[生成中...]` 预览体验差。

---

## 常见问题排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `StreamingCardError: ... code=99991663` | app 没开 `cardkit:card:write` | 后台加权限，重新发版 |
| `code=230003` schema 错误 | 传的是 v1 卡片 JSON | 顶层加 `"schema": "2.0"` |
| 卡片永远停在 `[生成中...]` | 没调 `close()` | 用 `async with` 或加 `try/finally` |
| 打字机"敲一段卡一下" | LLM 出字比客户端渲染快 | `print_step` 调到 2~3 / `print_frequency_ms` 降到 30 |
| `code=230020` sequence 错误 | 多 producer 没串行化 | 库本身已处理；只有直接调内部方法时才会出现 |

---

## Hermes Agent 集成

如果你想在**已部署的 Hermes Agent** 上加这个打字机效果（而不是从头
写一个新机器人），有两条现成的路径：

| 路径 | 适合谁 | 怎么用 |
|---|---|---|
| Claude Code skill | Claude Code 用户 | `/hermes-feishu-streaming-card` —— 见 [`skills/hermes-feishu-streaming-card/`](./skills/hermes-feishu-streaming-card/) |
| 实现规格文档 | 任何 AI 编码工具 / 人 | 把 [`SPEC.zh-CN.md`](./SPEC.zh-CN.md) 喂给你的 AI 助手；里面有每段代码、每个锚点位置和验收测试 |

## License

MIT —— 见 [LICENSE](./LICENSE)。

## Author

Kai Sleung &lt;kasileung96@gmail.com&gt;
