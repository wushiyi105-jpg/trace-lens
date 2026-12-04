# Build status

版本 `0.1.0`。状态：已完成包内资源定位、启动/迁移基础、领域与任务失败场景测试、合成 HTTP 模型适配器测试、四档 UI 证据和 GitHub Actions；证据提交 `db409c0` 的远端 CI run `47315063173` 三 job 成功。不是整款完成或验收通过。

## 当前实现

- 轨迹导入：JSON `events`/`spans` 数组或 JSONL；2 MiB、1000 事件上限；源 SHA-256、源序号、字段白名单与 ID 校验。
- 记录层分析：时间线、负时长、未结束、缺父、父子环、子事件超出父计时、错误、重试、用量合计、最慢事件。
- 范围外父事件：选中部分证据时，父事件存在于原始轨迹但不在确认范围，标为 `parent_outside_scope`，不误判为原始数据缺父。
- 只读回放：按记录事件逐步查看，不执行原工具。
- 双运行对比：按 `kind/name` 与出现次序对齐，显示 added/removed/matched 与时长差，导出 CSV。
- 单运行导出 JSON/Markdown；成果导出 JSON/Markdown。
- BYOK：Fernet 加密 Key，页面只显示尾号提示；保存不调用模型；主动连接测试只验证协议。
- 任务：确认来源版本、范围、目标和配置指纹；8 次模型调用预算、600 秒截止、120 秒租约、最多 4 次执行尝试；失败/暂停恢复、取消、检查点、唯一结果。
- 四项能力：判断、解释、生成、规划；规划器只允许 `inspect_run`、`read_event`、`retry_chain`；工具错误作为 observation 返回。
- 成果编辑：生成段可保存新修订，引用与待核实项保留。

## 边界

- 只支持 OpenAI Chat Completions 兼容协议；无真实供应商 Key、真实模型质量、跨供应商路由或模型连接复用。
- 本机单人工作区，默认 localhost；没有公网账户、租户隔离、生产鉴权。
- 回放是已有事件重现，不是执行真实工具；父子结构不证明运行时因果。
- 只读文本/Markdown 轨迹，不解析 PDF、不联网取证；未知上游格式需先转换。
- 无 tag/Release、无真实用户试用、无整款验收。

## 验证

- 本地只做静态检查、空库迁移、TestClient 冒烟和真实浏览器截图；项目 pytest 正式以 GitHub Actions 为准。
- CI 会跑 Python 3.10/3.12 的 Ruff、Alembic 空库升级/回滚/再升级、pytest，以及独立 UI job 的合成 OpenAI-compatible HTTP 服务 + 真实 Uvicorn/Playwright。
- 远端 CI：提交 `464fe95a0e4104befc9a7b9f9d862ae9acea969b` 的 run `47309124427` 三 job 成功；提交 `f63878c000998a78ed08abcad73e8ea649ce2cb4` 的 run `47309610252` 亦三 job 成功。`contracts (3.10)` 18 passed、`contracts (3.12)` 18 passed、`ui-evidence` success，抓取 76 页；`artifacts/ui-flow.json` 76 条，bad 0。
- 本地 wheel `trace_lens-0.1.0-py3-none-any.whl` 含模板、CSS 和迁移；空库 `upgrade → downgrade → upgrade` 通过。

## 历史

- 交接时仅有 Python AST 语法层检查；无 README、uv.lock、tests、CI、成功运行证据，未初始化 Git。

