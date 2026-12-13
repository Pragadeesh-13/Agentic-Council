# Agentic Council

## Architecture

- FastAPI and Uvicorn expose REST, session controls, history and SSE in `app/main.py`.
- `app/simulation/moderator_graph.py` implements the LangGraph moderator/tool loop and parallel council subgraphs. The moderator selects participants and assignments through native tool calls.
- `app/simulation/orchestrator.py` owns run lifecycle, cancellation, public streaming and user approval gates. No timer drives debate progression.
- Provider drivers in `app/providers/` implement native OpenAI-compatible and Anthropic tools plus public token streams.
- `public/` contains the browser interface; `public/js/evaluation.js` adds an opt-in visible recorder with `?evaluate=1`.

Latest completed evidence: `EVALUATION.md` and `evals/reviews/2026-12-10-five-pass/`. Maximum five passes was reached; all 30 live runs were browser-driven. Known remaining defects and strict factuality limitations are documented. Do not interpret the final workflow-weighted score as model correctness.

## Evaluation workflow

Live model debates always run in the integrated browser so the user can oversee metrics recording and approve each next phase. Use the evaluation panel to select a checked-in policy case, record a trial and export public events. `python -m evals.run browser-report --recordings ...` scores the exported records without making model requests.

`python -m evals.run offline --trials 3 --compare-serial` measures controlled failure handling and simulated-I/O scheduling with the real graph. Offline fixtures never count as evidence of model quality. Read `evals/README.md` for metric definitions, provenance and resume guidance.

The previous large tests directory was intentionally removed at the user's request. `tests/test_evaluation.py` is the small replacement for evaluator arithmetic and controlled behavioral checks. Do not restore or run the historical suite. Install optional check dependencies with `requirements-dev.txt`; runtime dependencies stay in `requirements.txt`.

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
