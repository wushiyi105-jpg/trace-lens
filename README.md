# Trace Lens

Trace Lens 是一个本机运行的智能体轨迹排障工作台：导入真实 JSON/JSONL 轨迹，先看事件、父子关系、时长、重试、错误、孤儿和循环，再用自己的 OpenAI 兼容模型生成带事件引用的判断、解释和排障报告。

当前版本：`0.1.0`。这是可运行候选，不是整款商用验收；真实模型质量、生产环境根因和公网多用户鉴权未验证。

## 能做什么

- 导入 `events` / `spans` 数组 JSON 或逐行 JSONL，最大 2 MiB、1000 个事件；保留源内容 SHA-256。
- 展示时间线、事件详情、记录层问题：负时长、未结束、缺父、父子环、父事件超出计时范围、错误和重试。
- 只读回放：按记录顺序重现事件，不重新调用原工具。
- 两次运行按 `kind/name` 与出现次序对齐，导出 CSV；单次运行导出 JSON/Markdown。
- BYOK：地址、模型名和 Key 保存于本机，Key 使用 Fernet 加密；保存不调用模型。
- 确认后执行判断、解释、生成、规划四项模型能力；规划只使用登记的三个只读工具，工具错误回到规划器改选动作。
- 任务有 8 次模型调用预算、600 秒截止、120 秒租约、最多 4 次执行尝试；支持失败/暂停恢复、取消、重新确认和检查点。
- 成果可编辑生成段并保存为新修订，引用和待核实项不会被编辑覆盖；导出 JSON/Markdown。

## 启动

需要 Python 3.10+ 与 [uv](https://docs.astral.sh/uv/)。

```powershell
uv sync --extra dev
uv run trace-lens serve
```

打开 `http://127.0.0.1:8043`。首次使用先在 `/app/settings/ai` 填写自己的 OpenAI Chat Completions 兼容地址、模型名和 Key。

也可以直接启动 ASGI 应用：

```powershell
$env:TRACE_LENS_DATA_DIR = "data"
uv run uvicorn trace_lens.iface.web:create_app --factory --host 127.0.0.1 --port 8043
```

## 命令

```powershell
uv run trace-lens doctor
uv run trace-lens serve --port 8043
uv run alembic upgrade head
uv run pytest -q
uv run ruff check trace_lens tests
```

## 数据与边界

- 默认数据目录 `./data`，SQLite 数据库 `trace-lens.db`，Fernet 密钥 `master.key`；可用 `TRACE_LENS_DATA_DIR` 和 `TRACE_LENS_DB_URL` 覆盖。
- 本机单人工作区，默认只监听 localhost；没有公网账户、租户隔离和生产鉴权。
- 只支持 OpenAI Chat Completions 兼容协议；不包含真实供应商 Key、跨供应商路由或真实模型质量认证。
- 回放是已有事件重现，不是执行真实工具；父子结构不等于已证明因果。
- 只读文本/Markdown 轨迹，不解析 PDF、不联网取证；未知上游格式需先转换。

## 开发

```powershell
uv sync --locked --extra dev
uv run ruff check trace_lens tests
uv run pytest -q
```

CI 在 Python 3.10/3.12 上跑 Ruff、Alembic 空库升级/回滚/再升级、pytest，以及独立 UI job：合成 OpenAI-compatible HTTP 服务 + 真实 Uvicorn + Playwright 四档截图。

## 作者

小米 · 17612850106 · [wushiyi105-jpg](https://github.com/wushiyi105-jpg)

MIT License。
