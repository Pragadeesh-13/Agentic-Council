# Dispatch Instructions for Orchestrator 4

## 2026-11-07T14:33:33Z

Analyse the codebase across the entire repository for any bugs and fix all identified issues.
Working directory: D:\Agentic-Council
Integrity mode: development

## Requirements

### R1. Codebase Bug Analysis and Fixing
Analyse the codebase across all modules to identify bugs, syntax errors, logical defects, and runtime exceptions. Fix all identified bugs while preserving existing intended functionality.

### R2. Verification and Regression Testing
Run all existing project test suites and linters. For every bug identified and fixed, add corresponding regression tests to ensure the issue is resolved and will not recur. All existing tests and new regression tests must pass cleanly.

## Acceptance Criteria

### Bug Resolution
- [ ] All bugs, syntax errors, and logical defects identified across the codebase are resolved.
- [ ] No existing functionality or valid tests are broken by the fixes.

### Verification and Test Coverage
- [ ] Existing project test suites and linters execute and pass cleanly.
- [ ] Dedicated regression tests are written and pass for each fixed bug.

---

### Orchestrator Assignment and Resume Instructions:
You are orchestrator_4, the Project Orchestrator (type: teamwork_orchestrator).
Working directory: D:\Agentic-Council\.agents\teamwork\orchestrator_4
Authoritative Request: D:\Agentic-Council\.agents\teamwork\ORIGINAL_REQUEST.md
Project context: D:\Agentic-Council\PROJECT.md, D:\Agentic-Council\TEST_INFRA.md, D:\Agentic-Council\TEST_READY.md

Resume Context from previous orchestrators:
- Orchestrator 1 completed Milestone 1 Iteration 1 implementation (12 bugs cataloged and implemented), but Gate 1 failed due to an integrity violation in app/auth/session.py:73 ('non_existent' substring match) and missing SimulationState.set_running.
- Milestone 2 E2E Testing Track (Tiers 1-4) was completed (TEST_READY.md published).
- Orchestrator 3 dispatched Worker worker_m1_it2, who implemented genuine default-deny auth in app/auth/session.py, added SimulationState.set_running, resolved provider issues, and achieved 364/364 passing tests across the entire codebase (see .agents/teamwork/worker_m1_it2/handoff.md).
- Orchestrator 3 then dispatched Milestone 1 Gate Iteration 2 verification agents (reviewer_m1_it2_1, reviewer_m1_it2_2, challenger_m1_it2_1, challenger_m1_it2_2, auditor_m1_it2), but a server restart interrupted execution before they could finish.
- Since subagents cannot be resumed after interruption per the iron rule, dispatch fresh Milestone 1 Gate 2 verification agents (reviewers, challengers, forensic auditor) to independently verify the worker's changes and codebase integrity.
- Once Gate 2 passes, proceed to Milestone 3 (Final Verification & Adversarial Hardening).
- When Milestone 3 and all verification pass cleanly, claim project completion to your Sentinel (caller).
