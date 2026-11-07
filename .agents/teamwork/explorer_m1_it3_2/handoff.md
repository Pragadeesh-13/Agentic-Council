# Investigation Report: Codebase-Wide Null-Coercion Audit & Fix Strategy

**Agent Identity**: `explorer_m1_it3_2`  
**Working Directory**: `D:\Agentic-Council\.agents\teamwork\explorer_m1_it3_2`  
**Parent Agent**: `eb7a26a5-195a-4838-ad91-e5c6dc228c65`  
**Date**: 2026-11-07T14:57:00Z  
**Target Milestone**: Milestone 1 Iteration 3 Remediation  

---

## 1. Observation

### 1.1 Direct Reproduction of the Active Test Failure
- Running the challenger test suite reveals an assertion failure on boundary null inputs:
  ```powershell
  pytest -v tests/test_challenger_m1_g2_2.py -k "test_post_endpoints_explicit_null_field_validation"
  ```
  **Verbatim Output**:
  ```text
  FAILED tests/test_challenger_m1_g2_2.py::TestArea1MalformedAndBoundaryPayloads::test_post_endpoints_explicit_null_field_validation
  AssertionError: VULNERABILITY: /api/auth/login returned 200 for null username/password, logging in user 'None' with idToken 'token_None'
  assert 200 == 400
   +  where 200 = <Response [200 OK]>.status_code
  ```

### 1.2 Audit of Route Handlers in `app/main.py`

#### A. `/api/auth/login` (`app/main.py:456-460`) — [CRITICAL AUTH BYPASS]
- Current Code:
  ```python
  username = str(body.get("username", "")).strip()
  password = str(body.get("password", ""))

  if not username or not password:
      return JSONResponse(status_code=400, content={"ok": False, "error": "Username and password are required"})
  ```
- Empirical Verification:
  ```powershell
  python -c "from fastapi.testclient import TestClient; from app.main import app; from app.config import settings; settings.auth_mode = 'required'; c = TestClient(app); r = c.post('/api/auth/login', json={'username': None, 'password': None}); print('Login status:', r.status_code); print('Response:', r.json()); token = r.json().get('idToken'); r_prot = c.get('/api/config', headers={'Authorization': f'Bearer {token}'}); print('Protected endpoint status:', r_prot.status_code)"
  ```
- Verbatim Output:
  ```text
  Login status: 200
  Response: {'ok': True, 'user': {'id': 'user_None', 'username': 'None', 'fullName': 'None', 'email': 'None@council.local'}, 'idToken': 'token_None'}
  Protected endpoint status: 200
  ```
- Defect Mechanism: When JSON has `{"username": null, "password": null}`, `body.get("username", "")` evaluates to `None` because the key exists in the dictionary. `str(None)` converts `None` to the literal string `"None"`. Because `"None"` is non-empty, `if not username or not password:` is False. The handler registers session `token_None` for `user_None`, returns `200 OK`, and grants full authenticated access under `auth_mode == "required"`.

#### B. `/api/auth/signup` (`app/main.py:431-438`) — [CRITICAL BOUNDARY DEFECT]
- Current Code:
  ```python
  full_name = str(body.get("fullName", "")).strip()
  email = str(body.get("email", "")).strip()
  username = str(body.get("username", "")).strip()
  password = str(body.get("password", ""))
  confirm_password = str(body.get("confirmPassword", ""))

  if not all([full_name, email, username, password, confirm_password]):
      return JSONResponse(status_code=400, content={"ok": False, "error": "All fields are required"})
  ```
- Empirical Verification:
  ```powershell
  python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); r = c.post('/api/auth/signup', json={'fullName': None, 'email': None, 'username': None, 'password': 'password123', 'confirmPassword': 'password123'}); print('Signup status:', r.status_code); print('Response:', r.json())"
  ```
- Verbatim Output:
  ```text
  Signup status: 201
  Response: {'ok': True, 'message': 'Account created successfully'}
  ```
- Defect Mechanism: Explicit `null` values for `fullName`, `email`, and `username` evaluate to `str(None) -> "None"`. `all([...])` evaluates to `True`, creating an invalid account for user `"None"` and returning `201 Created` instead of `400 Bad Request`.

#### C. `/api/auth/google` (`app/main.py:484-493`) — [INPUT HYGIENE WEAKNESS]
- Current Code:
  ```python
  id_token = body.get("idToken")
  if not id_token:
      return JSONResponse(status_code=400, content={"ok": False, "error": "idToken is required"})

  email = str(body.get("email") or "user@gmail.com").strip()
  full_name = str(body.get("displayName") or "Google User").strip()
  uid = str(body.get("uid") or f"google_{int(time.time())}").strip()
  photo_url = str(body.get("photoURL") or body.get("photoUrl") or "").strip()
  ```
- Direct Observation: `email`, `displayName`, `uid`, and `photoURL` already use the correct `(body.get(...) or default)` idiom, which safely rejects `None`. However, `id_token` is checked only with `if not id_token:`. Sending whitespace `{"idToken": "   "}` returns `200 OK` and registers a session with token `"   "`. Hardening to `id_token = str(body.get("idToken") or "").strip()` ensures whitespace and `None` consistently return `400 Bad Request`.

#### D. `/api/round/begin` (`app/main.py:223-228`) — [CLEAN]
- Current Code:
  ```python
  round_num = body.get("round")
  session = get_active_session(request)
  result = session.orchestrator.mark_round_begun(round_num)
  if not result.get("ok"):
      return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid round number"})
  ```
- Observation: `session.orchestrator.mark_round_begun(None)` delegates to `normalize_round_number(None)` in `app/simulation/round_barrier.py:7`, which explicitly checks `if value is None:` and returns `None`. `mark_round_begun` returns `{"ok": False, "round": None}`, and the handler returns `HTTP 400 Bad Request`.

#### E. `/api/config` (`app/main.py:356-370`) — [CLEAN]
- Current Code:
  ```python
  sess_cfg = await resolve_session_config(request)
  provider = str(body.get("provider") or sess_cfg["provider"]).strip().lower()
  model = str(body.get("model") if body.get("model") is not None else sess_cfg["model"]).strip()
  api_key = str(body.get("apiKey") if body.get("apiKey") is not None else sess_cfg["apiKey"]).strip()
  body_base_url = body.get("baseUrl")
  if body_base_url is not None and str(body_base_url).strip():
      base_url = str(body_base_url).strip()
  ...
  ```
- Observation: When keys are `None`, `provider` falls back via `or` to `sess_cfg["provider"]`, `model` and `api_key` fall back via `is not None` to `sess_cfg`, and `body_base_url` falls back to provider default. Empirical execution with all-null payload `{"provider": None, "model": None, "apiKey": None, "baseUrl": None}` returns `HTTP 200 OK` preserving valid session defaults.

#### F. `/api/run` and `/api/next` (`app/main.py:261-269`) — [CLEAN]
- Current Code:
  ```python
  policy_query = (body.get("query") if isinstance(body, dict) and body.get("query") is not None else query) or ""
  policy_query = str(policy_query).strip()
  if not policy_query:
      return JSONResponse(status_code=400, content={"ok": False, "error": "Policy details have not been entered."})
  ```
- Observation: When `{"query": None}` is sent, `body.get("query") is not None` evaluates to `False`, `policy_query` evaluates to `""`, and the handler correctly returns `HTTP 400 Bad Request`.

#### G. `/api/stream` (`app/main.py:154`) — [FORMAT DEFECT]
- Current Code:
  ```python
  latest = session.orchestrator.get_latest_story()
  if latest:
      await q.put(f"event: topic\ndata: {{\"title\": \"{latest.get('title', '')}\"}}\n\n")
  ```
- Observation: If `latest` story has `{"title": None}`, `latest.get('title', '')` returns `None`, producing SSE event `data: {"title": "None"}` instead of `""`. Fix: `latest.get('title') or ''`.

---

### 1.3 Audit of Auxiliary Modules Across `app/`

| Module & File | Line(s) | Current Problematic Pattern | Impact of Explicit JSON `null` |
|---|---|---|---|
| `app/providers/mock_driver.py` | 15 | `prompt_text = " ".join(m.get("content", "") for m in messages).lower()` | If `m` contains `{"content": None}`, `m.get("content", "")` returns `None`. `" ".join([None])` raises `TypeError: sequence item 0: expected str instance, NoneType found`. |
| `app/providers/anthropic_driver.py` | 26–28 | `content = m.get("content", "")`<br>`if role == "system": system_prompt += ... + content` | If `m` contains `{"content": None}`, `content` is `None`. String concatenation `system_prompt + content` raises `TypeError: can only concatenate str (not "NoneType") to str`. |
| `app/prompts/council_prompts.py` | 28, 88, 149, 180 | `title = story.get("title", "") if story else ""` | If `story` has `{"title": None}`, `title` is `None`. When interpolated in f-string `f"Policy: {title}\n..."`, it emits literal string `"Policy: None"`. |
| `app/prompts/verdict_prompts.py` | 11, 39, 66, 98 | `title = story.get("title", "Policy Debate") if isinstance(story, dict) else str(story or "Policy Debate")`<br>`title = story.get("title", "") if isinstance(story, dict) else str(story or "")` | If `story` has `{"title": None}`, `story.get("title", ...)` returns `None`. In f-strings, emits `"Story: None"`. |
| `app/simulation/keyword_analyzer.py` | 54 | `msg = entry.get("message", "").lower()` | If `entry` has `{"message": None}`, `entry.get("message", "")` returns `None`. `.lower()` raises `AttributeError: 'NoneType' object has no attribute 'lower'`. |
| `app/personas/alliance_resolver.py` | 28–30 | `st = agent.get("state", "")`<br>`party = agent.get("party", "")`<br>`allies = [other.get("state", "") ... if other.get("party") == party ...]` | If `state` or `party` is `None`, `st` and `party` evaluate to `None`, matching `None == None` and returning `allies = [None]`. |
| `app/personas/roster_builder.py` | 17, 33–36 | `suffix = opts.get("nameSuffix", "Council")`<br>`"party": merged.get("party", "Independent")` | If `opts` or `merged` has `None`, `None` overrides the default, producing `"Tamil Nadu None"` in `f"{state} {suffix}"`. |

#### Modules Audited and Confirmed CLEAN:
- `app/auth/key_vault.py`: Lines 47–50 already adhere to `str(rec.get(...) or "").strip()`.
- `app/auth/session.py`: `is_protected_path` uses `(path or "").rstrip("/")`; `authenticate` uses default-deny dictionary lookup.
- `app/auth/crypto.py`: `mask_secret` validates `not value or not isinstance(value, str)`.
- `app/simulation/state.py`: Thread-safe, no string coercion.
- `app/simulation/round_barrier.py`: `normalize_round_number` explicitly handles `None`.
- `app/simulation/session_registry.py`: `SessionRegistry.resolve` safely uses `str(session_user.get("id") or ... or DEFAULT_SESSION_ID)`.

---

## 2. Logic Chain

1. **Root Cause**: Python's `dict.get(key, default)` returns `default` **only if** `key` is absent. If the JSON payload contains `"key": null`, Python parses this into `{"key": None}`. Thus, `dict.get("key", "")` evaluates to `None`, NOT `""`.
2. **String Coercion Pitfall**: Wrapping `dict.get(key, "")` in `str(...)` converts `None` to the 4-character truthy string `"None"`.
3. **Flawed Guard Condition**:
   - In `/api/auth/login`, `if not username or not password:` expects empty strings `""` for missing fields. Because `username` and `password` become `"None"`, the condition evaluates to `False`.
   - The endpoint creates a session token for user `None`, bypassing authentication in `required` mode.
4. **Unified Remediation Principle**:
   - The codebase has already established the correct idiom in `app/auth/key_vault.py:47-50`:
     ```python
     str(rec.get(key) or "").strip()
     ```
   - In Python, `(dict.get(key) or "")` evaluates `None or ""` to `""`, and `"" or ""` to `""`.
   - Converting the result via `str(...)` guarantees that `None`, absent keys, empty strings, and whitespace consistently evaluate to empty string `""` after `.strip()`.

---

## 3. Caveats

- **Scope Delimitation**: This is a read-only investigation. No source files were modified. Implementation must be performed by the designated worker.
- **Dependency Warnings**: 2 pytest warnings originate from third-party libraries (`starlette.testclient` deprecation of `httpx` and `anyio.abc.BlockingPortal`). They are not caused by application code and do not affect test verdicts.

---

## 4. Conclusion & Unified Fix Strategy

### 4.1 Summary of Affected Files and Lines

| Priority | File Path | Line Range | Target Variables | Proposed Remediation |
|---|---|---|---|---|
| **P0 (Critical)** | `app/main.py` | 456–457 | `username`, `password` | `username = str(body.get("username") or "").strip()`<br>`password = str(body.get("password") or "")` |
| **P0 (Critical)** | `app/main.py` | 431–435 | `full_name`, `email`, `username`, `password`, `confirm_password` | `full_name = str(body.get("fullName") or "").strip()`<br>`email = str(body.get("email") or "").strip()`<br>`username = str(body.get("username") or "").strip()`<br>`password = str(body.get("password") or "")`<br>`confirm_password = str(body.get("confirmPassword") or "")` |
| **P1 (Hardening)** | `app/main.py` | 484 | `id_token` | `id_token = str(body.get("idToken") or "").strip()` |
| **P1 (Hygiene)** | `app/main.py` | 154 | SSE title frame | `latest.get('title') or ''` |
| **P2 (Robustness)** | `app/providers/mock_driver.py` | 15 | `prompt_text` | `prompt_text = " ".join(m.get("content") or "" for m in messages).lower()` |
| **P2 (Robustness)** | `app/providers/anthropic_driver.py` | 26 | `content` | `content = m.get("content") or ""` |
| **P2 (Robustness)** | `app/prompts/council_prompts.py` | 28, 88, 149, 180 | `title` | `title = (story.get("title") or "") if story else ""` |
| **P2 (Robustness)** | `app/prompts/verdict_prompts.py` | 11, 39, 66, 98 | `title` | `title = (story.get("title") or "Policy Debate") if isinstance(story, dict) else str(story or "Policy Debate")`<br>`title = (story.get("title") or "") if isinstance(story, dict) else str(story or "")` |
| **P2 (Robustness)** | `app/simulation/keyword_analyzer.py` | 54 | `msg` | `msg = (entry.get("message") or "").lower()` |
| **P2 (Robustness)** | `app/personas/alliance_resolver.py` | 28–30 | `st`, `party`, `allies` | `st = agent.get("state") or ""` / `party = agent.get("party") or ""` |
| **P2 (Robustness)** | `app/personas/roster_builder.py` | 17, 33–36 | `suffix`, persona traits | `opts.get("nameSuffix") or "Council"` / `merged.get(...) or default` |

---

## 5. Verification Method

To verify the fixes post-remediation:

1. **Verify `/api/auth/login` Null Rejection via CLI**:
   ```powershell
   python -c "from fastapi.testclient import TestClient; from app.main import app; from app.config import settings; settings.auth_mode = 'required'; c = TestClient(app); r = c.post('/api/auth/login', json={'username': None, 'password': None}); print('Login status:', r.status_code); assert r.status_code == 400; print('PASS')"
   ```
   *Expected Post-Fix Output*: `Login status: 400`, `PASS`.

2. **Verify `/api/auth/signup` Null Rejection via CLI**:
   ```powershell
   python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); r = c.post('/api/auth/signup', json={'fullName': None, 'email': None, 'username': None, 'password': 'password123', 'confirmPassword': 'password123'}); print('Signup status:', r.status_code); assert r.status_code == 400; print('PASS')"
   ```
   *Expected Post-Fix Output*: `Signup status: 400`, `PASS`.

3. **Execute Adversarial Pytest Suite**:
   ```powershell
   pytest -v tests/test_challenger_m1_g2_2.py
   ```
   *Expected Post-Fix Output*: 34 passed in ~1.7s.

4. **Execute Full Repository Test Suite**:
   ```powershell
   pytest -v
   ```
   *Expected Post-Fix Output*: 412 passed in ~21s (100% pass rate).

### Invalidation Conditions
- `/api/auth/login` returning HTTP 200 for `{"username": null, "password": null}`.
- `/api/auth/signup` returning HTTP 201 for null fields.
- Any test failures in `pytest -v`.
