# Hacker News / r/LocalLLaMA 发帖稿

## 标题（三选一）

1. `Show HN: A local-first AI agent that preserves a family's memory, with an auditable refusal path`
2. `I built a local-first memory system for my family — SQLite, chained-hash audit, no cloud`
3. `Show HN: PMM – personal memory model with value-kernel checks before any content is published`

> HN 偏好克制的标题。避免 "digital immortality" 出现在标题里，放在正文解释。

---

## 正文（英文，可直接贴）

```
Hi HN,

I've been building a local-first memory system called PMM (Personal Memory Model).
It started from a practical question: when someone in the family dies, what actually
survives? Photos and recordings are passive. Chat logs are owned by whoever runs the
server. I wanted something that a family could keep, verify, and hand over.

What it does:

- Stores one person's identity, memories (typed, dated, weighted), relationships,
  persona (traits / style / taboo words / values / voice notes) in a single SQLite file.
- Generates content (family stories, genealogy) through a local template engine by
  default. A local Ollama model is optional; nothing calls a cloud API.
- Every generated piece must pass four checks before it can be published:
  signature (persona taboo words), value (red lines + sealed constraints),
  compliance (privacy / impersonation), attribution (cited memory IDs must come
  from the injected context). Failure → rejected, not silently published.
- Every write appends to a chained-hash audit log (prev_hash → current_hash).
  I tested four tampering modes — editing an actor, editing a hash, editing the
  payload, deleting a middle row — and verification locates the broken entry.
- The value kernel (the person's hard constraints) is sealed at the DB layer with
  BEFORE UPDATE/DELETE triggers. No API exposes an update path.
- Ability packs (.pmmpack.zip) carry abilities + self-accumulated knowledge, with
  payload_sha256; installing one never transplants the value kernel.

One detail I care about: refusal happens before generation.

If a request itself contains a taboo the person set ("should I borrow money to
gamble?"), the system refuses to generate at all, writes a `blocked` audit entry,
and produces no output. A control request on a neutral topic goes through normally.
I added this because a filter that only inspects output is easy to bypass with
phrasing, and because "the AI said no" is meaningless if it still produced the text.

What it is not (please don't read more into it than this):

- Not consciousness revival. It preserves information, voice and values.
- Not an encrypted vault. The password gates the app; the SQLite file is not encrypted.
- The audit chain is unkeyed SHA-256, so it detects casual tampering, not a determined
  actor with write access to the DB.
- The default generator is a template engine, not an LLM. Quality is modest; the
  pipeline (retrieval, checks, audit) is the interesting part.

Stack: Python 3.10+, PySide6 desktop UI, FastAPI, SQLite (WAL), 58 modules,
~19k lines, 34/34 module self-checks, single-file Windows exe built with PyInstaller.

Demo data is a fictional four-person family (20 memories) so the UI is not empty on
first run.

I'd especially like feedback on:

1. Is the input-level refusal the right place to stop, or should the pipeline also
   refuse when the *retrieved* context contains taboo material?
2. The audit chain is per-database and unkeyed. Has anyone here shipped a
   keyed/append-only log for a single-user app without a server?
3. For inheritance, the pack format is just zip + sha256 + manifest. Is there a
   lighter-weight signing scheme that non-technical families could verify?

Repo: https://github.com/hhmdir123456789/PMM
Screenshots: docs/screenshots/ (dark UI, memory browser, audit trail)
```

---

## r/LocalLLaMA 版本（更技术、更短）

```
I built a local-first memory layer for family history, with checks before anything
is published. No cloud calls by default; Ollama is optional.

Design notes that might be useful to others:

- Context injection: Top-K memories, importance threshold = 75th percentile of
  candidates clamped to [3,7], plus a "most relevant is always kept" bypass and a
  hard character budget. Fixed thresholds failed badly: a person whose memories are
  all `episodic` (baseline 5) got zero context under a ">= 6" rule.
- Checks: signature / value / compliance / attribution. Attribution verifies that any
  [MEM-xxxx] citation in the output came from this run's injected set — it catches
  fabricated citations, not semantic drift.
- Refusal is input-level: taboo in the request → no generation, `blocked` audit row.
- SQLite: WAL + busy_timeout, plus a single-writer queue for the HTTP API
  (BEGIN IMMEDIATE, one writer thread) so business writes and audit rows commit
  in the same transaction.
- I excluded torch/ChatTTS/openai from the PyInstaller build; making optional imports
  lazy was necessary (one module imported openai at top level and crashed the exe).

Known weak spots I'd like help with:
- Cross-process writes (UI + API at once) still rely on SQLite's file lock.
- No embedding model; semantic fallback is character n-gram hashing.
- The "value kernel" is immutable at the DB layer, but anyone with file access can
  DROP the trigger. Keyed signatures would be better.

Repo: https://github.com/hhmdir123456789/PMM
```

---

## 发帖时机与礼仪

- **HN**：周二至周四 08:00–10:00 美东（北京时间 20:00–22:00）。发完 2 小时内必须回评论。
- **Reddit**：先看版规；`r/LocalLLaMA` 允许 Show 帖，但正文要贴技术细节，纯链接会被删。
- **不要**在同一天把同一段话发到多个版；HN 的 `Show HN:` 前缀不要省。
- 图片：HN 不显示图片，放仓库链接；Reddit 可传第一张图。
