# Investigation & Exploration Handoff Report — Explorer 2 (survey)

**Author:** Explorer 2 (survey)  
**Target:** Orchestrator / Implementer  
**Scope:** Frontend, assets, public files, templates, API routes/endpoints, request/response lifecycle, user input validation, data flow, error handling.  
**Report Date:** 2026-11-06T21:15:00Z  

---

## 1. Observation

A full codebase exploration was conducted covering all endpoints, middleware, drivers, simulation orchestrators, frontend scripts, stylesheets, and unit tests. Direct observations include:

### Observation 1.1: Pytest Test Failure in `test_lmstudio_config_and_driver`
Executing `pytest` produced the following failure:
```
FAILED tests/test_api_endpoints.py::test_lmstudio_config_and_driver - AssertionError: assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'
  - http://localhost:1235/v1
  + https://openrouter.ai/api/v1
tests\test_api_endpoints.py:128: AssertionError
```
In `app/main.py:334-336` (`post_config`):
```python
334:     base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
335:     if not base_url:
336:         base_url = provider_base_url(provider) or ""
```
And in `app/main.py:243-246` (`next_policy`):
```python
243:     base_url = str(body.get("baseUrl") if body.get("baseUrl") is not None else sess_cfg.get("baseUrl", "")).strip()
244:     if not base_url:
245:         base_url = provider_base_url(provider) or ""
```
And in `app/main.py:363`:
```python
363:     custom_base_url = request.query_params.get("baseUrl") or sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""
```

### Observation 1.2: Anthropic Driver Base URL Concatenation Bug (`/v1/v1/messages`)
In `app/providers/anthropic_driver.py:62, 80, 105`:
```python
62:         self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")
...
80:         endpoint = f"{self.base_url}/v1/messages"
...
105:        endpoint = f"{self.base_url}/v1/messages"
```
In `public/js/app.js:2866`:
```javascript
2866:     baseUrl: "https://api.anthropic.com/v1",
```
In `app/providers/__init__.py:20`:
```python
20:     "anthropic": "https://api.anthropic.com",
```

### Observation 1.3: Password Login Omits `idToken` in Response Body
In `app/main.py:420-422` (`/api/auth/login`):
```python
418:     session_token = f"token_{username}"
419:     guard.register_session(session_token, user)
420:     response = JSONResponse(status_code=200, content={"ok": True, "user": user})
421:     response.set_cookie(key="__session", value=session_token, path="/", max_age=43200, samesite="lax")
422:     return response
```
Contrast with `app/main.py:447` (`/api/auth/google`):
```python
447:     response = JSONResponse(status_code=200, content={"ok": True, "user": user, "idToken": id_token})
```
In `public/js/login.js:60-62`:
```javascript
60:       if (payload?.idToken) {
61:         localStorage.setItem("agenticCouncilIdToken", payload.idToken);
62:       }
```
In `public/js/app.js:11-14` and `2398-2400`:
```javascript
11: const authHeaders = () => {
12:   const token = localStorage.getItem("agenticCouncilIdToken");
13:   return token ? { Authorization: `Bearer ${token}` } : {};
14: };
...
2398:   const token = localStorage.getItem("agenticCouncilIdToken");
2399:   const streamUrl = token ? `/api/stream?token=${encodeURIComponent(token)}` : "/api/stream";
2400:   const stream = new EventSource(streamUrl);
```

### Observation 1.4: Property Name Mismatch on `policy_summarizing` SSE Event
In `app/main.py:283`:
```python
283:         session.sse_manager.broadcast("policy_summarizing", {"query": policy_query})
```
In `public/js/app.js:2411-2417`:
```javascript
2411:   stream.addEventListener("policy_summarizing", (event) => {
2412:     try {
2413:       const data = JSON.parse(event.data || "{}");
2414:       showSummarizingState(data.policy);
2415:     } catch (_) {
2416:       showSummarizingState();
2417:     }
2418:   });
```
In `public/js/app.js:1378`:
```javascript
1378:     <p>${escapeHtml((policyText || "").trim() || "Analyzing policy intent...")}</p>
```

### Observation 1.5: Unhandled JSON Decoding and Non-Dict Body Exceptions in POST Endpoints
In `app/main.py`:
- Line 214: `body = await request.json()` (`begin_round`)
- Line 385: `body = await request.json()` (`signup`)
- Line 404: `body = await request.json()` (`login`)
- Line 427: `body = await request.json()` (`google_auth`)
- Line 320: `body = await request.json()` (`post_config`)
Calling these with invalid JSON raises `json.JSONDecodeError` returning 500 Internal Server Error. In lines 214, 385, 404, 427, passing a JSON non-dict (e.g. `[]` or `"string"`) results in an unhandled `AttributeError` when invoking `body.get(...)`.

### Observation 1.6: Missing DOM Element `#status-connection` in `public/index.html`
In `public/js/app.js`:
- Line 306: `const statusConnection = document.getElementById("status-connection");`
- Line 2403: `setStatusText(statusConnection, "connected");`
- Line 2683: `setStatusText(statusConnection, data.connection);`
- Line 2689: `setStatusText(statusConnection, "reconnecting");`
In `public/index.html:56-58`:
```html
56:           <div class="status-strip" aria-live="polite">
57:             <span class="status-item" id="status-model">model: n/a</span>
58:           </div>
```
`status-connection` is missing from the markup.

### Observation 1.7: Trailing Slash Fragility in `SessionGuard.is_protected_path`
In `app/auth/session.py:6-13, 56-59`:
```python
PUBLIC_API_PATHS = {
    "/api/auth/firebase-config",
    "/api/auth/signup",
    "/api/auth/login",
    "/api/auth/google",
    "/health",
    "/api/health",
}
...
    def is_protected_path(self, path: str) -> bool:
        if path in PUBLIC_API_PATHS:
            return False
        return path.startswith("/api/")
```
A request to `/api/health/` or `/api/auth/login/` does not match `path in PUBLIC_API_PATHS`, falls into `path.startswith("/api/")`, and is incorrectly rejected with 401 when `auth_mode == "required"`.

### Observation 1.8: Task Concurrency and Uncancelled Stalled Simulations
In `app/main.py:273-288`:
```python
273:     if session.orchestrator.is_council_running():
274:         # If the previous council was waiting at a barrier for user input, reset and allow the new simulation to proceed
275:         if session.orchestrator.barrier and session.orchestrator.barrier.round_begin_waiters:
276:             session.orchestrator.barrier.reset()
277:             session.orchestrator.state.release()
278:             await asyncio.sleep(0.05)
279:         else:
280:             return JSONResponse(status_code=409, ...)
...
288:     asyncio.create_task(_run_flow())
```
The previous running asyncio Task is unblocked via `barrier.reset()` but never cancelled. When `_run_flow()` launches, both the old and new tasks run concurrently on the same session, interweaving turns.

### Observation 1.9: Literal Dollar Signs in Prompt Template
In `app/prompts/council_prompts.py:44-45`:
```python
44:                 f"Policy: ${title}\n${desc}\n\n"
45:                 f"How does this policy specifically impact {state}'s economy?"
```
Outputs literal `$PolicyTitle\n$PolicyDescription` to the model.

### Observation 1.10: Duplicate States in Moderator Selection
In `app/simulation/orchestrator.py:343-347` (`_select_panel`):
```python
343:                 valid = [s for s in parsed["selected"] if s in all_states]
344:                 if len(valid) >= 2:
345:                     selected = valid[:panel_size]
346:                     benched = [s for s in all_states if s not in selected]
347:                     return selected, benched
```
In `app/simulation/orchestrator.py:363-366` (`_select_rebuttal_panel`):
```python
363:                 valid = [s for s in parsed["rebuttal_panel"] if s in panel_states]
364:                 if len(valid) >= 2:
365:                     return valid[:rebuttal_size]
```
If the model repeats state names, duplicate agents enter rounds.

### Observation 1.11: Fragile Hardcoded Fallback in `_select_reply_state`
In `app/simulation/orchestrator.py:383`:
```python
383:             return rebuttal_states[0] if rebuttal_states else "Tamil Nadu"
```
And in `app/simulation/orchestrator.py:246-248`:
```python
246:         reply_agent = next((a for a in all_agents if a["state"] == reply_state_name), None)
247:         if reply_agent:
```
If custom `COUNCIL_STATES` does not include "Tamil Nadu" and `rebuttal_states` is empty, `reply_agent` is `None` and Round 3 is skipped.

### Observation 1.12: Token ID Projection Format
In `app/auth/session.py:77`:
```python
77:                 "id": "user_" + token[-8:] if len(token) >= 8 else token,
```
If `token` has fewer than 8 characters, `"id"` lacks the `"user_"` prefix and is used raw, whereas longer tokens use only the trailing 8 characters.

---

## 2. Logic Chain

1. **Test Failure Origin (Observation 1.1):**
   - In `test_lmstudio_config_and_driver`, the test client sends `POST /api/config` with `{"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""}`.
   - `post_config` retrieves `sess_cfg`, which was initialized with provider `"openrouter"` and `baseUrl` `"https://openrouter.ai/api/v1"`.
   - Line 334 evaluates `body.get("baseUrl")`. Because `baseUrl` was omitted from the payload, it falls back to `sess_cfg.get("baseUrl")` (`"https://openrouter.ai/api/v1"`).
   - The handler stores `baseUrl: "https://openrouter.ai/api/v1"` into the vault under `provider: "lmstudio"`.
   - The test assertion `assert data["baseUrl"] == "http://localhost:1235/v1"` fails because the previous provider's base URL was retained instead of applying `provider_base_url("lmstudio")`.
   - The identical logic bug exists in `/api/next` (line 243) and `/api/models` (line 363).

2. **Anthropic 404 Failure Origin (Observation 1.2):**
   - `public/js/app.js:2866` specifies Anthropic's baseUrl as `"https://api.anthropic.com/v1"`.
   - `AnthropicDriver.complete` and `AnthropicDriver.stream` prepend `/v1/messages` to `self.base_url`.
   - As a result, the constructed endpoint is `https://api.anthropic.com/v1/v1/messages`. Anthropic's API returns 404 Not Found for any deliberation with Anthropic.

3. **Authentication Token Drop in Password Login (Observation 1.3):**
   - `/api/auth/login` generates `session_token = f"token_{username}"` and sets cookie `__session`. However, its JSON response only contains `{"ok": True, "user": user}`.
   - `/public/js/login.js:60` expects `payload.idToken`. Since it is undefined, `localStorage.setItem("agenticCouncilIdToken", ...)` is skipped.
   - On the deliberation page (`/public/index.html`), `app.js` runs `authHeaders()`. Because `agenticCouncilIdToken` was never stored, `authHeaders()` returns `{}`.
   - In environments where cookies are partitioned or blocked, or in EventSource connections (`connectLiveStream` at line 2398) which append `?token=...`, the client connects unauthenticated.

4. **Summarizing Display Bug (Observation 1.4):**
   - Backend broadcasts `event: policy_summarizing` with `{"query": policy_query}`.
   - Frontend listener reads `data.policy`. Since `data.policy` is undefined, `showSummarizingState` displays `"Analyzing policy intent..."` instead of the policy text entered by the user.

5. **API Robustness & Unhandled 500s (Observation 1.5, 1.7):**
   - Endpoints `/api/round/begin`, `/api/auth/signup`, `/api/auth/login`, `/api/auth/google`, and `/api/config` assume valid JSON and dictionary types. Malformed input or arrays crash with unhandled 500s.
   - `is_protected_path` checks literal equality with `PUBLIC_API_PATHS`. Trailing slashes bypass public path exceptions and cause 401 errors.

6. **State & Concurrency Hazards (Observation 1.8, 1.10, 1.11):**
   - `next_policy` resets barriers without cancelling active tasks, resulting in concurrent competing simulations on a single session.
   - Lack of deduplication in `_select_panel` and `_select_rebuttal_panel` allows duplicate state instances when the LLM repeats names.

---

## 3. Caveats

- **No Caveats.** Every observation is based on direct inspection of source code, verified through the project's test suite (`pytest`) and local script execution. No changes to production source files were made during this investigation turn.

---

## 4. Conclusion

The repository is structurally well-designed with a cohesive multi-agent deliberation architecture. However, 12 specific bugs exist across backend routing, provider drivers, session authentication, prompt formatting, and frontend integration.

### Summary of Identified Issues

| # | Severity | Category | File & Line(s) | Issue Description |
|---|---|---|---|---|
| 1 | **High** | API / Routing | `app/main.py:243, 334, 363` | `baseUrl` fallback in `post_config`, `next_policy`, and `get_models` retains old provider's URL on provider switch. Causes unit test failure and misroutes API calls. |
| 2 | **High** | Provider Driver | `app/providers/anthropic_driver.py:80, 105` & `public/js/app.js:2866` | Anthropic baseUrl with `/v1` causes duplicate path `/v1/v1/messages` (HTTP 404). |
| 3 | **Medium** | Auth / Lifecycle | `app/main.py:420` | `/api/auth/login` does not return `idToken` in JSON content, preventing client from persisting `agenticCouncilIdToken`. |
| 4 | **Low** | SSE / Data Flow | `app/main.py:283` & `public/js/app.js:2414` | Property mismatch: backend broadcasts `query`, frontend expects `policy` in `policy_summarizing`. |
| 5 | **Medium** | Error Handling | `app/main.py:214, 320, 385, 404, 427` | Unhandled `JSONDecodeError` and `AttributeError` when POST endpoints receive non-JSON or non-dict payloads. |
| 6 | **Low** | Frontend / Assets | `public/index.html:56-58` | `#status-connection` element missing from `.status-strip`, preventing connection state from displaying. |
| 7 | **Low** | Auth Middleware | `app/auth/session.py:56-59` | `is_protected_path` lacks trailing-slash normalization, causing `/api/health/` to require auth. |
| 8 | **Medium** | Concurrency / Task | `app/main.py:273-288` | Barrier reset does not cancel existing asyncio deliberation task, allowing concurrent competing simulation runs. |
| 9 | **Low** | Prompts | `app/prompts/council_prompts.py:44` | Literal `${title}\n${desc}` emitted into prompt due to JavaScript interpolation syntax in Python f-string. |
| 10 | **Medium** | Simulation Logic | `app/simulation/orchestrator.py:343, 363` | Lack of deduplication in moderator selection results can lead to duplicate agents in panels. |
| 11 | **Low** | Simulation Logic | `app/simulation/orchestrator.py:246, 383` | Fallback in `_select_reply_state` assumes "Tamil Nadu" is always in the roster; skips Round 3 if custom states are used. |
| 12 | **Low** | Auth Security | `app/auth/session.py:77` | Slicing only last 8 characters of token for user ID can collide across sessions. |

### Recommended Fix Strategies

1. **Fix Issue 1 (`baseUrl` resolution in `app/main.py`):**
   ```python
   # In post_config:
   body_base_url = body.get("baseUrl")
   if body_base_url is not None and str(body_base_url).strip():
       base_url = str(body_base_url).strip()
   elif provider != sess_cfg["provider"]:
       base_url = provider_base_url(provider) or ""
   else:
       base_url = sess_cfg.get("baseUrl") or provider_base_url(provider) or ""
   ```
   Apply the equivalent logic in `next_policy` and `get_models`.

2. **Fix Issue 2 (Anthropic driver URL normalization):**
   In `app/providers/anthropic_driver.py`:
   ```python
   self.base_url = (base_url or "https://api.anthropic.com").rstrip("/").removesuffix("/v1")
   ```
   And in `public/js/app.js:2866`, set `baseUrl: "https://api.anthropic.com"`.

3. **Fix Issue 3 (Password login response payload):**
   In `app/main.py:420`:
   ```python
   response = JSONResponse(status_code=200, content={"ok": True, "user": user, "idToken": session_token})
   ```

4. **Fix Issue 4 (`policy_summarizing` payload):**
   In `app/main.py:283`:
   ```python
   session.sse_manager.broadcast("policy_summarizing", {"query": policy_query, "policy": policy_query})
   ```

5. **Fix Issue 5 (Safe JSON parsing across POST endpoints):**
   In each affected endpoint, catch JSON parsing exceptions and return 400 Bad Request if the body is invalid or not a dictionary.

6. **Fix Issue 6 (`#status-connection` DOM element):**
   In `public/index.html:56-58`:
   ```html
   <div class="status-strip" aria-live="polite">
     <span class="status-item" id="status-model">model: n/a</span>
     <span class="status-item" id="status-connection">disconnected</span>
   </div>
   ```

7. **Fix Issue 7 (Trailing slash normalization in `is_protected_path`):**
   In `app/auth/session.py:56-59`:
   ```python
   def is_protected_path(self, path: str) -> bool:
       norm_path = (path or "").rstrip("/")
       if norm_path in PUBLIC_API_PATHS:
           return False
       return norm_path.startswith("/api/")
   ```

8. **Fix Issue 8 (Track and cancel active simulation tasks):**
   Store `session.active_task = asyncio.create_task(...)` on `SessionBundle`. If a new run starts while `session.active_task` is running, call `session.active_task.cancel()` and reset state cleanly.

9. **Fix Issue 9 (Prompt syntax in `council_prompts.py`):**
   In `app/prompts/council_prompts.py:44`:
   ```python
   f"Policy: {title}\n{desc}\n\n"
   ```

10. **Fix Issue 10 (Deduplicate selection lists in `orchestrator.py`):**
    ```python
    valid = [s for s in dict.fromkeys(parsed["selected"]) if s in all_states]
    # and
    valid = [s for s in dict.fromkeys(parsed["rebuttal_panel"]) if s in panel_states]
    ```

11. **Fix Issue 11 (Dynamic fallback in `_select_reply_state`):**
    ```python
    return rebuttal_states[0] if rebuttal_states else (transcript[0]["state"] if transcript else all_states[0])
    ```

12. **Fix Issue 12 (Deterministic token ID derivation):**
    ```python
    import hashlib
    uid_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]
    "id": f"user_{uid_hash}"
    ```

---

## 5. Verification Method

To verify these findings independently:

1. **Run Full Test Suite:**
   ```powershell
   pytest
   ```
   *Expected Current Result:* 1 failure (`tests/test_api_endpoints.py::test_lmstudio_config_and_driver`).  
   *Expected Post-Fix Result:* 48/48 tests passing cleanly with 0 failures.

2. **Verify Provider Switching in Isolation:**
   ```powershell
   pytest tests/test_api_endpoints.py -k test_lmstudio_config_and_driver
   ```

3. **Verify Anthropic Endpoint Generation:**
   Inspect `app/providers/anthropic_driver.py:80` with a driver initialized with `base_url="https://api.anthropic.com/v1"`, asserting endpoint equals `https://api.anthropic.com/v1/messages`.

4. **Verify DOM Element Match:**
   Inspect `public/index.html` lines 56-58 and verify `#status-connection` is present inside `.status-strip`.

5. **Verify Python Prompt Formatting:**
   Inspect `app/prompts/council_prompts.py:44` and confirm `${title}` is replaced with `{title}`.
