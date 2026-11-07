# E2E Test Infra: Agentic Council

## Test Philosophy
- Opaque-box, requirement-driven. No dependency on implementation design.
- Methodology: Category-Partition + Boundary Value Analysis + Pairwise Combinatorial + Real-World Scenarios.

## Feature Inventory
| # | Feature / Bug | Source (requirement) | Tier 1 | Tier 2 | Tier 3 |
|---|---------------|---------------------|:------:|:------:|:------:|
| 1 | BUG-01: Provider Base URL Fallback & Resolution | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 2 | BUG-02: `create_driver` Multi-Provider Instantiation | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 3 | BUG-03: Anthropic Driver Endpoint & Content Extraction | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 4 | BUG-04: KeyVault Null Safety & Encryption | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 5 | BUG-05: Simulation Orchestrator Barrier NoneType Safety | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 6 | BUG-06: Prompt Template Clean Interpolation | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 7 | BUG-07: Login `idToken` Contract & Session Preservation | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 8 | BUG-08: HTTP 400 on Malformed & Non-Dict POST Requests | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 9 | BUG-09: Simulation Concurrency & Task Cancellation | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 10 | BUG-10: SessionGuard Trailing Slash Path Normalization | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 11 | BUG-11: State Selection Deduplication & Roster Fallback | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |
| 12 | BUG-12: Frontend `#status-connection` & SSE Property | ORIGINAL_REQUEST §R1 | 5 | 5 | ✓ |

## Test Architecture
- Test runner: `pytest`
- Execution: `pytest -v`
- Pass/Fail semantics: Exit code 0, 0 failures, 0 errors, no unhandled deprecation warnings.
- Test paths: `tests/`

## Real-World Application Scenarios (Tier 4)
| # | Scenario | Features Exercised | Complexity |
|---|----------|--------------------|------------|
| 1 | Multi-Provider Switch & Deliberation Lifecycle | BUG-01, BUG-02, BUG-04, BUG-06, BUG-09 | High |
| 2 | Session Authentication, Vault Storage & Token Headers | BUG-04, BUG-07, BUG-10 | Medium |
| 3 | Fault Injection: Malformed JSON, Null Fields, Barrier Reset | BUG-04, BUG-05, BUG-08, BUG-09 | High |
| 4 | Anthropic Driver Endpoint Normalization & Content Parsing | BUG-02, BUG-03 | Medium |
| 5 | Dynamic Custom State Simulation & Roster Deduplication | BUG-05, BUG-11, BUG-12 | Medium |

## Coverage Thresholds
- Tier 1: ≥5 test cases per feature (happy path / isolated feature behavior)
- Tier 2: ≥5 test cases per feature (boundaries, nulls, empty inputs, edge cases)
- Tier 3: Pairwise coverage across major feature pairs
- Tier 4: ≥5 realistic application scenarios
