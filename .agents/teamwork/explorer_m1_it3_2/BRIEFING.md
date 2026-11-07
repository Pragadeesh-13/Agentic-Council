# BRIEFING — 2026-11-07T14:56:00Z

## Mission
Investigate codebase-wide occurrences of the null-coercion vulnerability (`dict.get(key, "")` returning `None` and converting via `str(None)` to `"None"`) across route handlers in `app/main.py` and other modules in `app/`, providing an evidence-backed inventory of affected locations and a unified fix strategy for workers without implementing code changes.

## 🔒 My Identity
- Archetype: explorer
- Roles: investigator, synthesizer
- Working directory: D:\Agentic-Council\.agents\teamwork\explorer_m1_it3_2
- Original parent: eb7a26a5-195a-4838-ad91-e5c6dc228c65
- Milestone: M1 Iteration 3

## 🔒 Key Constraints
- Read-only investigation — do NOT implement code changes.
- Write only to own folder (`D:\Agentic-Council\.agents\teamwork\explorer_m1_it3_2`).
- Never name files AGENTS.md or GEMINI.md.

## Current Parent
- Conversation ID: eb7a26a5-195a-4838-ad91-e5c6dc228c65
- Updated: 2026-11-07T14:56:00Z

## Investigation State
- **Explored paths**:
  - `app/main.py` (all endpoints: `/api/auth/signup`, `/api/auth/login`, `/api/auth/google`, `/api/round/begin`, `/api/config`, `/api/run`, `/api/next`, `/api/models`, `/api/stream`)
  - `app/auth/key_vault.py`, `app/auth/session.py`, `app/auth/crypto.py`
  - `app/providers/base_driver.py`, `app/providers/openai_driver.py`, `app/providers/anthropic_driver.py`, `app/providers/mock_driver.py`, `app/providers/__init__.py`
  - `app/simulation/orchestrator.py`, `app/simulation/round_barrier.py`, `app/simulation/state.py`, `app/simulation/keyword_analyzer.py`, `app/simulation/session_registry.py`
  - `app/prompts/council_prompts.py`, `app/prompts/verdict_prompts.py`
  - `app/personas/alliance_resolver.py`, `app/personas/roster_builder.py`, `app/personas/state_profiles.py`
  - `tests/test_challenger_m1_g2_2.py`
- **Key findings**:
  - Confirmed 2 CRITICAL vulnerabilities in `app/main.py`:
    1. `app/main.py:456-460` (`POST /api/auth/login`): `username = str(body.get("username", ""))` -> `"None"`, bypassing auth and granting authenticated session `token_None` for null credentials.
    2. `app/main.py:431-438` (`POST /api/auth/signup`): `str(body.get("...", ""))` -> creates account for user `"None"`.
  - Identified 1 input hygiene weakness in `app/main.py:484` (`/api/auth/google`): whitespace `idToken` accepted.
  - Identified 1 SSE formatting defect in `app/main.py:154` (`/api/stream`): `latest.get('title', '')` format string converts `None` to `"None"`.
  - Identified 6 latent null coercion / crash locations in auxiliary modules:
    - `app/providers/mock_driver.py:15` (`" ".join(m.get("content", "")...)` crashes on None with TypeError)
    - `app/providers/anthropic_driver.py:26-28` (`content = m.get("content", "")` crashes on None with TypeError)
    - `app/prompts/council_prompts.py:28, 88, 149, 180` (interpolates `None` as `"Policy: None"`)
    - `app/prompts/verdict_prompts.py:11, 39, 66, 98` (interpolates `None` as `"Story: None"`)
    - `app/simulation/keyword_analyzer.py:54` (`entry.get("message", "").lower()` crashes on None with AttributeError)
    - `app/personas/alliance_resolver.py:28-30` & `app/personas/roster_builder.py:17, 33-36` (nulls override defaults and produce `"State None"`)
  - Verified CLEAN: `/api/round/begin`, `/api/config`, `/api/run`, `KeyVault.put`, `SessionGuard.is_protected_path`.

## Key Decisions Made
- Formulated unified idiom recommendation: `str(d.get(k) or "").strip()` (null-coalescing before string casting).
- Prepared comprehensive report for worker and orchestrator.

## Artifact Index
- `DISPATCH.md` — Inbound instructions record
- `progress.md` — Task progress and heartbeat
- `BRIEFING.md` — Situational awareness state
- `handoff.md` — Final structured report
