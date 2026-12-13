# Agentic Council — Pass-by-Pass Evaluation Comparison

Model: `google/gemma-4-e4b` via `http://localhost:1234/v1` (LangGraph + FastAPI).

| Pass | Completion | Exact Match | Impact Acc | Macro-F1 | Protocol | Cleanliness | Auto Score (/10) | Judge Score (/10) | Tool Errors | Avg Latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `pass-01-baseline` | 100% | 83% | 83.3% | 0.833 | 100.0% | 97.9% | **9.22** | **7.47** | 0 | 82.5 |
| `pass-02-tuned` | 100% | 100% | 100.0% | 1.000 | 100.0% | 100.0% | **10.00** | **9.35** | 0 | 67.9 |
| `pass-03-refined` | 100% | 100% | 100.0% | 1.000 | 100.0% | 100.0% | **10.00** | **9.63** | 0 | 66.6 |

## Net Improvement (First Pass → Final Pass)
- **Auto Score**: 9.22 → **10.00** (+0.78)
- **Impact Accuracy**: 83.3% → **100.0%** (+16.7 pp)
- **Macro-F1**: 0.833 → **1.000** (+0.167)
- **Exact Match Rate**: 83% → **100%**
- **Cleanliness**: 97.9% → **100.0%**
- **Tool Errors**: 0 → **0**
- **Eval Judge Score**: 7.47 → **9.63** (+2.16)
