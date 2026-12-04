# Trace Lens

Trace Lens is a local-first workbench for agent trace forensics. Import real JSON/JSONL traces, inspect the timeline, parent/child structure, durations, retries, errors, orphans and cycles, then use your own OpenAI-compatible model to produce evidence-linked judgments, explanations and an incident report.

Current version: `0.1.0`. This is a runnable candidate, not a full commercial acceptance. Real model quality, production root-cause accuracy and multi-user public authentication are not verified.

## Features

- Import `events` / `spans` array JSON or line-delimited JSONL, up to 2 MiB and 1,000 events; retain the source SHA-256.
- Timeline and event inspector for negative durations, unfinished events, missing parents, cycles, child events outside parent timing, errors and retries.
- Read-only replay in recorded order; never re-invokes the original tools.
- Compare two runs by `kind/name` and occurrence, export CSV; export a single run as JSON/Markdown.
- BYOK model settings stored locally; keys are Fernet-encrypted; saving does not call the provider.
- Confirmed judge/explain/generate/plan tasks with three registered read-only tools; tool errors return to the planner.
- Eight model calls per task, 600-second deadline, 120-second lease, at most four execution attempts; resume, cancel, reconfirm and checkpoints.
- Editable generated section saved as a new revision without dropping refs or unverified items; JSON/Markdown export.

## Run

```powershell
uv sync --extra dev
uv run trace-lens serve
```

Open `http://127.0.0.1:8043`, then configure your own OpenAI Chat Completions-compatible endpoint, model and key at `/app/settings/ai`.

## Boundaries

- Default data directory `./data`; SQLite database and `master.key`; override with `TRACE_LENS_DATA_DIR` and `TRACE_LENS_DB_URL`.
- Local single-user workspace on localhost; no public account or tenant isolation.
- OpenAI Chat Completions-compatible protocol only; no real provider key, cross-provider routing or model-quality certification.
- Replay is recorded-event playback, not real tool execution; parent/child structure does not prove runtime causality.
- Text/Markdown traces only; no PDF parsing or online evidence retrieval.

## Author

Xiaomi · 17612850106 · [wushiyi105-jpg](https://github.com/wushiyi105-jpg)

MIT License.
