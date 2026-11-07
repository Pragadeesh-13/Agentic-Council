# Milestone 1 Investigation Report: Provider Drivers & Auth/Vault

**Agent Identity**: Explorer M1-1  
**Working Directory**: `D:\Agentic-Council\.agents\teamwork\explorer_m1_1`  
**Parent Conversation ID**: `0b9e7da1-0dc6-4f45-928e-7d5a1c3d18ba`  
**Scope**: Provider drivers (`app/providers/anthropic_driver.py`, `app/providers/mock_driver.py`, `app/providers/__init__.py`) and Auth/Vault (`app/auth/key_vault.py`, `app/auth/session.py`)  
**Target Bugs**: BUG-02, BUG-03, BUG-04, BUG-10  

---

## 1. Observation

### Observation 1.1 (BUG-02): `create_driver("anthropic")` and `create_driver("mock")` Fail with `TypeError`
Execution command:
```powershell
python -c "from app.providers import create_driver; create_driver('anthropic')"
```
Verbatim Traceback:
```text
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    from app.providers import create_driver; create_driver('anthropic')
                                             ~~~~~~~~~~~~~^^^^^^^^^^^^^
  File "D:\Agentic-Council\app\providers\__init__.py", line 37, in create_driver
    return driver_cls(provider=norm, **options)
  File "D:\Agentic-Council\app\providers\anthropic_driver.py", line 59, in __init__
    super().__init__(provider="anthropic", **options)
TypeError: app.providers.base_driver.BaseLlmDriver.__init__() got multiple values for keyword argument 'provider'
```
Execution command:
```powershell
python -c "from app.providers import create_driver; create_driver('mock')"
```
Verbatim Traceback:
```text
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    from app.providers import create_driver; create_driver('mock')
                                             ~~~~~~~~~~~~~^^^^^^^^
  File "D:\Agentic-Council\app\providers\__init__.py", line 37, in create_driver
    return driver_cls(provider=norm, **options)
  File "D:\Agentic-Council\app\providers\mock_driver.py", line 9, in __init__
    super().__init__(provider="mock", **options)
TypeError: app.providers.base_driver.BaseLlmDriver.__init__() got multiple values for keyword argument 'provider'
```
In `app/main.py:364`:
```python
364: temp_driver = create_driver(target_provider, api_key=api_key, base_url=custom_base_url)
```
Invoking `GET /api/models?provider=anthropic` or `GET /api/models?provider=mock` via TestClient fails directly with unhandled 500 (`TypeError`).

Code inspection:
- `app/providers/__init__.py:30-37`:
```python
30: def create_driver(provider_name: str, **options) -> BaseLlmDriver:
31:     norm = (provider_name or "openrouter").strip().lower()
32:     driver_cls = PROVIDER_REGISTRY.get(norm)
33:     if not driver_cls:
34:         raise ValueError(
35:             f"Unsupported provider '{provider_name}'. Supported: {', '.join(PROVIDER_REGISTRY.keys())}"
36:         )
37:     return driver_cls(provider=norm, **options)
```
- `app/providers/anthropic_driver.py:50-60`:
```python
50: class AnthropicDriver(BaseLlmDriver):
51:     def __init__(
52:         self,
53:         model: str = "claude-3-5-sonnet-20241022",
54:         api_key: str = "",
55:         base_url: str = "https://api.anthropic.com",
56:         timeout_ms: int = 60000,
57:         stream_idle_timeout_ms: int = 90000,
58:         **options: Any,
59:     ):
60:         super().__init__(provider="anthropic", **options)
```
- `app/providers/mock_driver.py:7-10`:
```python
7: class MockDriver(BaseLlmDriver):
8:     def __init__(self, **options: Any):
9:         super().__init__(provider="mock", **options)
```
In contrast, `OpenAiDriver.__init__` in `app/providers/openai_driver.py:75-87` explicitly lists `provider: str = "openrouter"` in its parameter signature. When `driver_cls(provider=norm, **options)` is called, `provider` binds to `provider`, not `**options`. But `AnthropicDriver` and `MockDriver` do not define `provider` in their `__init__`, so `provider=norm` gets swallowed into `**options`, causing `super().__init__(provider="...", **options)` to receive `provider` twice.

---

### Observation 1.2 (BUG-03): Anthropic Driver Endpoint Malformation, Missing `options["baseUrl"]` Support, and Content Block Truncation
Code inspection of `app/providers/anthropic_driver.py`:
- In `complete()` at line 80:
```python
80:         endpoint = f"{self.base_url}/v1/messages"
```
- In `stream()` at line 105:
```python
105:        endpoint = f"{self.base_url}/v1/messages"
```
- In `public/js/app.js:2866`:
```javascript
2866:     baseUrl: "https://api.anthropic.com/v1",
```
If `base_url` or `options["baseUrl"]` has `/v1` or `/v1/` attached, `endpoint` becomes `https://api.anthropic.com/v1/v1/messages`. Anthropic's Messages API responds with HTTP 404 Not Found.
Furthermore, `options.get("baseUrl")` and `options.get("base_url")` are completely ignored by `complete()` and `stream()`, ignoring runtime session overrides.
- In `complete()` at lines 92-95:
```python
92:             blocks = data.get("content", [])
93:             if blocks and isinstance(blocks, list):
94:                 return blocks[0].get("text", "").strip()
95:             return ""
```
Anthropic Messages API responses contain a list of content blocks. When extended thinking or reasoning is enabled, the first block is `{"type": "thinking", "thinking": "..."}`, which has no `"text"` key, returning `""`. If the response text is divided into multiple blocks (`[{"type": "text", "text": "Part 1 "}, {"type": "text", "text": "Part 2"}]`), only `blocks[0]` is read, discarding subsequent content blocks.

---

### Observation 1.3 (BUG-04): `KeyVault.put` Crashes on `None` Values
Execution command:
```powershell
python -c "import asyncio; from app.auth.key_vault import KeyVault; asyncio.run(KeyVault().put(None, {'provider': 'mock', 'model': None, 'apiKey': None}))"
```
Verbatim Traceback:
```text
Traceback (most recent call last):
  ...
  File "D:\Agentic-Council\app\auth\key_vault.py", line 47, in put
    model = record.get("model", "").strip()
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AttributeError: 'NoneType' object has no attribute 'strip'
```
Code inspection of `app/auth/key_vault.py:44-50`:
```python
44:     async def put(self, session_user: Optional[Dict[str, Any]], record: Dict[str, Any]) -> Dict[str, Any]:
45:         slot_key = self._resolve_key(session_user)
46:         provider = (record.get("provider") or "openrouter").strip().lower()
47:         model = record.get("model", "").strip()
48:         api_key = record.get("apiKey", "").strip()
49:         base_url = str(record.get("baseUrl") or "").strip()
```
When `record` contains keys whose value is `None` (standard deserialization of JSON `{"model": null, "apiKey": null}`), Python's `record.get("model", "")` returns `None` (the default `""` is returned only when the key is absent). Calling `None.strip()` raises `AttributeError: 'NoneType' object has no attribute 'strip'`.

---

### Observation 1.4 (BUG-10): `SessionGuard.is_protected_path` Lacks Trailing Slash Normalization
Execution command:
```powershell
python -c "from app.auth.session import SessionGuard; g = SessionGuard(); print(g.is_protected_path('/api/health'), g.is_protected_path('/api/health/'))"
```
Output:
```text
False True
```
TestClient execution against endpoint:
```powershell
python -c "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); r = c.get('/api/health/'); print(r.status_code, r.text)"
```
Output:
```text
401 {"ok":false,"error":"Authentication required"}
```
Code inspection of `app/auth/session.py:6-14, 56-60`:
```python
6: PUBLIC_API_PATHS = {
7:     "/api/auth/firebase-config",
8:     "/api/auth/signup",
9:     "/api/auth/login",
10:     "/api/auth/google",
11:     "/health",
12:     "/api/health",
13: }
...
56:     def is_protected_path(self, path: str) -> bool:
57:         if path in PUBLIC_API_PATHS:
58:             return False
59:         return path.startswith("/api/")
```
When a request is made to `/api/health/` or `/api/auth/login/`, `path in PUBLIC_API_PATHS` evaluates to `False` because none of the paths in `PUBLIC_API_PATHS` contain trailing slashes. Next, `path.startswith("/api/")` evaluates to `True`. As a result, the request is treated as protected and rejected with 401 Unauthorized.

---

## 2. Logic Chain

### Logic Chain 2.1 (BUG-02: Provider Driver `TypeError`)
1. In `app/providers/__init__.py:37`, `create_driver` executes `driver_cls(provider=norm, **options)` where `provider` is passed as a keyword argument.
2. In `AnthropicDriver.__init__` (`app/providers/anthropic_driver.py:51-60`) and `MockDriver.__init__` (`app/providers/mock_driver.py:8-10`), `provider` is omitted from the parameter list.
3. Therefore, Python collects `provider=norm` into the `**options` dictionary.
4. Both classes then execute `super().__init__(provider="...", **options)`.
5. `BaseLlmDriver.__init__` receives `provider` twice: once as an explicit keyword argument, and once inside `**options`.
6. Python raises `TypeError: BaseLlmDriver.__init__() got multiple values for keyword argument 'provider'`.
7. **Resolution**:
   - Add explicit `provider: str = ...` to `AnthropicDriver.__init__` and `MockDriver.__init__`.
   - Strip `provider` from `options` (`opts = dict(options); opts.pop("provider", None)`) in `create_driver`, `AnthropicDriver.__init__`, and `MockDriver.__init__` to make driver instantiation immune to duplicate kwargs regardless of how callers invoke it.

### Logic Chain 2.2 (BUG-03: Anthropic Driver Endpoint & Content Defect)
1. `AnthropicDriver.complete` and `stream` build endpoints with `endpoint = f"{self.base_url}/v1/messages"`.
2. Callers passing runtime `baseUrl` or `base_url` in `options` (such as `/api/models` or per-request simulation options) are ignored because `self.base_url` is used directly.
3. If `self.base_url` or `options["baseUrl"]` includes `/v1` (e.g. `public/js/app.js:2866` sets `baseUrl: "https://api.anthropic.com/v1"`), the resulting URL is `.../v1/v1/messages`, which returns a 404 from Anthropic.
4. When `complete()` parses `data.get("content", [])`, only `blocks[0].get("text", "")` is returned. If Anthropic returns reasoning/thinking blocks first, or multiple text blocks, text is truncated or empty.
5. In `stream()`, Anthropic's streaming format sends `event_type == "content_block_delta"` with `delta.get("type") == "text_delta"` or `delta.get("type") == "thinking_delta"`.
6. **Resolution**:
   - Implement `normalize_anthropic_base_url(url: str) -> str` that strips trailing slashes and trailing `/v1`.
   - Resolve base URL via `normalize_anthropic_base_url(options.get("baseUrl") or options.get("base_url") or self.base_url)`.
   - In `complete()`, iterate over all items in `data.get("content", [])`, extract text where `b.get("text")` is non-empty, and return `"".join(texts).strip()`.
   - In `stream()`, handle `thinking_delta` chunks by forwarding them to `on_reasoning_delta` when provided.

### Logic Chain 2.3 (BUG-04: `KeyVault.put` Null Strip Crash)
1. In `app/auth/key_vault.py:47-48`, `model = record.get("model", "").strip()` and `api_key = record.get("apiKey", "").strip()`.
2. If `record` contains `{"model": None}` or `{"apiKey": None}`, `record.get(key, "")` returns `None`.
3. Calling `.strip()` on `None` raises `AttributeError: 'NoneType' object has no attribute 'strip'`.
4. **Resolution**:
   - Coerce values to string before stripping: `model = str(record.get("model") or "").strip()`, `api_key = str(record.get("apiKey") or "").strip()`, `provider = str(record.get("provider") or "openrouter").strip().lower()`, `base_url = str(record.get("baseUrl") or "").strip()`.
   - Handle empty/None `record` safely: `rec = record or {}`.

### Logic Chain 2.4 (BUG-10: Trailing Slash Auth Normalization)
1. In `app/auth/session.py:56-60`, `is_protected_path(path)` checks `if path in PUBLIC_API_PATHS: return False`.
2. Incoming request paths like `/api/health/`, `/api/auth/login/`, `/health/` do not match strings in `PUBLIC_API_PATHS`.
3. The method falls through to `return path.startswith("/api/")`, returning `True` for `/api/health/` and rejecting unauthenticated health probes and logins with 401.
4. **Resolution**:
   - Normalize path by stripping trailing slashes: `norm = (path or "").rstrip("/")`.
   - Check `if norm in PUBLIC_API_PATHS: return False`.
   - Return `norm.startswith("/api/") or norm == "/api"`.

---

## 3. Caveats

- **Read-Only Investigation**: No source code was modified during this investigation. All changes are documented as precise before/after instructions for Worker.
- **Remote API Keys**: Live Anthropic endpoints require external network access and valid Anthropic API keys. Anthropic tests should use mocked httpx AsyncClient responses mirroring Anthropic Messages API specs.
- **Provider URL Defaults in `app/main.py` (BUG-01)**: While `base_url` resolution in `app/main.py` is being addressed in Milestone 1 under BUG-01, the fixes here ensure provider drivers themselves strictly normalize and handle `baseUrl` overrides regardless of caller bugs.

---

## 4. Conclusion & Concrete Implementation Instructions for Worker

The 4 target bugs are fully isolated with deterministic reproduction steps and clean fixes.

### Concrete Implementation Changes

#### 1. Fix BUG-02 in `app/providers/__init__.py`
**File**: `app/providers/__init__.py`  
**Target lines**: 30–38  
**Diff / Replacement**:
```python
<<<<
def create_driver(provider_name: str, **options) -> BaseLlmDriver:
    norm = (provider_name or "openrouter").strip().lower()
    driver_cls = PROVIDER_REGISTRY.get(norm)
    if not driver_cls:
        raise ValueError(
            f"Unsupported provider '{provider_name}'. Supported: {', '.join(PROVIDER_REGISTRY.keys())}"
        )
    return driver_cls(provider=norm, **options)
====
def create_driver(provider_name: str, **options) -> BaseLlmDriver:
    norm = (provider_name or "openrouter").strip().lower()
    driver_cls = PROVIDER_REGISTRY.get(norm)
    if not driver_cls:
        raise ValueError(
            f"Unsupported provider '{provider_name}'. Supported: {', '.join(PROVIDER_REGISTRY.keys())}"
        )
    opts = dict(options)
    opts.pop("provider", None)
    return driver_cls(provider=norm, **opts)
>>>>
```

#### 2. Fix BUG-02 in `app/providers/mock_driver.py`
**File**: `app/providers/mock_driver.py`  
**Target lines**: 7–10  
**Diff / Replacement**:
```python
<<<<
class MockDriver(BaseLlmDriver):
    def __init__(self, **options: Any):
        super().__init__(provider="mock", **options)
====
class MockDriver(BaseLlmDriver):
    def __init__(self, provider: str = "mock", **options: Any):
        opts = dict(options)
        opts.pop("provider", None)
        super().__init__(provider=provider or "mock", **opts)
>>>>
```

#### 3. Fix BUG-02 and BUG-03 in `app/providers/anthropic_driver.py`
**File**: `app/providers/anthropic_driver.py`  
**Target lines**: 48–138  
**Diff / Replacement**:
```python
<<<<
class AnthropicDriver(BaseLlmDriver):
    def __init__(
        self,
        model: str = "claude-3-5-sonnet-20241022",
        api_key: str = "",
        base_url: str = "https://api.anthropic.com",
        timeout_ms: int = 60000,
        stream_idle_timeout_ms: int = 90000,
        **options: Any,
    ):
        super().__init__(provider="anthropic", **options)
        self.model = model
        self.api_key = api_key
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")
        self.timeout_sec = timeout_ms / 1000.0
        self.stream_idle_timeout_sec = stream_idle_timeout_ms / 1000.0

    def _build_headers(self, api_key_override: Optional[str] = None) -> Dict[str, str]:
        key = api_key_override if api_key_override is not None else self.api_key
        return {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }

    async def complete(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        **options: Any,
    ) -> str:
        endpoint = f"{self.base_url}/v1/messages"
        headers = self._build_headers(options.get("apiKey"))
        payload = format_anthropic_payload(
            messages,
            max_tokens=max_tokens,
            model=options.get("model") or self.model,
        )

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            res = await client.post(endpoint, headers=headers, json=payload)
            res.raise_for_status()
            data = res.json()
            blocks = data.get("content", [])
            if blocks and isinstance(blocks, list):
                return blocks[0].get("text", "").strip()
            return ""

    async def stream(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        on_delta: Optional[Callable[[str], None]] = None,
        on_reasoning_delta: Optional[Callable[[str], None]] = None,
        **options: Any,
    ) -> str:
        endpoint = f"{self.base_url}/v1/messages"
        headers = self._build_headers(options.get("apiKey"))
        payload = format_anthropic_payload(
            messages,
            max_tokens=max_tokens,
            model=options.get("model") or self.model,
        )
        payload["stream"] = True

        full_text = ""
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_sec, read=self.stream_idle_timeout_sec)) as client:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as res:
                res.raise_for_status()
                async for line in res.aiter_lines():
                    if not line:
                        continue
                    line_str = line.strip()
                    if not line_str.startswith("data:"):
                        continue
                    data_part = line_str[5:].strip()
                    try:
                        parsed = json.loads(data_part)
                        event_type = parsed.get("type")
                        if event_type == "content_block_delta":
                            delta = parsed.get("delta", {})
                            if delta.get("type") == "text_delta":
                                chunk = delta.get("text", "")
                                full_text += chunk
                                if on_delta:
                                    on_delta(chunk)
                    except Exception:
                        continue
        return full_text
====
def normalize_anthropic_base_url(url: str) -> str:
    cleaned = (url or "").rstrip("/")
    if cleaned.lower().endswith("/v1"):
        cleaned = cleaned[:-3].rstrip("/")
    return cleaned or "https://api.anthropic.com"


class AnthropicDriver(BaseLlmDriver):
    def __init__(
        self,
        provider: str = "anthropic",
        model: str = "claude-3-5-sonnet-20241022",
        api_key: str = "",
        base_url: str = "https://api.anthropic.com",
        timeout_ms: int = 60000,
        stream_idle_timeout_ms: int = 90000,
        **options: Any,
    ):
        opts = dict(options)
        opts.pop("provider", None)
        super().__init__(provider=provider or "anthropic", **opts)
        self.model = model
        self.api_key = api_key
        self.base_url = normalize_anthropic_base_url(base_url or "https://api.anthropic.com")
        self.timeout_sec = timeout_ms / 1000.0
        self.stream_idle_timeout_sec = stream_idle_timeout_ms / 1000.0

    def _build_headers(self, api_key_override: Optional[str] = None) -> Dict[str, str]:
        key = api_key_override if api_key_override is not None else self.api_key
        return {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }

    async def complete(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        **options: Any,
    ) -> str:
        raw_base = options.get("baseUrl") or options.get("base_url") or self.base_url
        base = normalize_anthropic_base_url(raw_base)
        endpoint = f"{base}/v1/messages"
        headers = self._build_headers(options.get("apiKey"))
        payload = format_anthropic_payload(
            messages,
            max_tokens=max_tokens,
            model=options.get("model") or self.model,
        )

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            res = await client.post(endpoint, headers=headers, json=payload)
            res.raise_for_status()
            data = res.json()
            blocks = data.get("content", [])
            if blocks and isinstance(blocks, list):
                texts = [
                    b.get("text", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("text")
                ]
                return "".join(texts).strip()
            return ""

    async def stream(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        on_delta: Optional[Callable[[str], None]] = None,
        on_reasoning_delta: Optional[Callable[[str], None]] = None,
        **options: Any,
    ) -> str:
        raw_base = options.get("baseUrl") or options.get("base_url") or self.base_url
        base = normalize_anthropic_base_url(raw_base)
        endpoint = f"{base}/v1/messages"
        headers = self._build_headers(options.get("apiKey"))
        payload = format_anthropic_payload(
            messages,
            max_tokens=max_tokens,
            model=options.get("model") or self.model,
        )
        payload["stream"] = True

        full_text = ""
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_sec, read=self.stream_idle_timeout_sec)) as client:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as res:
                res.raise_for_status()
                async for line in res.aiter_lines():
                    if not line:
                        continue
                    line_str = line.strip()
                    if not line_str.startswith("data:"):
                        continue
                    data_part = line_str[5:].strip()
                    try:
                        parsed = json.loads(data_part)
                        event_type = parsed.get("type")
                        if event_type == "content_block_delta":
                            delta = parsed.get("delta", {})
                            d_type = delta.get("type")
                            if d_type == "text_delta":
                                chunk = delta.get("text", "")
                                full_text += chunk
                                if on_delta:
                                    on_delta(chunk)
                            elif d_type == "thinking_delta":
                                chunk = delta.get("thinking", "")
                                if on_reasoning_delta and chunk:
                                    on_reasoning_delta(chunk)
                    except Exception:
                        continue
        return full_text
>>>>
```

#### 4. Fix BUG-04 in `app/auth/key_vault.py`
**File**: `app/auth/key_vault.py`  
**Target lines**: 44–50  
**Diff / Replacement**:
```python
<<<<
    async def put(self, session_user: Optional[Dict[str, Any]], record: Dict[str, Any]) -> Dict[str, Any]:
        slot_key = self._resolve_key(session_user)
        provider = (record.get("provider") or "openrouter").strip().lower()
        model = record.get("model", "").strip()
        api_key = record.get("apiKey", "").strip()
        base_url = str(record.get("baseUrl") or "").strip()
====
    async def put(self, session_user: Optional[Dict[str, Any]], record: Dict[str, Any]) -> Dict[str, Any]:
        rec = record or {}
        slot_key = self._resolve_key(session_user)
        provider = str(rec.get("provider") or "openrouter").strip().lower()
        model = str(rec.get("model") or "").strip()
        api_key = str(rec.get("apiKey") or "").strip()
        base_url = str(rec.get("baseUrl") or "").strip()
>>>>
```

#### 5. Fix BUG-10 in `app/auth/session.py`
**File**: `app/auth/session.py`  
**Target lines**: 56–60  
**Diff / Replacement**:
```python
<<<<
    def is_protected_path(self, path: str) -> bool:
        if path in PUBLIC_API_PATHS:
            return False
        return path.startswith("/api/")
====
    def is_protected_path(self, path: str) -> bool:
        norm = (path or "").rstrip("/")
        if norm in PUBLIC_API_PATHS:
            return False
        return norm.startswith("/api/") or norm == "/api"
>>>>
```

---

## 5. Verification Method

### 5.1 Verification Commands

#### Command 1: Test `create_driver` on All Providers (BUG-02)
```powershell
python -c "from app.providers import create_driver, PROVIDER_REGISTRY; [create_driver(p) for p in PROVIDER_REGISTRY]; print('ALL PROVIDERS OK')"
```
- **Success Condition**: Prints `ALL PROVIDERS OK` with returncode 0.
- **Invalidation Condition**: Any `TypeError` or failure to instantiate `anthropic` or `mock`.

#### Command 2: Test `AnthropicDriver` Base URL Normalization & Content Extraction (BUG-03)
```powershell
python -c "
import asyncio
from unittest.mock import AsyncMock, patch
from app.providers.anthropic_driver import AnthropicDriver

d1 = AnthropicDriver(base_url='https://api.anthropic.com/v1/')
assert d1.base_url == 'https://api.anthropic.com'

class FakeResp:
    def raise_for_status(self): pass
    def json(self):
        return {
            'content': [
                {'type': 'thinking', 'thinking': 'Internal thoughts'},
                {'type': 'text', 'text': 'First block. '},
                {'type': 'text', 'text': 'Second block.'}
            ]
        }

async def check():
    with patch('httpx.AsyncClient.post', new_callable=AsyncMock) as m_post:
        m_post.return_value = FakeResp()
        res = await d1.complete([], baseUrl='https://custom.anthropic.com/v1')
        assert res == 'First block. Second block.'
        call_url = m_post.call_args[0][0]
        assert call_url == 'https://custom.anthropic.com/v1/messages'

asyncio.run(check())
print('ANTHROPIC DRIVER OK')
"
```
- **Success Condition**: Prints `ANTHROPIC DRIVER OK` with returncode 0.
- **Invalidation Condition**: Endpoint has `/v1/v1/messages` or thinking block causes empty/truncated response.

#### Command 3: Test `KeyVault.put` with Null Fields (BUG-04)
```powershell
python -c "
import asyncio
from app.auth.key_vault import KeyVault

async def check():
    v = KeyVault()
    res = await v.put(None, {'provider': 'mock', 'model': None, 'apiKey': None, 'baseUrl': None})
    assert res['persisted'] is False
    rec = await v.get(None)
    assert rec['model'] == ''
    assert rec['apiKey'] == ''
    assert rec['baseUrl'] == ''
    assert rec['provider'] == 'mock'

asyncio.run(check())
print('KEY VAULT NULL STRIP OK')
"
```
- **Success Condition**: Prints `KEY VAULT NULL STRIP OK` with returncode 0.
- **Invalidation Condition**: Any `AttributeError` on `NoneType`.

#### Command 4: Test `SessionGuard.is_protected_path` Trailing Slashes (BUG-10)
```powershell
python -c "
from app.auth.session import SessionGuard

g = SessionGuard()
assert g.is_protected_path('/api/health') is False
assert g.is_protected_path('/api/health/') is False
assert g.is_protected_path('/health') is False
assert g.is_protected_path('/health/') is False
assert g.is_protected_path('/api/auth/login') is False
assert g.is_protected_path('/api/auth/login/') is False
assert g.is_protected_path('/api/config') is True
assert g.is_protected_path('/api/config/') is True
assert g.is_protected_path('/api/models') is True
assert g.is_protected_path('/api/models/') is True
print('SESSION GUARD TRAILING SLASH OK')
"
```
- **Success Condition**: Prints `SESSION GUARD TRAILING SLASH OK` with returncode 0.
- **Invalidation Condition**: Any assertion fails.

#### Command 5: Test API Endpoints via FastAPI TestClient
```powershell
python -c "
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
r1 = c.get('/api/health/')
assert r1.status_code == 200, f'Expected 200, got {r1.status_code}'

r2 = c.get('/api/models?provider=anthropic', headers={'Authorization': 'Bearer test_token'})
assert r2.status_code == 200, f'Expected 200, got {r2.status_code}'

r3 = c.get('/api/models?provider=mock', headers={'Authorization': 'Bearer test_token'})
assert r3.status_code == 200, f'Expected 200, got {r3.status_code}'
print('ENDPOINTS VERIFIED OK')
"
```
- **Success Condition**: Prints `ENDPOINTS VERIFIED OK` with returncode 0.

### 5.2 Proposed Regression Test Cases for Pytest Suite

Worker should add dedicated tests in `tests/test_auth_vault.py` and `tests/test_providers.py`:

```python
# In tests/test_auth_vault.py:

@pytest.mark.asyncio
async def test_key_vault_put_null_handling():
    vault = KeyVault()
    # Test record containing JSON nulls (None)
    res = await vault.put(None, {"provider": "mock", "model": None, "apiKey": None, "baseUrl": None})
    assert res["persisted"] is False
    rec = await vault.get(None)
    assert rec["model"] == ""
    assert rec["apiKey"] == ""
    assert rec["baseUrl"] == ""
    assert rec["provider"] == "mock"


def test_session_guard_trailing_slash_public_paths():
    from app.auth.session import SessionGuard
    guard = SessionGuard()
    # Public endpoints must not require auth with or without trailing slash
    assert guard.is_protected_path("/api/health") is False
    assert guard.is_protected_path("/api/health/") is False
    assert guard.is_protected_path("/health") is False
    assert guard.is_protected_path("/health/") is False
    assert guard.is_protected_path("/api/auth/login") is False
    assert guard.is_protected_path("/api/auth/login/") is False
    assert guard.is_protected_path("/api/auth/signup") is False
    assert guard.is_protected_path("/api/auth/signup/") is False

    # Protected endpoints must require auth with or without trailing slash
    assert guard.is_protected_path("/api/config") is True
    assert guard.is_protected_path("/api/config/") is True
    assert guard.is_protected_path("/api/models") is True
    assert guard.is_protected_path("/api/models/") is True
```

```python
# In tests/test_providers.py (new or added to test suite):

import pytest
from unittest.mock import AsyncMock, patch
from app.providers import create_driver, PROVIDER_REGISTRY
from app.providers.anthropic_driver import AnthropicDriver
from app.providers.mock_driver import MockDriver


def test_create_driver_all_providers():
    for name in PROVIDER_REGISTRY:
        driver = create_driver(name)
        assert driver is not None
        assert driver.provider == name


def test_anthropic_driver_base_url_normalization():
    driver = AnthropicDriver(base_url="https://api.anthropic.com/v1/")
    assert driver.base_url == "https://api.anthropic.com"


@pytest.mark.asyncio
async def test_anthropic_driver_content_concatenation_and_thinking():
    driver = AnthropicDriver()
    fake_response_data = {
        "content": [
            {"type": "thinking", "thinking": "Internal model deliberation"},
            {"type": "text", "text": "Deliberation point 1. "},
            {"type": "text", "text": "Deliberation point 2."}
        ]
    }
    class MockResp:
        def raise_for_status(self): pass
        def json(self): return fake_response_data

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
        m_post.return_value = MockResp()
        res = await driver.complete([{"role": "user", "content": "Analyze"}], baseUrl="https://proxy.test/v1")
        assert res == "Deliberation point 1. Deliberation point 2."
        # Verify endpoint does not have duplicate /v1/v1
        assert m_post.call_args[0][0] == "https://proxy.test/v1/messages"
```
