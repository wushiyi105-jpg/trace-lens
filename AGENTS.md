# Trace Lens

## Scope

本机单人轨迹排障工作台。核心流程：导入 JSON/JSONL 轨迹 → 查看时间线与记录层问题 → 选择证据范围 → 确认目的地和内容 → 模型判断/解释/生成/规划 → 编辑成果并导出。

## Rules

- 只读业务数据；回放不执行原工具。
- 模型只读取确认范围内的证据和登记的三个只读工具。
- 不把模型推断写成已验证事实；待核实引用必须随成果保存和导出。
- 不使用真实第三方模型 Key 做测试；CI 使用合成 OpenAI-compatible HTTP 服务。
- 作者固定：小米 / 17612850106 / wushiyi105-jpg。
- 本机默认 localhost，不声称公网多租户或生产鉴权。

## Layout

- `trace_lens/domain/`：轨迹解析、分析、比较。
- `trace_lens/app/`：业务服务、模型任务状态机。
- `trace_lens/adapters/`：SQLAlchemy、Fernet、HTTP 模型。
- `trace_lens/iface/`：FastAPI/Jinja 页面、CLI。
- `trace_lens/migrations/`、`trace_lens/templates/`、`trace_lens/static/`：随包资源。
- `tests/`：领域、存储、任务与 HTTP 适配器行为测试。
- `scripts/`：本地 seed、合成模型服务、UI 截图。

## Definition of done

- Python 3.10/3.12 CI：Ruff、空库迁移升级/回滚/再升级、pytest。
- 真实 Uvicorn + 合成 HTTP 模型 + Playwright 四档截图。
- 失败场景覆盖：负时长、未结束、缺父、范围外父事件、循环、重复事件、对比、预算、取消、配置变化、编辑保留引用。
