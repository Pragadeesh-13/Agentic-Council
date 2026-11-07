# TEST READY — Agentic Council E2E Test Suite

**Published Date**: 2026-11-06T21:25:00Z  
**Author**: Test Writer M2  
**Test Suite Path**: `tests/test_e2e_scenarios.py`  
**Configuration File**: `pytest.ini`

---

## 1. Test Runner & Execution Commands

### Primary E2E Test Suite Runner
```powershell
pytest -v tests/test_e2e_scenarios.py
```

### Full Repository Test Suite Runner
```powershell
pytest -v
```

### Targeted Tier Execution
```powershell
# Tier 1: Feature Coverage
pytest -v tests/test_e2e_scenarios.py::TestTier1FeatureCoverage

# Tier 2: Boundary & Corner Cases
pytest -v tests/test_e2e_scenarios.py::TestTier2BoundaryCornerCases

# Tier 3: Cross-Feature Combinations
pytest -v tests/test_e2e_scenarios.py::TestTier3CrossFeatureCombinations

# Tier 4: Real-World Scenarios
pytest -v tests/test_e2e_scenarios.py::TestTier4RealWorldScenarios
```

---

## 2. Test Suite Architecture & Infrastructure

### `pytest.ini` Configuration
`pytest.ini` has been authored and placed at the repository root (`D:\Agentic-Council\pytest.ini`) with:
```ini
[pytest]
testpaths = tests
asyncio_mode = strict
```

### Deprecation Warning Fix
- **File**: `tests/test_api_endpoints.py:109`
- **Resolution**: Replaced deprecated per-request `cookies={"__session": ...}` parameter with persistent client cookie initialization `fresh_client.cookies.set("__session", "token_alice")`. Deprecation warning completely resolved with zero warnings emitted from project test code.

---

## 3. Test Tier Summary Table

| Tier | Category | Scope & Methodology | Test Count | Current Pass | Current Fail (Pending M1 Fixes) |
|:----:|:---------|:---------------------|:----------:|:------------:|:-------------------------------:|
| **Tier 1** | Feature Coverage | Isolated representative inputs covering BUG-01 through BUG-12 | 60 | 38 | 22 |
| **Tier 2** | Boundary & Corner Cases | Null safety, empty strings, missing fields, malformed JSON, trailing slashes, unusual inputs | 60 | 29 | 31 |
| **Tier 3** | Cross-Feature Combinations | Pairwise interaction testing across interrelated subsystems | 8 | 2 | 6 |
| **Tier 4** | Real-World Application Scenarios | Complete end-to-end deliberation lifecycles, authentication, fault injection, driver normalization | 5 | 1 | 4 |
| **Total** | **Comprehensive E2E Suite** | **All 4 Tiers** | **133** | **70** | **63** |

*Note: The 63 failing tests are non-facade, high-fidelity requirement tests verifying the exact contracts for BUG-01 to BUG-12. As Worker M1 implements the bug fixes in the codebase, these tests will transition from FAIL to PASS, reaching 100% pass rate in Milestone 3.*

---

## 4. Feature Coverage Matrix (BUG-01 to BUG-12)

| # | Feature / Bug Contract | Source | Tier 1 Tests | Tier 2 Tests | Tier 3 Tests | Tier 4 Scenarios |
|---|------------------------|--------|:------------:|:------------:|:------------:|:----------------:|
| 1 | **BUG-01: Provider Base URL Fallback & Resolution** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 1 |
| 2 | **BUG-02: `create_driver` Multi-Provider Instantiation** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenarios 1, 4 |
| 3 | **BUG-03: Anthropic Driver Endpoint & Content Extraction** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 4 |
| 4 | **BUG-04: KeyVault Null Safety & Encryption** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenarios 1, 2, 3 |
| 5 | **BUG-05: Simulation Orchestrator Barrier NoneType Safety** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenarios 3, 5 |
| 6 | **BUG-06: Prompt Template Clean Interpolation** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 1 |
| 7 | **BUG-07: Login `idToken` Contract & Session Preservation** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 2 |
| 8 | **BUG-08: HTTP 400 on Malformed & Non-Dict POST Requests** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 3 |
| 9 | **BUG-09: Simulation Concurrency & Task Cancellation** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenarios 1, 3 |
| 10 | **BUG-10: SessionGuard Trailing Slash Path Normalization** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 2 |
| 11 | **BUG-11: State Selection Deduplication & Roster Fallback** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 5 |
| 12 | **BUG-12: Frontend `#status-connection` & SSE Property** | `PROJECT.md` §Contracts | 5 | 5 | ✓ | Scenario 5 |

---

## 5. Escalated Implementation Defects (For Worker M1)

The following defect triggers were confirmed via executable test failures in `tests/test_e2e_scenarios.py`:

1. **BUG-01 (`app/main.py:334-336, 243-245, 363`)**:
   - `POST /api/config` retains previous provider's `baseUrl` when switching providers without `baseUrl`.
   - *Test Failure*: `AssertionError: assert 'https://openrouter.ai/api/v1' == 'http://localhost:1235/v1'`.
2. **BUG-02 (`app/providers/anthropic_driver.py:59`, `app/providers/mock_driver.py:9`)**:
   - `create_driver("anthropic")` and `create_driver("mock")` raise `TypeError: BaseLlmDriver.__init__() got multiple values for keyword argument 'provider'`.
3. **BUG-03 (`app/providers/anthropic_driver.py:80, 92-95`)**:
   - Anthropic driver ignores call option `baseUrl` and only parses `blocks[0]`, dropping valid text when preceded by thinking blocks or spread across multiple blocks.
4. **BUG-04 (`app/auth/key_vault.py:47-48`)**:
   - `KeyVault.put` crashes with `AttributeError: 'NoneType' object has no attribute 'strip'` when `model` or `apiKey` is `None`.
5. **BUG-05 (`app/simulation/orchestrator.py:57`)**:
   - `mark_round_begun` crashes with `AttributeError: 'NoneType' object has no attribute 'mark_round_begun'` when `enable_barrier=False`.
6. **BUG-06 (`app/prompts/council_prompts.py:44`)**:
   - User prompt formats literal `${title}\n${desc}`, producing `"Policy: $..."`.
7. **BUG-07 (`app/main.py:420`)**:
   - `/api/auth/login` omits `idToken` in JSON body, breaking frontend `localStorage` persistence.
8. **BUG-08 (`app/main.py:214, 385, 404, 427`)**:
   - POST endpoints crash with unhandled 500 on malformed JSON or JSON non-dicts instead of returning 400 Bad Request.
9. **BUG-09 (`app/main.py:276-278`)**:
   - Barrier reset in `next_policy` unblocks waiters without cancelling active tasks, allowing concurrent simulation pipelines on the same session.
10. **BUG-10 (`app/auth/session.py:57`)**:
    - `is_protected_path` lacks trailing slash normalization, causing `/api/health/` and `/api/auth/login/` to fail public matching and return 401.
11. **BUG-11 (`app/simulation/orchestrator.py:343-345, 383`)**:
    - `_select_panel` does not deduplicate state names; `_select_reply_state` hardcodes fallback to `"Tamil Nadu"`.
12. **BUG-12 (`public/index.html:56-58`, `app/main.py:283`)**:
    - Missing `#status-connection` element in `index.html`; SSE `policy_summarizing` emits `query` instead of `policy`.

---

## 6. Verification Status

- [x] `pytest.ini` created and active.
- [x] Deprecation warning in `tests/test_api_endpoints.py:109` resolved.
- [x] 133 comprehensive E2E tests authored in `tests/test_e2e_scenarios.py` across 4 tiers.
- [x] Test suite executed cleanly via `pytest -v tests/test_e2e_scenarios.py` without syntax errors, import errors, or collection failures.
- [x] All 12 bugs cataloged and ready for Worker M1 resolution.
