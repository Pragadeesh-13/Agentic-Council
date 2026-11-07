# Project: Agentic Council — Repository Bug Resolution & Verification

## Architecture
- **Application Framework**: FastAPI async web application (`app/main.py`) running with Uvicorn.
- **Provider Layer (`app/providers/`)**: `BaseLlmDriver` interface with implementations: `OpenAiDriver`, `AnthropicDriver`, `GroqDriver`, `LmStudioDriver`, `MockDriver`. Factory: `create_driver`.
- **Authentication & Vault (`app/auth/`)**: `SessionGuard` middleware & session management, `KeyVault` encrypted local credential storage.
- **Simulation Engine (`app/simulation/`)**: `CouncilOrchestrator`, `RoundBarrier`, `CouncilState`, `Personas`, multi-round deliberation lifecycle.
- **Prompts Layer (`app/prompts/`)**: `council_prompts.py` containing prompt builders for Rounds 0–3 and summary extraction.
- **HTTP / SSE (`app/http/`)**: `SseManager` streaming Server-Sent Events to connected clients.
- **Frontend Layer (`public/`, `assets/`)**: Vanilla JavaScript (`app.js`, `login.js`), HTML (`index.html`, `login.html`), styles (`style.css`), SVG maps.
- **Test Infrastructure (`tests/`)**: Pytest test suite, mock fixtures, endpoint and unit tests.

## Code Layout
- `app/main.py`: Primary FastAPI application, route handlers, SSE dispatch, session configuration.
- `app/config.py`: Environment configuration and default settings.
- `app/auth/key_vault.py`: Encrypted slot storage for provider credentials and custom models.
- `app/auth/session.py`: Session guard, public path matching, user token resolution.
- `app/providers/`: LLM drivers (`anthropic_driver.py`, `mock_driver.py`, `openai_driver.py`, `base_driver.py`, `__init__.py`).
- `app/simulation/`: Multi-agent council orchestrator (`orchestrator.py`, `round_barrier.py`, `state.py`, `personas.py`).
- `app/prompts/`: Deliberation prompt generation (`council_prompts.py`).
- `public/`: Web frontend assets (`index.html`, `login.html`, `js/app.js`, `js/login.js`).
- `tests/`: Automated test suite (`test_api_endpoints.py`, `test_providers.py`, `test_e2e_scenarios.py`, etc.).
- `pytest.ini`: Pytest configuration.

## Feature Inventory
| # | Feature / Bug | Description | Milestone | Source |
|---|---------------|-------------|-----------|--------|
| 1 | BUG-01 | Provider Base URL Leak: `POST /api/config`, `POST /api/run`, `GET /api/models` leak previous provider's `baseUrl` when switching provider without `baseUrl` in body. Causes active `test_lmstudio_config_and_driver` failure. | M1 | Explorers 1, 2, 3 |
| 2 | BUG-02 | Provider Driver Crash: `create_driver("anthropic")` and `create_driver("mock")` fail unconditionally with `TypeError: BaseLlmDriver.__init__() got multiple values for keyword argument 'provider'`. | M1 | Explorer 1 |
| 3 | BUG-03 | Anthropic Driver Endpoint & Content Defect: ignores `options["baseUrl"]`, forms duplicate `/v1/v1/messages` 404 URL when baseUrl ends in `/v1`, and truncates content blocks in `complete()`. | M1 | Explorers 1, 2 |
| 4 | BUG-04 | KeyVault Null Strip Crash: `record.get("model", "").strip()` raises `AttributeError` when `model` or `apiKey` is `None` (JSON null). | M1 | Explorer 1 |
| 5 | BUG-05 | Disabled Barrier Crash: `CouncilOrchestrator.mark_round_begun` crashes with `AttributeError: 'NoneType' object` when `enable_barrier=False`. | M1 | Explorer 1 |
| 6 | BUG-06 | Prompt Template Syntax Flaw: `build_impact_prompt` in `app/prompts/council_prompts.py` uses `${title}\n${desc}` injecting literal `$` into LLM prompt. | M1 | Explorers 1, 2, 3 |
| 7 | BUG-07 | Login Response Missing `idToken`: `/api/auth/login` omits `idToken` in JSON body, breaking frontend `localStorage` persistence and subsequent `Authorization` headers. | M1 | Explorers 1, 2 |
| 8 | BUG-08 | Unhandled JSONDecodeError: POST endpoints (`/api/round/begin`, `/api/config`, `/api/auth/signup`, `/api/auth/login`, `/api/auth/google`) crash with HTTP 500 on malformed or non-dict bodies instead of 400 Bad Request. | M1 | Explorers 1, 2 |
| 9 | BUG-09 | Concurrency Race Condition: `next_policy` resets barrier waiters without cancelling active simulation tasks, causing concurrent running tasks on the same session. | M1 | Explorers 1, 2 |
| 10 | BUG-10 | Trailing Slash Auth Mismatch: `is_protected_path` lacks trailing slash normalization, causing public endpoints like `/api/health/` to be rejected with 401. | M1 | Explorers 1, 2 |
| 11 | BUG-11 | State Selection Duplication & Fallback: lack of state deduplication in moderator selection causes duplicate agent personas; fragile `"Tamil Nadu"` fallback causes crash if not in custom states. | M1 | Explorer 2 |
| 12 | BUG-12 | Missing Frontend DOM Status Element & SSE Property: missing `#status-connection` element in `index.html`; SSE `policy_summarizing` broadcasts `query` but frontend expects `policy`. | M1 | Explorer 2 |
| 13 | TEST-01 | Pytest Configuration: add `pytest.ini` with strict asyncio mode and testpaths configuration. | M2 | Explorer 3 |
| 14 | TEST-02 | Deprecation Warning: fix deprecated per-request cookie passing in `tests/test_api_endpoints.py:109`. | M2 | Explorer 3 |
| 15 | TEST-03 | Comprehensive E2E Test Suite (Tiers 1-4): opaque-box requirement-driven test cases covering all features and API contracts, publishing `TEST_READY.md`. | M2 | Explorers 1, 2, 3 |
| 16 | FINAL-01 | Final Verification & Adversarial Hardening (Tier 5): pass 100% of test suites and harden coverage with adversarial testing. | M3 | System Requirement |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Codebase Bug Resolution | Fix all 12 identified bugs (BUG-01 to BUG-12) across providers, auth, API routing, simulation orchestrator, prompts, and frontend. Ensure existing test suite passes 100%. | none | DONE |
| M2 | E2E Testing Track (Tiers 1-4) | Author comprehensive opaque-box E2E test suite in `tests/test_e2e_scenarios.py`, create `pytest.ini`, fix deprecation warnings, publish `TEST_READY.md`. | none | DONE |
| M3 | Final Verification & Hardening | Pass 100% of all existing and E2E tests (Tiers 1-4) + Tier 5 adversarial coverage hardening. | M1, M2 | DONE |

## Interface Contracts
### `app.providers.create_driver(provider: str, **options) -> BaseLlmDriver`
- `provider`: normalized string key in `PROVIDER_REGISTRY`
- All driver subclasses (`AnthropicDriver`, `MockDriver`, `OpenAiDriver`, `GroqDriver`, `LmStudioDriver`) must accept `provider: str` or accept `**options` without duplicate `provider` kwarg passed to `BaseLlmDriver.__init__`.

### `KeyVault.put(session_user: Optional[Dict[str, Any]], record: Dict[str, Any]) -> Dict[str, Any]`
- Safely handles `record.get("model")` and `record.get("apiKey")` being `None` or absent, coercing to empty string before stripping.

### `SessionGuard.is_protected_path(path: str) -> bool`
- Strips trailing slashes from `path` before checking `PUBLIC_API_PATHS`. Returns `False` for `/api/health`, `/api/health/`, `/api/auth/login/`, etc.

### `POST /api/config` & `POST /api/run` Base URL Contract
- If `baseUrl` is explicitly provided in body (non-empty string): use provided `baseUrl`.
- If `baseUrl` is omitted/empty and `provider` changed from active session provider: use `provider_base_url(provider)`.
- If `baseUrl` is omitted/empty and `provider` is unchanged: use active `sess_cfg.get("baseUrl") or provider_base_url(provider)`.
- Same logic applies to `GET /api/models` query parameter `baseUrl`.

### `POST /api/auth/login` Response Body
- Returns JSON: `{"ok": True, "user": user, "idToken": session_token}`
- Sets cookie: `__session`
