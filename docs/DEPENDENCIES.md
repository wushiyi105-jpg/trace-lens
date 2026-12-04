# Dependencies

- `fastapi`, `uvicorn`：本机 Web 工作台。
- `jinja2`, `python-multipart`：页面模板与表单/文件上传。
- `sqlalchemy`, `alembic`：SQLite 持久化与迁移。
- `httpx`：真实 OpenAI-compatible HTTP 模型适配器。
- `cryptography`：Fernet 加密 BYOK Key。
- `typer`：`trace-lens` CLI。
- `jsonschema`：模型报告结构校验。
- 开发：`pytest`, `ruff`, `playwright`。

## 分层

- `domain/`：纯轨迹解析/分析/比较，不依赖 Web 或数据库。
- `app/`：业务服务与任务状态机，依赖 `ports/` 协议。
- `adapters/`：SQLAlchemy、Fernet、HTTP 模型。
- `iface/`：FastAPI/Jinja 与 CLI。
- `migrations/`、`templates/`、`static/`：包内资源，随 wheel 分发。

## 运行环境

- Python 3.10+；CI 覆盖 3.10 与 3.12。
- 默认 SQLite；不需要外部数据库或消息队列。
- 模型只支持 OpenAI Chat Completions 兼容协议。
