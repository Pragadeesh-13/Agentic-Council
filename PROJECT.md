# Agentic Council

## Architecture

- FastAPI and Uvicorn expose REST, session controls, history and SSE in `app/main.py`.
- `app/simulation/moderator_graph.py` implements the LangGraph moderator/tool loop and parallel council subgraphs with shared concurrency limits and native tool calls.
- `app/knowledge/` provides 10 structured state Markdown dossiers (`states/*.md`), section-aware chunking (`chunker.py`), persistent ChromaDB indexing (`build_index.py`), and hybrid embedding + lexical retrieval (`retriever.py`) wired into both delegates and the moderator.
- `app/simulation/orchestrator.py` owns run lifecycle, cancellation, public streaming and user approval gates. No timer drives debate progression.
- Provider drivers in `app/providers/` implement native OpenAI-compatible and Anthropic tools plus public token streams.
- `public/` contains the browser interface with live Session Moderator streaming, concurrent multi-state map highlighting, and Material UI RAG tool-call badges.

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
