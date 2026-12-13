# Agentic Council — Policy-Depth & Moderator-Selection Evaluation

Model: `google/gemma-4-e4b` via `http://localhost:1234/v1` · 5 realistic national policy bills · 8 states → top-4 opening panel → top-3 rebuttals.

| Pass | Agent Auto | Mod Auto | Policy Grounding | Clear Stand | Core Unassessed | Selection Prec | Mandate Spec | Judge Agent | Judge Mod | Judge Overall | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `pass-01-baseline` | **8.31** | **8.14** | 84.0% | 72.5% | 21.0% | 80.0% | 54.0% | 7.03 | 7.05 | **7.04** | 105.8s |
| `pass-02-tuned` | **9.92** | **7.80** | 97.3% | 100.0% | 0.0% | 60.0% | 80.0% | 9.30 | 7.60 | **8.45** | 151.3s |
| `pass-03-refined` | **9.96** | **8.62** | 98.7% | 100.0% | 0.0% | 80.0% | 84.0% | 9.67 | 9.23 | **9.45** | 156.5s |
| `pass-04-rag` | **9.84** | **9.30** | 96.0% | 100.0% | 0.0% | 85.0% | 96.0% | 9.65 | 9.50 | **9.58** | 163.8s |
