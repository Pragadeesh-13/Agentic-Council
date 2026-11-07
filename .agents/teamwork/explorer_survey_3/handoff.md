# Handoff Report — Explorer 3 (Survey: Test Infrastructure & Suites)

## 1. Observation

### 1.1 Test Suite Execution and Verbatim Test Failure
Command executed:
`pytest -v`

Execution environment:
`platform win32 -- Python 3.14.7, pytest-9.1.1, pluggy-1.7.0`
`plugins: anyio-4.15.1, platformdirs-4.13.5, asyncio-1.4.0`
`asyncio: mode=Mode.STRICT, debug=False`

Results:
`collected 48 items`
`47 passed, 1 failed, 3 warnings in 0.94s`

Verbatim Failure Output:
```
================================== FAILURES ===================================
_______________________ test_lmstudio_config_and_driver _______________________

    def test_lmstudio_config_and_driver():
        # Configure LM Studio provider with a custom model name and no API key
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
            headers={"Authorization": "Bearer test_token"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["provider"] == "lmstudio"
        assert data["model"] == "qwen2.5-7b-instruct"
>       assert data["baseUrl"] == "http://localhost:1235/v1"
E       AssertionError: assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'
E         
E         - http://localhost:1235/v1
E         + https://openrouter.ai/api/v1

tests\test_api_endpoints.py:128: AssertionError
```

Running only the failing test in isolation (`pytest -v tests/test_api_endpoints.py::test_lmstudio_config_and_driver`) reproduces the exact same failure (`assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'`), confirming it is not state leakage from other tests, but a deterministic logical bug.

### 1.2 Deprecation Warnings Observed
During `pytest` runs, 3 warnings were emitted:
1. `C:\Users\tprag\AppData\Local\Programs\Python\Python314\Lib\site-packages\fastapi\testclient.py:1: StarletteDeprecationWarning: Using 'httpx' with 'starlette.testclient' is deprecated; install 'httpx2' instead.`
2. `C:\Users\tprag\AppData\Local\Programs\Python\Python314\Lib\site-packages\starlette\testclient.py:53: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.`
3. `tests/test_api_endpoints.py:109: DeprecationWarning: Setting per-request cookies=<...> is being deprecated, because the expected behaviour on cookie persistence is ambiguous. Set cookies directly on the client instance instead.`
   Line in `tests/test_api_endpoints.py:109`:
   `res_auth = fresh_client.get("/", cookies={"__session": "token_alice"}, follow_redirects=False)`

### 1.3 Test Infrastructure & Linter Configuration
- **Configuration Files**: No `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, or `.flake8` exist in the repository root.
- **Dependencies (`requirements.txt`)**:
  ```
  fastapi>=0.115,<1
  uvicorn[standard]>=0.30,<1
  pydantic>=2.7,<3
  python-dotenv>=1.0,<2
  httpx>=0.27,<1
  cryptography>=42,<47

  # Test dependencies
  pytest>=8,<9
  pytest-asyncio>=0.23,<1
  ```
- **Linters**: Attempted execution of `flake8`, `ruff`, `black`, and `mypy` via PowerShell resulted in command not found (`The term 'flake8' is not recognized...`). No linters or type checkers are installed in the Python environment or listed in `requirements.txt`.
- **Syntax / AST Validation**: Executed `python -m py_compile` across all `.py` files and parsed all ASTs via `ast.parse()`. All files parsed and compiled with zero syntax errors.
- **Submodule Imports**: Dynamically imported all 32 modules/submodules in `app` via `pkgutil.walk_packages` and `importlib.import_module()`. All imported cleanly.

### 1.4 Code Inspection: Bugs & Defects Revealed

#### Defect 1: Provider Base URL Inheritance Bug in `POST /api/config`
- **File**: `app/main.py`
- **Lines**: 327–337
- **Code**:
  ```python
  sess_cfg = await resolve_session_config(request)
  provider = str(body.get("provider") or sess_cfg["provider"]).strip().lower()
  if provider not in PROVIDER_REGISTRY:
      return JSONResponse(status_code=400, content={"ok": False, "error": f"Unsupported provider '{provider}'."})

  model = str(body.get("model") if body.get("model") is not None else sess_cfg["model"]).strip()
  api_key = str(body.get("apiKey") if body.get("apiKey") is not None else sess_cfg["apiKey"]).strip()
  base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
  if not base_url:
      base_url = provider_base_url(provider) or ""
  ```
- **Direct Observation**: When `body` switches provider to `"lmstudio"` without passing `"baseUrl"`, `body.get("baseUrl")` is `None`. It falls back to `sess_cfg.get("baseUrl", "")`, which holds the active provider's base URL (`"https://openrouter.ai/api/v1"`). Because `base_url` is non-empty, `if not base_url:` evaluates to `False`. The newly selected provider is persisted with OpenRouter's URL rather than LM Studio's default (`http://localhost:1235/v1`).

#### Defect 2: Identical Base URL Inheritance Bug in `POST /api/run` and `POST /api/next`
- **File**: `app/main.py`
- **Lines**: 240–245
- **Code**:
  ```python
  provider = str(body.get("provider") if body.get("provider") is not None else sess_cfg.get("provider", "")).strip().lower()
  api_key = str(body.get("apiKey") if body.get("apiKey") is not None else sess_cfg.get("apiKey", "")).strip()
  model = str(body.get("model") if body.get("model") is not None else sess_cfg.get("model", "")).strip()
  base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
  if not base_url:
      base_url = provider_base_url(provider) or ""
  ```
- **Direct Observation**: If a client runs a simulation specifying `{"provider": "lmstudio", "query": "..."}` without `baseUrl`, `base_url` inherits `sess_cfg.get("baseUrl")` (`openrouter`), directing LM Studio requests to OpenRouter.

#### Defect 3: Provider Base URL Shadowing in `GET /api/models`
- **File**: `app/main.py`
- **Lines**: 355–365
- **Code**:
  ```python
  @app.get("/api/models")
  async def get_models(request: Request, provider: Optional[str] = None):
      sess_cfg = await resolve_session_config(request)
      target_provider = (provider or sess_cfg["provider"]).strip().lower()

      if target_provider not in PROVIDER_REGISTRY:
          return JSONResponse(status_code=400, content={"ok": False, "error": f"Unsupported provider '{target_provider}'."})

      api_key = request.headers.get("x-api-key") or sess_cfg["apiKey"] or ""
      custom_base_url = request.query_params.get("baseUrl") or sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""
  ```
- **Direct Observation**: In line 363, `sess_cfg.get("baseUrl")` is always evaluated before `provider_base_url(target_provider)`. If a user requests `/api/models?provider=groq`, `custom_base_url` takes `sess_cfg.get("baseUrl")` (`openrouter`) instead of Groq's base URL (`https://api.groq.com/openai/v1`).

#### Defect 4: Corrupted Prompt Interpolation in `build_impact_prompt`
- **File**: `app/prompts/council_prompts.py`
- **Lines**: 41–47
- **Code**:
  ```python
  {
      "role": "user",
      "content": (
          f"Policy: ${title}\n${desc}\n\n"
          f"How does this policy specifically impact {state}'s economy?"
      ),
  }
  ```
- **Direct Observation**: Python f-string contains JavaScript template literal syntax `${title}` and `${desc}`. This evaluates to a literal leading `$` sign on the title and description (e.g. `Policy: $Clean Energy Mandate\n$Accelerating transition...`).

### 1.5 Test Suite Coverage & Inventory Gaps
Inventory of test files in `tests/`:
1. `tests/conftest.py` — sets `sys.path`
2. `tests/test_api_endpoints.py` (10 tests) — 1 failure (`test_lmstudio_config_and_driver`)
3. `tests/test_auth_vault.py` (4 tests) — all pass
4. `tests/test_json_extractor.py` (5 tests) — all pass
5. `tests/test_keyword_analyzer.py` (2 tests) — all pass
6. `tests/test_mock_simulation.py` (1 test) — passes
7. `tests/test_personas.py` (5 tests) — all pass
8. `tests/test_reasoning_streaming.py` (5 tests) — all pass
9. `tests/test_round_barrier.py` (3 tests) — all pass
10. `tests/test_sanitizer.py` (7 tests) — all pass
11. `tests/test_sse.py` (2 tests) — all pass
12. `tests/test_thought_buffer.py` (4 tests) — all pass

**Uncovered Endpoints in `app/main.py`**:
- `GET /api/auth/me` (handles authenticated user lookup and 401 unauthenticated response)
- `DELETE /api/auth/keys` (clears vault keys for active session user)
- `GET /api/policy` (fetches latest story or null)
- `POST /api/round/begin` (validates round input and unblocks RoundBarrier)
- `GET /logout` (clears cookie and redirects to `/login.html`)
- `POST /api/run` & `POST /api/next` (policy deliberation kickoff validation)

**Uncovered Submodules / Unit Functions**:
- `app/providers/anthropic_driver.py`: Completely untested (no unit test for `complete`, `stream`, `fetch_models`, `format_anthropic_payload`).
- `app/prompts/`: No unit tests for prompt builders (`build_impact_prompt`, `build_opening_prompt`, `build_rebuttal_prompt`, etc.).
- `OpenAiDriver.complete`: `test_reasoning_streaming.py` only tests the `stream` method; `complete` is untested.

---

## 2. Logic Chain

1. **Step 1 (Test Suite Execution)**: Executing `pytest -v` across all test suites in `tests/` resulted in 47 passing tests and 1 failure in `tests/test_api_endpoints.py:116-145` (`test_lmstudio_config_and_driver`).
2. **Step 2 (Tracing Failure)**: In `test_lmstudio_config_and_driver`, the test issues `POST /api/config` with payload `{"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""}` and asserts `data["baseUrl"] == "http://localhost:1235/v1"`.
3. **Step 3 (Root Cause Analysis)**: Looking at `app/main.py:334`, `base_url` is assigned `body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")`. When switching providers without passing `baseUrl`, `body.get("baseUrl")` is `None`, so `base_url` receives the active session's existing base URL (`https://openrouter.ai/api/v1`). Because this string is non-empty, the default fallback `if not base_url:` on line 335 never executes. Thus, the endpoint erroneously preserves the previous provider's base URL and stores it into `key_vault`.
4. **Step 4 (Pattern Identification in Endpoints)**: Searching for identical logic across `app/main.py` revealed the exact same flaw in `app/main.py:243` (`POST /api/run`) and a related bug in `app/main.py:363` (`GET /api/models`), where `sess_cfg.get("baseUrl")` shadows `provider_base_url(target_provider)`.
5. **Step 5 (Prompt Template Defect)**: Inspecting `app/prompts/council_prompts.py:44`, `f"Policy: ${title}\n${desc}\n\n"` was copied from JavaScript template string syntax. In Python f-strings, `${title}` does not interpolate the variable without the `$`; the `$` is treated as a character literal, injecting unnecessary `$` signs into the user prompt sent to LLMs.
6. **Step 6 (Test Infrastructure & Coverage Audit)**: Examining `requirements.txt` and repository files revealed the absence of standard test runner configs (`pyproject.toml` / `pytest.ini`) and linters. Mapping test files against application endpoints highlighted that 6 endpoints in `app/main.py` and the Anthropic provider driver lack test coverage.

---

## 3. Caveats

- **Network-dependent tests**: Drivers calling live hosted APIs (`OpenAiDriver` against OpenRouter/OpenAI, `AnthropicDriver` against Anthropic) require external network and valid API keys; they were tested with mock clients or mock driver subclasses.
- **Linters**: Because no linter tools (`flake8`, `ruff`, `mypy`) were installed in the execution environment, linter discovery was performed using Python standard library tools (`py_compile`, `ast`, and dynamic module imports).
- **Integrity Mode**: Integrity mode is `development` (read-only investigation). No source code was modified during this survey.

---

## 4. Conclusion

The test suite contains 48 tests across 11 test modules. One active test failure exists: `test_lmstudio_config_and_driver` in `tests/test_api_endpoints.py:128`.

The failure is caused by an incorrect provider `baseUrl` fallback in `app/main.py:334` where switching the LLM provider fails to adopt the new provider's default base URL. This same pattern exists in two other endpoints (`/api/run` and `/api/models`).

Additionally, a template interpolation defect exists in `app/prompts/council_prompts.py:44`, a test client deprecation warning exists in `tests/test_api_endpoints.py:109`, and key test gaps exist around several API endpoints (`/api/auth/me`, `/api/auth/keys`, `/api/policy`, `/api/round/begin`, `/logout`) and `app/providers/anthropic_driver.py`.

### Summary of Recommended Fixes

| Issue ID | File & Line | Problem Description | Recommended Fix Strategy |
|---|---|---|---|
| **BUG-01** | `app/main.py:334-337` | `POST /api/config` retains old provider's `baseUrl` when switching provider without `baseUrl` in body | In `post_config`: if `body.get("baseUrl") is not None`, use it; elif `body.get("provider") and provider != sess_cfg["provider"]`, default to `provider_base_url(provider) or ""`; else use `sess_cfg.get("baseUrl")`. Ensure fallback `if not base_url: base_url = provider_base_url(provider) or ""`. |
| **BUG-02** | `app/main.py:243-246` | `POST /api/run` retains old provider's `baseUrl` when switching provider in run payload | In `run_council_flow`: apply identical logic as BUG-01 so switching provider without `baseUrl` adopts `provider_base_url(provider)`. |
| **BUG-03** | `app/main.py:363` | `GET /api/models` uses `sess_cfg.get("baseUrl")` before `provider_base_url(target_provider)` | In `get_models`: if `baseUrl` is in query params, use it; elif `target_provider == sess_cfg["provider"]`, use `sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""`; else use `provider_base_url(target_provider) or ""`. |
| **BUG-04** | `app/prompts/council_prompts.py:44` | JavaScript template `${title}\n${desc}` in Python f-string prepends literal `$` | Change `f"Policy: ${title}\n${desc}\n\n"` to `f"Policy: {title}\n{desc}\n\n"`. |
| **WARN-01**| `tests/test_api_endpoints.py:109` | Per-request `cookies=` parameter in `fresh_client.get` triggers Starlette deprecation | Set cookies on client instance (`fresh_client.cookies.set("__session", "token_alice")`) before calling `get()`. |
| **GAP-01** | `tests/test_api_endpoints.py` | Missing test coverage for `/api/auth/me`, `/api/auth/keys`, `/api/policy`, `/api/round/begin`, `/logout` | Add unit tests in `test_api_endpoints.py` verifying status codes and payloads for authenticated and unauthenticated calls. |
| **GAP-02** | `tests/test_providers.py` (New) | Missing unit tests for `app/providers/anthropic_driver.py` | Add unit tests for `format_anthropic_payload`, `fetch_models`, `complete`, and streaming delta parsing. |
| **GAP-03** | `tests/test_prompts.py` (New) | Missing unit tests for prompt builders in `app/prompts/` | Add unit tests verifying prompt structures and confirming absence of literal `$` interpolation tokens. |
| **CFG-01** | `pytest.ini` (New) | Missing pytest configuration file | Add `pytest.ini` with `[pytest]`, `testpaths = tests`, `asyncio_mode = strict`. |

---

## 5. Verification Method

### 5.1 Test Failure Reproduction
Execute the full test suite or target the failing test directly:
```bash
pytest -v tests/test_api_endpoints.py::test_lmstudio_config_and_driver
```
**Expected Current Result**: FAILS at line 128 with `AssertionError: assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'`.

### 5.2 Verification After Applying Fixes
1. Run the entire test suite:
   ```bash
   pytest -v
   ```
   **Expected Result**: All 48 tests pass cleanly (100% pass rate).
2. Run newly added regression tests for BUG-01, BUG-02, BUG-03, BUG-04, and GAP-01:
   ```bash
   pytest -v tests/
   ```
   **Expected Result**: All existing and new regression tests pass without errors.
3. Validate warning suppression:
   ```bash
   pytest -W error::DeprecationWarning tests/test_api_endpoints.py::test_auth_required_redirect
   ```
   **Expected Result**: No deprecation warning raised when cookies are set on the client.

### 5.3 Invalidation Conditions
- If `POST /api/config` with `{"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""}` continues returning `baseUrl != "http://localhost:1235/v1"`, the fix is invalid.
- If an explicit `baseUrl` passed in `POST /api/config` (e.g. `{"provider": "lmstudio", "baseUrl": "http://192.168.1.50:1234/v1"}`) is overwritten by the default, the fix is invalid.
