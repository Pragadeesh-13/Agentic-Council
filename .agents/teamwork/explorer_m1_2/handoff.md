# Explorer M1-2 Investigation & Implementation Blueprint Report

**Author:** Explorer M1-2  
**Target:** Parent Orchestrator (`0b9e7da1-0dc6-4f45-928e-7d5a1c3d18ba`) / Worker M1-2  
**Scope:** API Routing (`app/main.py`) & Prompt Templates (`app/prompts/council_prompts.py`)  
**Target Bugs:** BUG-01, BUG-06, BUG-07, BUG-08  
**Report Date:** 2026-11-06T21:20:00Z  

---

## 1. Observation

Direct code inspections, runtime executions, and test outputs were gathered to establish the exact defects across `app/main.py` and `app/prompts/council_prompts.py`:

### Observation 1.1: Active Pytest Failure in `test_lmstudio_config_and_driver` (BUG-01)
Executing `pytest -v tests/test_api_endpoints.py::test_lmstudio_config_and_driver` fails deterministically:
```text
FAILED tests/test_api_endpoints.py::test_lmstudio_config_and_driver - AssertionError: assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'
  - http://localhost:1235/v1
  + https://openrouter.ai/api/v1
tests/test_api_endpoints.py:129: AssertionError
```
Inspecting `app/main.py:327-337` (`post_config`):
```python
327:     sess_cfg = await resolve_session_config(request)
328:     provider = str(body.get("provider") or sess_cfg["provider"]).strip().lower()
...
334:     base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
335:     if not base_url:
336:         base_url = provider_base_url(provider) or ""
```
When `body = {"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""}`, `body.get("baseUrl")` is `None`. Line 334 sets `base_url` to `sess_cfg.get("baseUrl", "")` (`"https://openrouter.ai/api/v1"`). Line 335 evaluates to `False`, so the active provider's base URL is leaked to the newly configured provider and saved into `key_vault`.

The identical pattern appears in `app/main.py:243-245` (`next_policy`):
```python
243:     base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
244:     if not base_url:
245:         base_url = provider_base_url(provider) or ""
```
And in `app/main.py:363` (`get_models`):
```python
363:     custom_base_url = request.query_params.get("baseUrl") or sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""
```
In `get_models`, when querying `/api/models?provider=groq`, `sess_cfg.get("baseUrl")` evaluates first and injects `"https://openrouter.ai/api/v1"` into the Groq driver, querying OpenRouter instead of Groq (`https://api.groq.com/openai/v1`).
Additionally, `next_policy` at line 223 is bound only to `@app.post("/api/next")`; callers or specifications requesting `@app.post("/api/run")` encounter an unmapped route.

### Observation 1.2: Stray Dollar Signs in Prompt Template (BUG-06)
Inspecting `app/prompts/council_prompts.py:41-48`:
```python
41:         {
42:             "role": "user",
43:             "content": (
44:                 f"Policy: ${title}\n${desc}\n\n"
45:                 f"How does this policy specifically impact {state}'s economy?"
46:             ),
47:         },
```
Running:
```bash
python -c "from app.prompts.council_prompts import build_impact_prompt; msgs, _ = build_impact_prompt({'state': 'Gujarat', 'party': 'BJP', 'focus': 'Industry'}, {'title': 'EV Subsidies', 'description': 'Tax credits for EVs.'}); print(msgs[1]['content'])"
```
Produces:
```text
Policy: $EV Subsidies
$Tax credits for EVs.

How does this policy specifically impact Gujarat's economy?
```
The output embeds literal leading `$` characters before `{title}` and `{desc}` due to JavaScript template literal syntax (`${title}`) ported into a Python f-string.

### Observation 1.3: Login Response Omits `idToken` (BUG-07)
Inspecting `app/main.py:402-423`:
```python
418:     session_token = f"token_{username}"
419:     guard.register_session(session_token, user)
420:     response = JSONResponse(status_code=200, content={"ok": True, "user": user})
421:     response.set_cookie(key="__session", value=session_token, path="/", max_age=43200, samesite="lax")
422:     return response
```
Running:
```bash
python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); r = c.post('/api/auth/login', json={'username': 'alice', 'password': 'secretpassword'}); print(r.json())"
```
Outputs:
```text
{'ok': True, 'user': {'id': 'user_alice', 'username': 'alice', 'fullName': 'Alice', 'email': 'alice@council.local'}}
```
Notice `'idToken'` is omitted.
In contrast:
1. `app/main.py:447` (`/api/auth/google`) returns `content={"ok": True, "user": user, "idToken": id_token}`.
2. `public/js/login.js:60-62` requires `payload?.idToken` to persist the token into `localStorage.setItem("agenticCouncilIdToken", payload.idToken)`.
3. `public/js/app.js:11-14` uses `localStorage.getItem("agenticCouncilIdToken")` for `Authorization: Bearer <token>` in all client requests.
4. `PROJECT.md` lines 69-71 specifies contract: `POST /api/auth/login` returns `{"ok": True, "user": user, "idToken": session_token}`.

### Observation 1.4: Unhandled `JSONDecodeError` & Non-Dict Payloads Across POST Endpoints (BUG-08)
Running a harness against all 5 POST endpoints with invalid JSON string (`content="not-json"`) and non-dict JSON (`json=[1, 2, 3]`):
```bash
python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app)
headers = {'Authorization': 'Bearer test_token', 'Content-Type': 'application/json'}
for ep in ['/api/round/begin', '/api/config', '/api/auth/signup', '/api/auth/login', '/api/auth/google']:
    try:
        r = c.post(ep, content='not-json', headers=headers)
        print(ep, 'not-json status:', r.status_code)
    except Exception as e:
        print(ep, 'not-json CRASHED:', type(e).__name__)
    try:
        r = c.post(ep, json=[1, 2], headers=headers)
        print(ep, 'non-dict status:', r.status_code)
    except Exception as e:
        print(ep, 'non-dict CRASHED:', type(e).__name__)
"
```
Output:
```text
/api/round/begin not-json CRASHED: JSONDecodeError
/api/round/begin non-dict CRASHED: AttributeError
/api/config not-json CRASHED: JSONDecodeError
/api/config non-dict status: 400
/api/auth/signup not-json CRASHED: JSONDecodeError
/api/auth/signup non-dict CRASHED: AttributeError
/api/auth/login not-json CRASHED: JSONDecodeError
/api/auth/login non-dict CRASHED: AttributeError
/api/auth/google not-json CRASHED: JSONDecodeError
/api/auth/google non-dict CRASHED: AttributeError
```
Every endpoint crashes with `json.decoder.JSONDecodeError` (HTTP 500) when given non-JSON text. Furthermore, `/api/round/begin`, `/api/auth/signup`, `/api/auth/login`, and `/api/auth/google` crash with `AttributeError` (HTTP 500) when given a non-dictionary JSON payload (`[1, 2]`) because they execute `body.get(...)` without checking `isinstance(body, dict)`.
In `/api/next` (line 228), `body = await request.json()` is in a bare `try/except`, but if a caller sends `json=[1, 2]`, `body` becomes a list, which crashes downstream calls to `body.get(...)`.

---

## 2. Logic Chain

### 2.1 Logic Chain for BUG-01: Provider Base URL Leakage and Resolution
1. **Observation 1.1** establishes that `post_config`, `next_policy`, and `get_models` retain `sess_cfg.get("baseUrl")` whenever `baseUrl` is absent from the incoming payload or query params.
2. In `post_config`, line 334 defaults `base_url` to `sess_cfg.get("baseUrl", "")`. When switching providers (e.g. `openrouter` -> `lmstudio`), `sess_cfg.get("baseUrl", "")` contains `"https://openrouter.ai/api/v1"`.
3. Because `"https://openrouter.ai/api/v1"` is truthy, line 335 (`if not base_url:`) never triggers, preventing the new provider default (`provider_base_url("lmstudio")` -> `http://localhost:1235/v1`) from being assigned.
4. In `get_models`, line 363 checks `sess_cfg.get("baseUrl")` before `provider_base_url(target_provider)`, polluting model discovery for any secondary provider.
5. In `next_policy`, line 243 inherits the same base URL leakage, and line 223 omits `@app.post("/api/run")` as an endpoint alias.
6. The contract defined in `PROJECT.md:63-68` dictates:
   - Explicit non-empty `baseUrl`: use provided URL.
   - Omitted/empty `baseUrl` and provider changed: use `provider_base_url(provider)`.
   - Omitted/empty `baseUrl` and provider unchanged: use `sess_cfg.get("baseUrl") or provider_base_url(provider)`.
   - Same contract applies to `GET /api/models` query parameters.

### 2.2 Logic Chain for BUG-06: Prompt Template Interpolation Syntax
1. **Observation 1.2** proves that `build_impact_prompt` produces `"Policy: $Title\n$Description"`.
2. In Python f-strings, `${expr}` evaluates `{expr}` and prepends a literal `$` sign.
3. This is an artifact of copying JavaScript template literals (`${title}`) into Python code.
4. Correcting line 44 from `f"Policy: ${title}\n${desc}\n\n"` to `f"Policy: {title}\n{desc}\n\n"` eliminates the literal `$` and restores pristine prompt formatting.

### 2.3 Logic Chain for BUG-07: Login Response Body `idToken` Contract
1. **Observation 1.3** confirms that `POST /api/auth/login` sets the `__session` cookie but omits `idToken` from its JSON body (`content={"ok": True, "user": user}`).
2. `public/js/login.js:60` expects `payload?.idToken` to store the token in `localStorage`.
3. `public/js/app.js:12` reads `localStorage.getItem("agenticCouncilIdToken")` to construct `Authorization: Bearer <token>` headers and connect to `/api/stream?token=...`.
4. Because `idToken` is omitted in password login, `localStorage` remains empty, stripping the `Authorization` header from all subsequent frontend API requests.
5. Adding `"idToken": session_token` to `content` in line 420 satisfies the contract in `PROJECT.md:69-71` and restores frontend authentication persistence.

### 2.4 Logic Chain for BUG-08: POST Endpoints Robust JSON Validation
1. **Observation 1.4** demonstrates that unhandled `JSONDecodeError` and `AttributeError` trigger HTTP 500 server crashes across 5 POST endpoints when clients send malformed bodies or non-dict JSON.
2. Standard REST API semantics dictate returning HTTP 400 Bad Request for unparseable or type-mismatched client input.
3. Wrapping `body = await request.json()` in `try ... except Exception:` and verifying `isinstance(body, dict)` across all 5 endpoints ensures resilient error handling, returning HTTP 400 with a descriptive error message instead of an uncaught 500.

---

## 3. Caveats

- **Scope Boundary**: Investigation was strictly read-only. No changes were made directly to `app/main.py` or `app/prompts/council_prompts.py`.
- **Other Main.py Bugs**: `app/main.py` contains other bugs investigated by other explorers:
  - BUG-09 (`next_policy` barrier reset concurrency race condition).
  - BUG-10 (trailing slash on `PUBLIC_API_PATHS` in `app/auth/session.py`).
  - Worker M1-2 should coordinate edits to `app/main.py` cleanly without clobbering fixes from peer workers.
- **Linter Environment**: No external linters (`flake8`, `ruff`) are installed in the workspace Python environment; validation relies on `pytest` and Python compilation (`py_compile`).

---

## 4. Conclusion & Implementation Instructions for Worker

All four bugs are fully diagnosed and isolated. Worker M1-2 should execute the following exact code changes and add the regression test suite.

### 4.1 Implementation Changes for BUG-01 (`app/main.py`)

#### Change 1.1: Route Alias in `next_policy` (`app/main.py:223`)
Add `@app.post("/api/run")` decorator above `next_policy`:
```python
# Before (Line 223):
@app.post("/api/next")
async def next_policy(request: Request, query: str = ""):

# After:
@app.post("/api/next")
@app.post("/api/run")
async def next_policy(request: Request, query: str = ""):
```

#### Change 1.2: Base URL Resolution in `next_policy` (`app/main.py:243-245`)
Replace lines 243-245:
```python
# Before (Lines 243-245):
    base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
    if not base_url:
        base_url = provider_base_url(provider) or ""

# After:
    body_base_url = body.get("baseUrl") if isinstance(body, dict) else None
    if body_base_url is not None and str(body_base_url).strip():
        base_url = str(body_base_url).strip()
    elif provider != sess_cfg.get("provider", ""):
        base_url = provider_base_url(provider) or ""
    else:
        base_url = sess_cfg.get("baseUrl") or provider_base_url(provider) or ""
```

#### Change 1.3: Base URL Resolution in `post_config` (`app/main.py:334-337`)
Replace lines 334-337:
```python
# Before (Lines 334-337):
    base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
    if not base_url:
        base_url = provider_base_url(provider) or ""

# After:
    body_base_url = body.get("baseUrl")
    if body_base_url is not None and str(body_base_url).strip():
        base_url = str(body_base_url).strip()
    elif provider != sess_cfg["provider"]:
        base_url = provider_base_url(provider) or ""
    else:
        base_url = sess_cfg.get("baseUrl") or provider_base_url(provider) or ""
```

#### Change 1.4: Base URL Resolution in `get_models` (`app/main.py:363`)
Replace line 363:
```python
# Before (Line 363):
    custom_base_url = request.query_params.get("baseUrl") or sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""

# After:
    query_base_url = request.query_params.get("baseUrl")
    if query_base_url and query_base_url.strip():
        custom_base_url = query_base_url.strip()
    elif target_provider != sess_cfg["provider"]:
        custom_base_url = provider_base_url(target_provider) or ""
    else:
        custom_base_url = sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""
```

---

### 4.2 Implementation Changes for BUG-06 (`app/prompts/council_prompts.py`)

#### Change 2.1: Fix String Interpolation in `build_impact_prompt` (`app/prompts/council_prompts.py:44`)
Replace line 44:
```python
# Before (Line 44):
                f"Policy: ${title}\n${desc}\n\n"

# After:
                f"Policy: {title}\n{desc}\n\n"
```

---

### 4.3 Implementation Changes for BUG-07 (`app/main.py`)

#### Change 3.1: Add `idToken` to `/api/auth/login` Response Body (`app/main.py:420`)
Replace line 420:
```python
# Before (Line 420):
    response = JSONResponse(status_code=200, content={"ok": True, "user": user})

# After:
    response = JSONResponse(status_code=200, content={"ok": True, "user": user, "idToken": session_token})
```

---

### 4.4 Implementation Changes for BUG-08 (`app/main.py`)

#### Change 4.1: Safe JSON Parsing in `/api/round/begin` (`app/main.py:213-216`)
Replace lines 214-215:
```python
# Before (Lines 214-215):
    body = await request.json()
    round_num = body.get("round")

# After:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    round_num = body.get("round")
```

#### Change 4.2: Safe Dict Guard in `/api/next` (`app/main.py:228-233`)
Ensure `body` defaults to a `dict` if non-dict JSON is passed:
```python
# Before (Lines 228-233):
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass

# After:
    body = {}
    try:
        data = await request.json()
        if isinstance(data, dict):
            body = data
    except Exception:
        pass
```

#### Change 4.3: Safe JSON Parsing in `/api/config` (`app/main.py:320-323`)
Wrap `request.json()` in try/except:
```python
# Before (Lines 320-323):
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})

# After:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
```

#### Change 4.4: Safe JSON Parsing in `/api/auth/signup` (`app/main.py:384-386`)
Replace line 385:
```python
# Before (Line 385):
    body = await request.json()
    full_name = str(body.get("fullName", "")).strip()

# After:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    full_name = str(body.get("fullName", "")).strip()
```

#### Change 4.5: Safe JSON Parsing in `/api/auth/login` (`app/main.py:403-406`)
Replace line 404:
```python
# Before (Line 404):
    body = await request.json()
    username = str(body.get("username", "")).strip()

# After:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    username = str(body.get("username", "")).strip()
```

#### Change 4.6: Safe JSON Parsing in `/api/auth/google` (`app/main.py:426-429`)
Replace line 427:
```python
# Before (Line 427):
    body = await request.json()
    id_token = body.get("idToken")

# After:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    id_token = body.get("idToken")
```

---

## 5. Verification Method

### 5.1 Project Test Suite Verification
Run the standard test command:
```powershell
pytest
```
- **Prior Status**: 47 passed, 1 failed (`test_lmstudio_config_and_driver`).
- **Post-Fix Success Condition**: 48 passed, 0 failed (100% pass rate).

### 5.2 Standalone Target Verification Commands

#### 1. Verify BUG-01 (Provider Base URL Fallback)
```powershell
pytest tests/test_api_endpoints.py -k test_lmstudio_config_and_driver
```
*Expected*: Passes with exit code 0.

#### 2. Verify BUG-06 (Prompt Template Syntax)
```powershell
python -c "from app.prompts.council_prompts import build_impact_prompt; msgs, _ = build_impact_prompt({'state': 'Gujarat', 'party': 'BJP', 'focus': 'Industry'}, {'title': 'Clean Energy', 'description': 'Solar power incentives.'}); text = msgs[1]['content']; assert not text.startswith('Policy: $'), f'Stray dollar found: {text[:20]}'; assert 'Policy: Clean Energy\nSolar power' in text; print('BUG-06 Verified!')"
```
*Expected*: Prints `BUG-06 Verified!`.

#### 3. Verify BUG-07 (Login `idToken`)
```powershell
python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); r = c.post('/api/auth/login', json={'username': 'alice', 'password': 'secretpassword'}); assert r.status_code == 200; data = r.json(); assert data.get('idToken') == 'token_alice', f'Missing or invalid idToken: {data}'; print('BUG-07 Verified!')"
```
*Expected*: Prints `BUG-07 Verified!`.

#### 4. Verify BUG-08 (Malformed & Non-Dict JSON across 5 POST Endpoints)
```powershell
python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); headers = {'Authorization': 'Bearer test_token', 'Content-Type': 'application/json'}; endpoints = ['/api/round/begin', '/api/config', '/api/auth/signup', '/api/auth/login', '/api/auth/google']; [assert (c.post(ep, content='not-json', headers=headers).status_code == 400 and c.post(ep, json=[1, 2], headers=headers).status_code == 400) for ep in endpoints]; print('BUG-08 All 5 Endpoints Verified!')"
```
*Expected*: Prints `BUG-08 All 5 Endpoints Verified!`.

---

### 5.3 Dedicated Regression Tests to Add

Worker should append these dedicated regression tests to `tests/test_api_endpoints.py` (or a dedicated regression test file `tests/test_routing_and_prompts_regression.py`):

```python
def test_regression_bug01_base_url_resolution_and_run_alias():
    # 1. Switching provider without baseUrl adopts new provider's default
    res = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res.status_code == 200
    assert res.json()["baseUrl"] == "http://localhost:1235/v1"

    # 2. Updating config without changing provider retains configured baseUrl
    res2 = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-14b-instruct", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res2.status_code == 200
    assert res2.json()["baseUrl"] == "http://localhost:1235/v1"

    # 3. Providing explicit custom baseUrl uses the custom baseUrl
    res3 = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": "", "baseUrl": "http://192.168.1.100:1234/v1"},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res3.status_code == 200
    assert res3.json()["baseUrl"] == "http://192.168.1.100:1234/v1"

    # 4. GET /api/models with provider param adopts target provider's default baseUrl
    res_models = client.get("/api/models?provider=groq", headers={"Authorization": "Bearer test_token"})
    assert res_models.status_code == 200
    assert res_models.json()["ok"] is True

    # 5. POST /api/run alias functions identically to /api/next
    res_run = client.post(
        "/api/run",
        json={"query": "National AI Initiative", "provider": "mock", "model": "mock-model", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res_run.status_code == 200
    assert res_run.json()["started"] is True


def test_regression_bug06_prompt_template_syntax():
    from app.prompts.council_prompts import build_impact_prompt
    agent = {"state": "Maharashtra", "party": "Shiv Sena", "focus": "Commerce"}
    story = {"title": "Ports Modernization Act", "description": "Investment in deepwater ports."}
    messages, limit = build_impact_prompt(agent, story)
    assert limit == 4096
    user_prompt = messages[1]["content"]
    assert not user_prompt.startswith("Policy: $")
    assert "Policy: Ports Modernization Act\nInvestment in deepwater ports." in user_prompt
    assert "${title}" not in user_prompt
    assert "${desc}" not in user_prompt


def test_regression_bug07_login_response_id_token():
    res = client.post("/api/auth/login", json={"username": "bob", "password": "password123"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["idToken"] == "token_bob"
    assert data["user"]["username"] == "bob"
    assert "__session" in res.cookies


def test_regression_bug08_post_endpoints_malformed_and_non_dict_json():
    endpoints = [
        "/api/round/begin",
        "/api/config",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/google",
    ]
    headers = {"Authorization": "Bearer test_token", "Content-Type": "application/json"}
    for ep in endpoints:
        # Non-JSON content string
        r_malformed = client.post(ep, content="not-a-valid-json{{{", headers=headers)
        assert r_malformed.status_code == 400, f"Expected 400 on malformed JSON for {ep}, got {r_malformed.status_code}"
        assert r_malformed.json()["ok"] is False

        # Non-dict JSON payload (list)
        r_list = client.post(ep, json=[1, 2, 3], headers=headers)
        assert r_list.status_code == 400, f"Expected 400 on non-dict payload for {ep}, got {r_list.status_code}"
        assert r_list.json()["ok"] is False
```

### 5.4 Invalidation Conditions
- If `POST /api/config` with `{"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""}` returns `baseUrl` equal to `https://openrouter.ai/api/v1`, the fix is invalid.
- If `build_impact_prompt` produces any prompt text starting with `Policy: $` or containing `${title}`, the fix is invalid.
- If `POST /api/auth/login` returns a response body without `idToken`, the fix is invalid.
- If any of `/api/round/begin`, `/api/config`, `/api/auth/signup`, `/api/auth/login`, or `/api/auth/google` raises an uncaught exception (HTTP 500) when receiving malformed JSON or a JSON array, the fix is invalid.
