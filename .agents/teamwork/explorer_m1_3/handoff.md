# Handoff Report — Explorer M1-3
**Scope:** Simulation Orchestrator (`app/simulation/orchestrator.py`), Concurrency & Task Management (`app/main.py`, `app/simulation/session_registry.py`), and Frontend Integration (`public/index.html`, `public/js/app.js`).
**Target Bugs:** BUG-05, BUG-09, BUG-11, BUG-12.
**Date:** 2026-11-06T21:50:00Z
**Author:** Explorer M1-3
**Recipient:** Implementer (Worker) / Orchestrator

---

## 1. Observation

Direct code inspections, runtime testing, and test suite execution were conducted across all assigned files and components.

### 1.1 BUG-05: `CouncilOrchestrator.mark_round_begun` Crashes When `enable_barrier=False`
- **File**: `app/simulation/orchestrator.py`
- **Lines**: 34–40, 56–60
- **Verbatim Code**:
  ```python
  34:         enable_barrier: bool = True,
  35:     ):
  36:         self.config = config
  37:         self.driver = driver
  38:         self.sse = sse_manager
  39:         self.state = state if state is not None else SimulationState()
  40:         self.barrier = (barrier or RoundBarrier()) if enable_barrier else None
  ...
  56:     def mark_round_begun(self, round_num: Any) -> Dict[str, Any]:
  57:         res = self.barrier.mark_round_begun(round_num)
  58:         if res.get("ok"):
  59:             self.sse.notify_status(f"Round {res.get('round')} started.")
  60:         return res
  ```
- **Direct Runtime Evidence**:
  In tests or headless configurations where `enable_barrier=False` is set (such as `tests/test_mock_simulation.py:36` and `tests/test_reasoning_streaming.py:106, 144`), `self.barrier` is `None`.
  When endpoint `/api/round/begin` (`app/main.py:217`) or any client invokes `mark_round_begun(round_num)` on an orchestrator with `enable_barrier=False`:
  ```text
  AttributeError: 'NoneType' object has no attribute 'mark_round_begun'
  ```
  In contrast, `_wait_for_round()` (`orchestrator.py:467-468`) safely checks:
  ```python
  467:         if not self.barrier:
  468:             return
  ```
  And `run_council()` (`orchestrator.py:99-100`) safely checks:
  ```python
  99:         if self.barrier:
  100:             self.barrier.reset()
  ```
  `mark_round_begun` at line 57 is the only place in `CouncilOrchestrator` where `self.barrier` is accessed without a null check.

---

### 1.2 BUG-09: Concurrency Race Condition — Barrier Reset Does Not Cancel Running Simulation Task
- **File**: `app/main.py`, `app/simulation/session_registry.py`, `app/simulation/orchestrator.py`
- **Lines in `app/main.py`**: 208, 273–289
- **Verbatim Code in `app/main.py`**:
  ```python
  208:     asyncio.create_task(session.orchestrator.run_council(story, driver=sess_cfg["driver"]))
  ...
  273:     if session.orchestrator.is_council_running():
  274:         # If the previous council was waiting at a barrier for user input, reset and allow the new simulation to proceed
  275:         if session.orchestrator.barrier and session.orchestrator.barrier.round_begin_waiters:
  276:             session.orchestrator.barrier.reset()
  277:             session.orchestrator.state.release()
  278:             await asyncio.sleep(0.05)
  279:         else:
  280:             return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress. Let it finish before starting another."})
  281: 
  282:     async def _run_flow():
  283:         session.sse_manager.broadcast("policy_summarizing", {"query": policy_query})
  284:         story = await session.orchestrator.summarise_policy(policy_query, driver=run_driver)
  285:         if story:
  286:             await session.orchestrator.run_council(story, driver=run_driver)
  287: 
  288:     asyncio.create_task(_run_flow())
  289:     return {"ok": True, "started": True}
  ```
- **Verbatim Code in `app/simulation/round_barrier.py:70-75`**:
  ```python
  70:     def reset(self):
  71:         self.pending_round_begins.clear()
  72:         for waiters in self.round_begin_waiters.values():
  73:             for ev in waiters:
  74:                 ev.set()
  75:         self.round_begin_waiters.clear()
  ```
- **Direct Runtime Evidence**:
  1. Both `manual_trigger` (line 208) and `next_policy` (line 288) launch background tasks using `asyncio.create_task()` without retaining references to the created `asyncio.Task` on `SessionBundle` or `CouncilOrchestrator`.
  2. In `next_policy:275-278`, when the user submits a new policy while the previous simulation is waiting at a round barrier, `session.orchestrator.barrier.reset()` is called.
  3. `RoundBarrier.reset()` executes `ev.set()` on every waiter in `self.round_begin_waiters`.
  4. This unblocks the coroutine in the previous simulation pipeline (`await event.wait()` in `wait_for_round_begin` resolves).
  5. `session.orchestrator.state.release()` forcibly sets `self._council_running = False`.
  6. The previous task resumes execution into the next round, calling LLM drivers and broadcasting SSE events. Simultaneously, the new `_run_flow()` task starts, calls `summarise_policy()`, acquires the lock, and runs its council.
  7. Result: Two concurrent asyncio tasks run simultaneously on the same session, interweaving turns, corrupting state, and racing on `self.state.release()` in `finally:`.

---

### 1.3 BUG-11: State Selection Deduplication & Fragile "Tamil Nadu" Fallback
- **File**: `app/simulation/orchestrator.py`
- **Lines**: 337–356 (`_select_panel`), 357–372 (`_select_rebuttal_panel`), 373–384 (`_select_reply_state`), 245–248
- **Verbatim Code in `orchestrator.py`**:
  ```python
  342:             if parsed and isinstance(parsed.get("selected"), list):
  343:                 valid = [s for s in parsed["selected"] if s in all_states]
  344:                 if len(valid) >= 2:
  345:                     selected = valid[:panel_size]
  346:                     benched = [s for s in all_states if s not in selected]
  347:                     return selected, benched
  ...
  362:             if parsed and isinstance(parsed.get("rebuttal_panel"), list):
  363:                 valid = [s for s in parsed["rebuttal_panel"] if s in panel_states]
  364:                 if len(valid) >= 2:
  365:                     return valid[:rebuttal_size]
  ...
  373:     async def _select_reply_state(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], rebuttal_states: List[str]) -> str:
  374:         messages, max_tokens = prompts.build_reply_selection_prompt(story, transcript, rebuttal_states)
  375:         try:
  376:             res = await self._complete(messages, max_tokens)
  377:             parsed = parse_json(res)
  378:             if parsed and parsed.get("reply_state") in rebuttal_states:
  379:                 return parsed["reply_state"]
  380:             raise ValueError("Malformed reply state JSON")
  381:         except Exception as e:
  382:             logger.warning(f"Reply selection LLM failed; using first rebuttal state: {e}")
  383:             return rebuttal_states[0] if rebuttal_states else "Tamil Nadu"
  ...
  245:         reply_state_name = await self._select_reply_state(story, transcript, rebuttal_states)
  246:         reply_agent = next((a for a in all_agents if a["state"] == reply_state_name), None)
  247: 
  248:         if reply_agent:
  ```
- **Direct Runtime Evidence**:
  1. In `_select_panel:343` and `_select_rebuttal_panel:363`, list comprehensions filter elements by membership (`if s in all_states`) but perform NO deduplication. If the LLM generates `{"selected": ["Maharashtra", "Maharashtra", "Karnataka", "Karnataka"]}`, `valid` retains duplicates. The resulting panel assigns identical state personas multiple times.
  2. If deduplication is applied naively without padding up to `panel_size`, `len(valid)` might drop below `panel_size`, producing an incomplete panel.
  3. In `_select_reply_state:383`, if the LLM fails and `rebuttal_states` is empty, it hardcodes `"Tamil Nadu"`. When the orchestrator is run with custom states (configured via `config.council_states`) that do not contain `"Tamil Nadu"` (e.g. `["California", "Texas"]` or `["Goa", "Sikkim"]`), `reply_agent` at line 246 resolves to `None`, silently aborting Round 3 (Right of Reply).

---

### 1.4 BUG-12: Missing `#status-connection` DOM Element & `policy_summarizing` SSE Property Mismatch
- **File 1**: `public/index.html`
  - **Lines**: 54–59
  - **Verbatim Code**:
    ```html
    54:         <div class="topbar__center">
    55:           AGENTIC COUNCIL
    56:           <div class="status-strip" aria-live="polite">
    57:             <span class="status-item" id="status-model">model: n/a</span>
    58:           </div>
    59:         </div>
    ```
- **File 2**: `public/js/app.js`
  - **Lines**: 306, 2403, 2411–2418, 2683, 2689
  - **Verbatim Code**:
    ```javascript
    306: const statusConnection = document.getElementById("status-connection");
    ...
    2403:    setStatusText(statusConnection, "connected");
    ...
    2411:   stream.addEventListener("policy_summarizing", (event) => {
    2412:     try {
    2413:       const data = JSON.parse(event.data || "{}");
    2414:       showSummarizingState(data.policy);
    2415:     } catch (_) {
    2416:       showSummarizingState();
    2417:     }
    2418:   });
    ...
    2683:       setStatusText(statusConnection, data.connection);
    ...
    2689:     setStatusText(statusConnection, "reconnecting");
    ```
- **File 3**: `app/main.py`
  - **Line**: 283
  - **Verbatim Code**:
    ```python
    283:         session.sse_manager.broadcast("policy_summarizing", {"query": policy_query})
    ```
- **Direct Runtime Evidence**:
  1. `public/index.html` does NOT contain any element with `id="status-connection"`. At line 306 of `app.js`, `statusConnection` is `null`. All subsequent calls to update connection status (`connected`, `reconnecting`, or server-pushed status) fail silently inside `setStatusText(el, value)` (`if (!el || !value) return;`). Connection state is never presented in the UI.
  2. In `app/main.py:283`, the backend broadcasts `event: policy_summarizing` with payload `{"query": policy_query}`.
  3. In `public/js/app.js:2414`, the client event listener reads `showSummarizingState(data.policy)`. Because `data.policy` is undefined, `policyText` is undefined, and `showSummarizingState` displays `"Analyzing policy intent..."` (line 1378) instead of the actual policy text submitted by the user.

---

## 2. Logic Chain

### 2.1 Logic Chain for BUG-05 (Barrier Disabled Null Reference)
1. `CouncilOrchestrator` constructor takes `enable_barrier: bool = True`.
2. When `enable_barrier=False`, line 40 assigns `self.barrier = None`.
3. In `mark_round_begun(round_num)` (line 57), `self.barrier.mark_round_begun(round_num)` is invoked unconditionally.
4. Calling an attribute or method on `None` raises `AttributeError: 'NoneType' object has no attribute 'mark_round_begun'`.
5. When `self.barrier is None`, the simulation does not pause at barriers (per `_wait_for_round:467-468`). A call to `mark_round_begun` should safely normalize the round number via `normalize_round_number(round_num)`:
   - If `round_id is None`, return `{"ok": False, "round": None}` (matching invalid round rejection).
   - If `round_id` is a valid integer, notify SSE status and return `{"ok": True, "round": round_id}`.
6. This maintains API contract consistency without crashing.

### 2.2 Logic Chain for BUG-09 (Task Concurrency Race Condition)
1. In `app/main.py`, both `manual_trigger` (line 208) and `next_policy` (line 288) call `asyncio.create_task(...)` as unmanaged background tasks without storing the task handle.
2. When a simulation is paused at Round 0, 1, 2, or 3, its coroutine is suspended awaiting an `asyncio.Event` inside `RoundBarrier.wait_for_round_begin`.
3. When `next_policy` receives a new query, lines 275-278 detect `round_begin_waiters` and execute:
   - `session.orchestrator.barrier.reset()`: sets all waiter events (`ev.set()`), unblocking the suspended previous task.
   - `session.orchestrator.state.release()`: resets `_council_running` lock to `False`.
   - `asyncio.create_task(_run_flow())`: starts a second simulation task on the same session.
4. Because the first task was never cancelled, it continues executing the remaining rounds. Both tasks concurrently interact with LLM drivers, mutate shared session state, and interleave SSE events.
5. Fix requirement:
   - `SessionBundle` in `app/simulation/session_registry.py` must track `current_task: Optional[asyncio.Task]`.
   - `next_policy` and `manual_trigger` must assign created tasks to `session.current_task`.
   - In `next_policy`, before resetting the barrier and releasing state, if `session.current_task` is active and not done, it must be explicitly cancelled and awaited (`session.current_task.cancel()`, `await session.current_task`).
   - `CouncilOrchestrator.run_council` and `_run_flow` must handle `asyncio.CancelledError` cleanly without broadcasting spurious error events.

### 2.3 Logic Chain for BUG-11 (Selection Deduplication & Dynamic Fallback)
1. LLM structured responses (`parse_json`) can legitimately return duplicate items in array fields (e.g. `["Delhi", "Delhi", "Punjab"]`).
2. List comprehensions `[s for s in parsed["selected"] if s in all_states]` preserve duplicate items verbatim.
3. This leads to duplicate agent cards, duplicate speeches from the same state in a single round, and corrupted transcripts.
4. Deduplicating `valid` with `list(dict.fromkeys(...))` preserves order while eliminating duplicates.
5. If deduplication reduces the candidate count below `panel_size` (or `rebuttal_size`), remaining candidate states from `all_states` (or `panel_states`) must be appended to satisfy the requested panel size.
6. In `_select_reply_state:383`, returning a static string `"Tamil Nadu"` assumes `"Tamil Nadu"` is present in the council roster. If a custom configuration specifies states omitting `"Tamil Nadu"`, `reply_agent` is `None` and Round 3 fails.
7. Providing a dynamic fallback parameter `fallback_states: Optional[List[str]] = None` (passed as `selected_states or all_states` in `_run_pipeline`), and resolving `getattr(self.config, "council_states", None) or DEFAULT_COUNCIL_STATES`, guarantees that a valid, member state is selected regardless of roster configuration.

### 2.4 Logic Chain for BUG-12 (Frontend Connection Element & SSE Property Name)
1. `public/js/app.js` queries `document.getElementById("status-connection")` at line 306.
2. In `public/index.html`, only `<span class="status-item" id="status-model">model: n/a</span>` exists inside `.status-strip`.
3. Adding `<span class="status-item" id="status-connection">connecting...</span>` enables connection status reflection in the UI.
4. Backend `next_policy` broadcasts `{"query": policy_query}` under event `policy_summarizing`.
5. Frontend listener `app.js:2414` expects `data.policy`.
6. Broadcasting `{"query": policy_query, "policy": policy_query}` satisfies all client versions.
7. Updating `app.js:2414` to `showSummarizingState(data.policy || data.query)` ensures defensive parsing on the client.

---

## 3. Caveats

- **No Caveats.** Every finding has been verified by direct code inspection and AST/syntax validation.
- All proposed changes are strictly read-only within this Explorer turn. The exact file edits and regression test scripts are documented below for immediate implementation by the Worker.

---

## 4. Conclusion & Concrete Implementation Instructions

### Summary Table of Actionable Fixes

| Bug ID | Target File(s) | Line(s) | Fix Summary |
|---|---|---|---|
| **BUG-05** | `app/simulation/orchestrator.py` | 15, 56–60 | Import `normalize_round_number`; add `if not self.barrier:` guard returning normalized round dictionary. |
| **BUG-09** | `app/simulation/session_registry.py`<br>`app/main.py`<br>`app/simulation/orchestrator.py` | `session_registry.py:1–20`<br>`main.py:208, 273–289`<br>`orchestrator.py:103–113` | Add `current_task` & `cancel_task()` to `SessionBundle`; cancel and await previous task in `next_policy` before barrier reset; catch `CancelledError` in `run_council` without broadcasting error. |
| **BUG-11** | `app/simulation/orchestrator.py` | 245, 337–384 | Deduplicate via `dict.fromkeys` with padding in `_select_panel` & `_select_rebuttal_panel`; add dynamic fallback parameter & config resolution in `_select_reply_state`. |
| **BUG-12** | `public/index.html`<br>`app/main.py`<br>`public/js/app.js` | `index.html:56–58`<br>`main.py:283`<br>`app.js:2414` | Insert `<span class="status-item" id="status-connection">connecting...</span>` in `index.html`; broadcast `{"query": policy_query, "policy": policy_query}` in `main.py`; update `app.js` to `data.policy \|\| data.query`. |

---

### Step-by-Step Code Instructions for Worker

#### Step 1: Implement BUG-05 & BUG-11 in `app/simulation/orchestrator.py`

**Edit 1.1: Import `normalize_round_number`**
Line 15:
```python
<<<<
from app.simulation.round_barrier import RoundBarrier
====
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
>>>>
```

**Edit 1.2: Guard `mark_round_begun` against `NoneType` barrier**
Lines 56–60:
```python
<<<<
    def mark_round_begun(self, round_num: Any) -> Dict[str, Any]:
        res = self.barrier.mark_round_begun(round_num)
        if res.get("ok"):
            self.sse.notify_status(f"Round {res.get('round')} started.")
        return res
====
    def mark_round_begun(self, round_num: Any) -> Dict[str, Any]:
        if not self.barrier:
            round_id = normalize_round_number(round_num)
            if round_id is None:
                return {"ok": False, "round": None}
            self.sse.notify_status(f"Round {round_id} started.")
            return {"ok": True, "round": round_id}
        res = self.barrier.mark_round_begun(round_num)
        if res.get("ok"):
            self.sse.notify_status(f"Round {res.get('round')} started.")
        return res
>>>>
```

**Edit 1.3: Clean `asyncio.CancelledError` handling in `run_council` (BUG-09 support)**
Lines 103–113:
```python
<<<<
        try:
            await self._run_pipeline(story)
            return True
        except Exception as e:
            logger.error(f"Council deliberation encountered an error: {e}", exc_info=True)
            self.sse.broadcast("error", {"message": "Council deliberation encountered an error. Check settings and retry."})
            return False
        finally:
            self._run_driver = None
            self.state.release()
====
        try:
            await self._run_pipeline(story)
            return True
        except asyncio.CancelledError:
            logger.info("Council deliberation task was cancelled.")
            raise
        except Exception as e:
            logger.error(f"Council deliberation encountered an error: {e}", exc_info=True)
            self.sse.broadcast("error", {"message": "Council deliberation encountered an error. Check settings and retry."})
            return False
        finally:
            self._run_driver = None
            self.state.release()
>>>>
```

**Edit 1.4: Dynamic fallback in `_run_pipeline` call to `_select_reply_state` (BUG-11)**
Lines 245–246:
```python
<<<<
        reply_state_name = await self._select_reply_state(story, transcript, rebuttal_states)
====
        reply_state_name = await self._select_reply_state(story, transcript, rebuttal_states, selected_states or all_states)
>>>>
```

**Edit 1.5: Deduplicate and pad in `_select_panel`, `_select_rebuttal_panel`, and `_select_reply_state` (BUG-11)**
Lines 337–384:
```python
<<<<
    async def _select_panel(self, declarations: List[Dict[str, Any]], all_states: List[str], panel_size: int) -> tuple[List[str], List[str]]:
        messages, max_tokens = prompts.build_selection_prompt(declarations, all_states, panel_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("selected"), list):
                valid = [s for s in parsed["selected"] if s in all_states]
                if len(valid) >= 2:
                    selected = valid[:panel_size]
                    benched = [s for s in all_states if s not in selected]
                    return selected, benched
            raise ValueError("Malformed selection JSON")
        except Exception as e:
            logger.warning(f"Panel selection LLM failed; falling back to random: {e}")
            shuffled = list(all_states)
            random.shuffle(shuffled)
            selected = shuffled[:panel_size]
            benched = [s for s in all_states if s not in selected]
            return selected, benched

    async def _select_rebuttal_panel(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], panel_states: List[str], rebuttal_size: int) -> List[str]:
        messages, max_tokens = prompts.build_rebuttal_selection_prompt(story, transcript, panel_states, rebuttal_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("rebuttal_panel"), list):
                valid = [s for s in parsed["rebuttal_panel"] if s in panel_states]
                if len(valid) >= 2:
                    return valid[:rebuttal_size]
            raise ValueError("Malformed rebuttal panel JSON")
        except Exception as e:
            logger.warning(f"Rebuttal selection LLM failed; falling back to shuffle: {e}")
            shuffled = list(panel_states)
            random.shuffle(shuffled)
            return shuffled[:rebuttal_size]

    async def _select_reply_state(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], rebuttal_states: List[str]) -> str:
        messages, max_tokens = prompts.build_reply_selection_prompt(story, transcript, rebuttal_states)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and parsed.get("reply_state") in rebuttal_states:
                return parsed["reply_state"]
            raise ValueError("Malformed reply state JSON")
        except Exception as e:
            logger.warning(f"Reply selection LLM failed; using first rebuttal state: {e}")
            return rebuttal_states[0] if rebuttal_states else "Tamil Nadu"
====
    async def _select_panel(self, declarations: List[Dict[str, Any]], all_states: List[str], panel_size: int) -> tuple[List[str], List[str]]:
        messages, max_tokens = prompts.build_selection_prompt(declarations, all_states, panel_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("selected"), list):
                # Deduplicate while preserving order and validating against all_states
                valid = list(dict.fromkeys(s for s in parsed["selected"] if s in all_states))
                if len(valid) >= 2:
                    for s in all_states:
                        if len(valid) >= panel_size:
                            break
                        if s not in valid:
                            valid.append(s)
                    selected = valid[:panel_size]
                    benched = [s for s in all_states if s not in selected]
                    return selected, benched
            raise ValueError("Malformed selection JSON")
        except Exception as e:
            logger.warning(f"Panel selection LLM failed; falling back to random: {e}")
            shuffled = list(all_states)
            random.shuffle(shuffled)
            selected = shuffled[:panel_size]
            benched = [s for s in all_states if s not in selected]
            return selected, benched

    async def _select_rebuttal_panel(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], panel_states: List[str], rebuttal_size: int) -> List[str]:
        messages, max_tokens = prompts.build_rebuttal_selection_prompt(story, transcript, panel_states, rebuttal_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("rebuttal_panel"), list):
                # Deduplicate while preserving order and validating against panel_states
                valid = list(dict.fromkeys(s for s in parsed["rebuttal_panel"] if s in panel_states))
                if len(valid) >= 2:
                    for s in panel_states:
                        if len(valid) >= rebuttal_size:
                            break
                        if s not in valid:
                            valid.append(s)
                    return valid[:rebuttal_size]
            raise ValueError("Malformed rebuttal panel JSON")
        except Exception as e:
            logger.warning(f"Rebuttal selection LLM failed; falling back to shuffle: {e}")
            shuffled = list(panel_states)
            random.shuffle(shuffled)
            return shuffled[:rebuttal_size]

    async def _select_reply_state(
        self,
        story: Dict[str, Any],
        transcript: List[Dict[str, Any]],
        rebuttal_states: List[str],
        fallback_states: Optional[List[str]] = None,
    ) -> str:
        messages, max_tokens = prompts.build_reply_selection_prompt(story, transcript, rebuttal_states)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and parsed.get("reply_state") in rebuttal_states:
                return parsed["reply_state"]
            raise ValueError("Malformed reply state JSON")
        except Exception as e:
            logger.warning(f"Reply selection LLM failed; falling back to first available state: {e}")
            if rebuttal_states:
                return rebuttal_states[0]
            if fallback_states:
                return fallback_states[0]
            council_states = getattr(self.config, "council_states", None) or DEFAULT_COUNCIL_STATES
            return council_states[0] if council_states else "Tamil Nadu"
>>>>
```

---

#### Step 2: Implement Task Tracking in `app/simulation/session_registry.py` (BUG-09)

**Edit 2.1: Add `current_task` and `cancel_task` to `SessionBundle`**
Lines 1–20:
```python
<<<<
import time
from typing import Dict, Any, Optional
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier
from app.simulation.orchestrator import CouncilOrchestrator
from app.http.sse_manager import SseManager
from app.providers.base_driver import BaseLlmDriver

DEFAULT_SESSION_ID = "__default__"
DEFAULT_MAX_SESSIONS = 200


class SessionBundle:
    def __init__(self, sse_manager: SseManager, state: SimulationState, barrier: RoundBarrier, orchestrator: CouncilOrchestrator):
        self.sse_manager = sse_manager
        self.state = state
        self.barrier = barrier
        self.orchestrator = orchestrator
        self.last_used_at = time.time()
====
import asyncio
import time
from typing import Dict, Any, Optional
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier
from app.simulation.orchestrator import CouncilOrchestrator
from app.http.sse_manager import SseManager
from app.providers.base_driver import BaseLlmDriver

DEFAULT_SESSION_ID = "__default__"
DEFAULT_MAX_SESSIONS = 200


class SessionBundle:
    def __init__(self, sse_manager: SseManager, state: SimulationState, barrier: RoundBarrier, orchestrator: CouncilOrchestrator):
        self.sse_manager = sse_manager
        self.state = state
        self.barrier = barrier
        self.orchestrator = orchestrator
        self.current_task: Optional[asyncio.Task] = None
        self.last_used_at = time.time()

    def cancel_task(self):
        if self.current_task and not self.current_task.done():
            self.current_task.cancel()
            self.current_task = None
>>>>
```

**Edit 2.2: Ensure task cancellation on session eviction and `close_all`**
Lines 71–83:
```python
<<<<
            if oldest_key:
                old = self._sessions.pop(oldest_key)
                old.sse_manager.close_all("Session expired")

        new_bundle = self._create_bundle()
        self._sessions[user_id] = new_bundle
        return new_bundle

    def close_all(self):
        for bundle in self._sessions.values():
            bundle.sse_manager.close_all()
====
            if oldest_key:
                old = self._sessions.pop(oldest_key)
                old.cancel_task()
                old.sse_manager.close_all("Session expired")

        new_bundle = self._create_bundle()
        self._sessions[user_id] = new_bundle
        return new_bundle

    def close_all(self):
        for bundle in self._sessions.values():
            bundle.cancel_task()
            bundle.sse_manager.close_all()
>>>>
```

---

#### Step 3: Implement Concurrency Fix & SSE Property in `app/main.py` (BUG-09 & BUG-12)

**Edit 3.1: Assign task in `manual_trigger`**
Lines 207–209:
```python
<<<<
    asyncio.create_task(session.orchestrator.run_council(story, driver=sess_cfg["driver"]))
    return {"ok": True, "story": story}
====
    task = asyncio.create_task(session.orchestrator.run_council(story, driver=sess_cfg["driver"]))
    session.current_task = task
    return {"ok": True, "story": story}
>>>>
```

**Edit 3.2: Cancel active task in `next_policy` and include both `query` and `policy` in SSE**
Lines 273–289:
```python
<<<<
    if session.orchestrator.is_council_running():
        # If the previous council was waiting at a barrier for user input, reset and allow the new simulation to proceed
        if session.orchestrator.barrier and session.orchestrator.barrier.round_begin_waiters:
            session.orchestrator.barrier.reset()
            session.orchestrator.state.release()
            await asyncio.sleep(0.05)
        else:
            return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress. Let it finish before starting another."})

    async def _run_flow():
        session.sse_manager.broadcast("policy_summarizing", {"query": policy_query})
        story = await session.orchestrator.summarise_policy(policy_query, driver=run_driver)
        if story:
            await session.orchestrator.run_council(story, driver=run_driver)

    asyncio.create_task(_run_flow())
    return {"ok": True, "started": True}
====
    if session.orchestrator.is_council_running():
        # If the previous council was waiting at a barrier for user input, cancel active task, reset and allow the new simulation to proceed
        if session.orchestrator.barrier and session.orchestrator.barrier.round_begin_waiters:
            if hasattr(session, "current_task") and session.current_task and not session.current_task.done():
                session.current_task.cancel()
                try:
                    await session.current_task
                except (asyncio.CancelledError, Exception):
                    pass
            session.orchestrator.barrier.reset()
            session.orchestrator.state.release()
            await asyncio.sleep(0.05)
        else:
            return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress. Let it finish before starting another."})

    async def _run_flow():
        try:
            session.sse_manager.broadcast("policy_summarizing", {"query": policy_query, "policy": policy_query})
            story = await session.orchestrator.summarise_policy(policy_query, driver=run_driver)
            if story:
                await session.orchestrator.run_council(story, driver=run_driver)
        except asyncio.CancelledError:
            pass

    task = asyncio.create_task(_run_flow())
    session.current_task = task
    return {"ok": True, "started": True}
>>>>
```

---

#### Step 4: Add `#status-connection` to `public/index.html` (BUG-12)

Lines 56–58:
```html
<<<<
          <div class="status-strip" aria-live="polite">
            <span class="status-item" id="status-model">model: n/a</span>
          </div>
====
          <div class="status-strip" aria-live="polite">
            <span class="status-item" id="status-connection">connecting...</span>
            <span class="status-item" id="status-model">model: n/a</span>
          </div>
>>>>
```

---

#### Step 5: Defensive Client Parsing in `public/js/app.js` (BUG-12)

Line 2414:
```javascript
<<<<
      showSummarizingState(data.policy);
====
      showSummarizingState(data.policy || data.query);
>>>>
```

---

## 5. Verification Method

To independently verify all 4 bug resolutions, the Worker must execute both unit tests and regression assertions.

### 5.1 Verification Test Script (`tests/test_m1_explorer3_regression.py`)

Create this regression test file in `tests/test_m1_explorer3_regression.py`:

```python
import asyncio
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.simulation.orchestrator import CouncilOrchestrator
from app.providers.mock_driver import MockDriver
from app.http.sse_manager import SseManager
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier
from app.config import settings


# ─────────────────────────────────────────────────────────────────────────────
# BUG-05 Verification: mark_round_begun when enable_barrier=False
# ─────────────────────────────────────────────────────────────────────────────
def test_bug05_mark_round_begun_disabled_barrier():
    sse = SseManager()
    driver = MockDriver()
    orch = CouncilOrchestrator(
        config=settings,
        driver=driver,
        sse_manager=sse,
        enable_barrier=False,
    )
    assert orch.barrier is None

    # Should not raise AttributeError: 'NoneType' object has no attribute 'mark_round_begun'
    res0 = orch.mark_round_begun(0)
    assert res0 == {"ok": True, "round": 0}

    res1 = orch.mark_round_begun("1")
    assert res1 == {"ok": True, "round": 1}

    res_invalid = orch.mark_round_begun("invalid_round")
    assert res_invalid == {"ok": False, "round": None}


# ─────────────────────────────────────────────────────────────────────────────
# BUG-11 Verification: Deduplication in _select_panel and _select_rebuttal_panel
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug11_state_selection_deduplication():
    sse = SseManager()
    all_states = ["Delhi", "Punjab", "Tamil Nadu", "Maharashtra", "Kerala", "Gujarat"]

    class DuplicateMockDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            prompt = " ".join(m.get("content", "") for m in messages).lower()
            if "select the top" in prompt:
                # Deliberately return duplicates
                return '{"selected": ["Delhi", "Delhi", "Punjab", "Punjab", "Tamil Nadu"]}'
            if "rebuttal round" in prompt:
                # Deliberately return duplicates
                return '{"rebuttal_panel": ["Delhi", "Delhi", "Punjab"]}'
            return super()._determine_response(messages)

    orch = CouncilOrchestrator(
        config=settings,
        driver=DuplicateMockDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # Test _select_panel
    selected, benched = await orch._select_panel([], all_states, panel_size=4)
    assert len(selected) == len(set(selected)), f"Duplicates in selected: {selected}"
    assert set(selected).isdisjoint(set(benched)), "Overlap between selected and benched"

    # Test _select_rebuttal_panel
    rebuttal = await orch._select_rebuttal_panel({}, [], selected, rebuttal_size=2)
    assert len(rebuttal) == len(set(rebuttal)), f"Duplicates in rebuttal: {rebuttal}"


# ─────────────────────────────────────────────────────────────────────────────
# BUG-11 Verification: Dynamic fallback in _select_reply_state
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug11_reply_state_dynamic_fallback():
    sse = SseManager()

    class FailingDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            return "not valid json"

    # Custom config with states not including "Tamil Nadu"
    custom_settings = type("Config", (), {"council_states": ["Goa", "Sikkim"], "panel_size": 2, "rebuttal_size": 1})()
    orch = CouncilOrchestrator(
        config=custom_settings,
        driver=FailingDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # Should fall back to provided fallback_states or config states, NOT hardcoded "Tamil Nadu"
    reply_state = await orch._select_reply_state({}, [], rebuttal_states=[], fallback_states=["Goa"])
    assert reply_state == "Goa"


# ─────────────────────────────────────────────────────────────────────────────
# BUG-09 Verification: next_policy cancels active stalled simulation task
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug09_concurrency_barrier_reset_cancels_previous_task():
    client = TestClient(app)
    # Start policy simulation via /api/next
    res = client.post("/api/next", json={"query": "Solar energy subsidy reform"})
    assert res.status_code == 200
    assert res.json()["started"] is True

    # Give orchestrator time to start and hit Round 0 barrier
    await asyncio.sleep(0.1)

    from app.main import session_registry
    bundle = session_registry.default_session
    old_task = bundle.current_task
    assert old_task is not None

    # Trigger second policy while first is waiting at Round 0 barrier
    res2 = client.post("/api/next", json={"query": "Agricultural power tariff waiver"})
    assert res2.status_code == 200
    assert res2.json()["started"] is True

    # Old task must be cancelled
    assert old_task.done() or old_task.cancelled()
    new_task = bundle.current_task
    assert new_task is not old_task


# ─────────────────────────────────────────────────────────────────────────────
# BUG-12 Verification: DOM element and SSE policy_summarizing properties
# ─────────────────────────────────────────────────────────────────────────────
def test_bug12_dom_element_and_sse_properties():
    with open("public/index.html", "r", encoding="utf-8") as f:
        html = f.read()
    assert 'id="status-connection"' in html

    # Verify SSE broadcast payload in app/main.py contains both 'query' and 'policy'
    with open("app/main.py", "r", encoding="utf-8") as f:
        main_code = f.read()
    assert '"policy": policy_query' in main_code
    assert '"query": policy_query' in main_code
```

### 5.2 Command Execution

Run:
```powershell
pytest -v tests/test_m1_explorer3_regression.py
```
Expected output:
```text
tests/test_m1_explorer3_regression.py::test_bug05_mark_round_begun_disabled_barrier PASSED
tests/test_m1_explorer3_regression.py::test_bug11_state_selection_deduplication PASSED
tests/test_m1_explorer3_regression.py::test_bug11_reply_state_dynamic_fallback PASSED
tests/test_m1_explorer3_regression.py::test_bug09_concurrency_barrier_reset_cancels_previous_task PASSED
tests/test_m1_explorer3_regression.py::test_bug12_dom_element_and_sse_properties PASSED
```

### 5.3 Invalidation Conditions
- Any occurrence of `AttributeError: 'NoneType' object has no attribute 'mark_round_begun'` when `enable_barrier=False`.
- Any concurrent execution of two deliberation pipelines on the same session bundle.
- Any presence of duplicate state names in `selected` or `rebuttal_panel`.
- Any `None` resolution of `reply_agent` when custom states omit "Tamil Nadu".
- Missing `#status-connection` in `public/index.html`.
