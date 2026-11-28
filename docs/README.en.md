# PMM — Personal Memory Model

**A local-first, auditable memory system for one person's identity, memories, relationships,
personality and values — packaged as a runnable agent that a family can inherit.**

`Python 3.10+` · `SQLite` · `PySide6` · `FastAPI` · **no cloud, no telemetry, no API keys required**

[![Download](https://img.shields.io/badge/Download-PMM.exe_79.4_MB-2ea44f?style=for-the-badge)](https://github.com/hhmdir123456789/PMM/releases/latest)
[![License](https://img.shields.io/badge/license-MIT_OR_Apache--2.0-blue?style=for-the-badge)](../LICENSE)
[![Self-checks](https://img.shields.io/badge/self--checks-34%2F34-success?style=for-the-badge)](launch/)
[![Platform](https://img.shields.io/badge/platform-Windows_x64-lightgrey?style=for-the-badge)]()

> **⬇ No-install build**: download [`PMM-win64-v1.0.0.zip`](https://github.com/hhmdir123456789/PMM/releases/latest) (79.4 MB), unzip, run `PMM.exe`.
> First launch takes ~10 s; data lives in `pmm.db` next to the executable.


![Memory browser](screenshots/01-memories.png)

---

## What it is

A desktop application plus CLI/HTTP API that stores a person's life data locally and turns it
into three things:

1. **A queryable memory** — 20 memories in the demo, with types, dates, confidence and importance.
2. **A governed generator** — every piece of generated content must pass four checks
   (signature / value / compliance / attribution) before it can be published.
3. **An inheritable package** — value kernel, persona, memory index and knowledge can be exported
   as a signed `.pmmpack.zip`, verified on install, and handed to the next generation.

## What it is **not**

We are deliberately explicit, because "digital immortality" is an easy thing to oversell:

- ❌ It does **not** revive consciousness. It preserves information, voice and values.
- ❌ It is **not** an encrypted vault. The password is a local gate, the SQLite file itself is not encrypted.
- ❌ It is **not** a legal will. Authorisation documents are engineering artefacts, not legal instruments.
- ❌ It is **not** cloud AI. Default generation is a local template engine; a local Ollama model is optional.

---

## Highlights

| Capability | Implementation |
|---|---|
| **Chained-hash audit** | Every write appends `prev_hash → current_hash`. Editing an actor, a hash, a payload, or deleting a middle row is detected and located. |
| **Sealed value kernel** | Constraints live in the DB behind `BEFORE UPDATE/DELETE` triggers. No API can rewrite them. |
| **Four checks before publish** | signature (taboo/persona) · value (red lines + kernel) · compliance (privacy/impersonation) · attribution (fabricated memory IDs). |
| **Input-level refusal** | If the *request itself* touches a taboo ("should I borrow money to gamble?"), generation is refused, nothing is produced, and the refusal is audited. |
| **Precise context injection** | Top-K memories with a self-adjusting importance threshold (75th percentile clamped to 3–7), a "most-relevant always kept" bypass, and an explicit character budget. |
| **Ability packs** | `.pmmpack.zip` with `payload_sha256`; abilities union on install, persona not transplanted by default, value kernel never packed. |
| **Cross-process signals** | UI / CLI / HTTP can hand off short messages with TTL, stored in SQLite. |
| **Single-writer queue** | 18 write endpoints are serialised through one writer thread (`BEGIN IMMEDIATE`), keeping business writes and audit entries in the same transaction. |
| **Local password** | PBKDF2-HMAC-SHA256, 200k iterations, 16-byte salt, 5 failed attempts → 30 s lock with exponential backoff. |

### Screenshots

| Audit trail | Agent page |
|---|---|
| ![Audit](screenshots/04-audit.png) | ![Agent](screenshots/05-agent.png) |

More: [authorisation documents](screenshots/02-documents.png),
[carriers & migration](screenshots/03-carriers.png).

---

## Quick start

### Windows, one click

```bat
install.bat        :: finds Python 3.10+, creates .venv, installs deps, loads demo data
run.bat            :: desktop UI
run_api.bat        :: HTTP API on http://127.0.0.1:8000/ (project page) and /docs
```

### Prebuilt exe

Download `PMM-win64-v1.0.0.zip`, unzip, run `PMM.exe`. Data lives next to the exe (`pmm.db`).

### From source

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python main.py init
python ui_main.py
```

### Verify it yourself

```powershell
python selfcheck_all.py      # 34 unattended module self-checks
python tools\demo_refusal.py # input-level refusal + audit trail
python tools\seed_demo.py    # regenerate the demo database
```

---

## Demo data

`demo.db` ships a complete, fictional family so the UI is never empty:

- 4 people: 张建国 (1938–2024), 李秀兰, 张伟, 张小满
- 20 memories (1998 family photo, 1998 flood watch, learning WeChat in 2015 …)
- 9 relations, 3 persona profiles, 2 ability designs
- 2 authorisation documents, 2 carriers, 1 migration, 2 creative outputs, 1 confirmed contribution

Open the app and you land on 张建国, whose status shows `纪念中（2024-11-02）` — the system is
built for the case where the person is gone and the family keeps the memory.

---

## Architecture

```
ui_main.py  ─┐
cli.py      ─┼─▶ api.py  (permission gate: self always allowed, cross-subject → 403)
web_api.py  ─┘        │
                      ├─ core / retrieval / context    identity · memory · injection
                      ├─ creative_agent → creative_check (4 checks)
                      ├─ audit                        chained hashes
                      ├─ value_kernel                 DB triggers, sealed
                      ├─ pack / agent_pack            ability packs
                      └─ signals                      cross-process handoff

pmm.db (WAL)  ├─ 39 logical tables
              ├─ memory_fts (FTS5 trigram, built on demand)
              └─ audit_log  prev_hash → current_hash → …
```

**Scale:** 58 Python modules · ~19,300 lines · 39 logical tables · 87 `api.py` functions ·
36 HTTP routes · 70 CLI subcommands · 12 agent tools · 34/34 unattended self-checks.

---

## Security model — and its limits

| Mechanism | Reality |
|---|---|
| Local password | Gates the desktop app; **does not encrypt** `pmm.db` |
| Audit chain | Unkeyed SHA-256 chain: detects casual tampering, not a determined actor with write access |
| Value kernel triggers | Block `UPDATE/DELETE`; can be dropped by anyone who can run SQL |
| Ability pack hashes | `payload_sha256` + file SHA256; tampering is rejected |
| HTTP API token | Optional `PMM_API_TOKEN` → `X-PMM-Token` |
| Write queue | In-process only; cross-process serialisation relies on SQLite's file lock |

We would rather ship a system with honest boundaries than a marketing claim that fails an audit.

---

## Roadmap

- [ ] Unify the two ability-pack implementations (`package_id` vs `pack_uid`)
- [ ] Merge `persona.py` / `persona_profile.py`
- [ ] Versioned value kernels (drop `agent_uid UNIQUE`, allow v2 with lineage)
- [ ] Database encryption (SQLCipher) so the password actually locks data
- [ ] Expose PMM as an MCP server (read-only tools)
- [ ] Local embeddings for semantic retrieval

---

## License

**Dual-licensed, MIT as the primary option:**

- [`LICENSE`](../LICENSE) — **MIT (recommended for most users)**
- [`LICENSE-APACHE`](../LICENSE-APACHE) — Apache-2.0, which adds an express patent grant

```
SPDX-License-Identifier: MIT OR Apache-2.0
```

Copyright (c) 2026 PMM contributors.

## Documents

- [中文 README](../README.md) — full feature and operations guide
- [docs/AGENT_DESIGN.md](AGENT_DESIGN.md) — layered design, lifecycle, tool table
- [docs/launch/](launch/) — launch copy, release notes, compliance checklist
