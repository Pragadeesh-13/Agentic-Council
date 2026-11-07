# BRIEFING — 2026-11-06T21:52:00Z

## Mission
Formulate exact, comprehensive implementation instructions and verification checks for Worker on BUG-05, BUG-09, BUG-11, BUG-12 in Simulation Orchestrator, Concurrency/Task management, and Frontend.

## 🔒 My Identity
- Archetype: explorer
- Roles: explorer, investigator, synthesizer
- Working directory: D:\Agentic-Council\.agents\teamwork\explorer_m1_3
- Original parent: 0b9e7da1-0dc6-4f45-928e-7d5a1c3d18ba
- Milestone: Milestone 1 (Codebase Bug Resolution)

## 🔒 Key Constraints
- Read-only investigation — do NOT implement
- Focus Scope: Simulation Orchestrator (app/simulation/orchestrator.py), Concurrency/Task management (app/main.py), Frontend (public/index.html, public/js/app.js)
- Target Bugs: BUG-05, BUG-09, BUG-11, BUG-12
- Output must be self-contained 5-component handoff report at D:\Agentic-Council\.agents\teamwork\explorer_m1_3\handoff.md

## Current Parent
- Conversation ID: 0b9e7da1-0dc6-4f45-928e-7d5a1c3d18ba
- Updated: 2026-11-06T21:13:17Z

## Investigation State
- **Explored paths**:
  - `app/simulation/orchestrator.py`
  - `app/simulation/round_barrier.py`
  - `app/simulation/session_registry.py`
  - `app/simulation/state.py`
  - `app/main.py`
  - `public/index.html`
  - `public/js/app.js`
  - `tests/test_mock_simulation.py`
  - `tests/test_round_barrier.py`
  - `tests/test_api_endpoints.py`
- **Key findings**:
  - BUG-05: `mark_round_begun` in `orchestrator.py:56-60` lacks a null check for `self.barrier`. Fix: check `if not self.barrier:`, normalize round number via `normalize_round_number`, and return `{"ok": True, "round": round_id}`.
  - BUG-09: `next_policy` resets barrier waiters and releases state lock without cancelling previous background task, leading to concurrent running simulations. Fix: track `current_task` in `SessionBundle`, cancel and await previous task before barrier reset in `main.py:275-278`, and cleanly handle `asyncio.CancelledError` in `run_council`.
  - BUG-11: `_select_panel` and `_select_rebuttal_panel` use list comprehensions that preserve duplicates from LLM. Fix: `list(dict.fromkeys(...))` deduplication with padding to requested panel sizes. `_select_reply_state` hardcodes `"Tamil Nadu"`. Fix: add dynamic fallback resolving `rebuttal_states[0]`, `fallback_states[0]`, or `config.council_states[0]`.
  - BUG-12: `#status-connection` is missing from `public/index.html:56-58`. Fix: insert `<span class="status-item" id="status-connection">connecting...</span>`. `app/main.py:283` broadcasts only `query` for `policy_summarizing`. Fix: broadcast `{"query": policy_query, "policy": policy_query}` and update frontend to `data.policy || data.query`.
- **Unexplored areas**: None within the assigned scope. All 4 target bugs investigated, diagnosed, and mapped to step-by-step instructions.

## Key Decisions Made
- All 4 bugs resolved with exact line numbers and drop-in code snippets documented in `handoff.md`.
- Comprehensive regression test suite authored in `handoff.md` (`tests/test_m1_explorer3_regression.py`) covering each bug independently.

## Artifact Index
- D:\Agentic-Council\.agents\teamwork\explorer_m1_3\DISPATCH.md — Dispatch instructions
- D:\Agentic-Council\.agents\teamwork\explorer_m1_3\progress.md — Liveness & progress tracker
- D:\Agentic-Council\.agents\teamwork\explorer_m1_3\handoff.md — Final handoff report
