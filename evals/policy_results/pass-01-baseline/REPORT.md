# Policy Eval Pass 1 (Baseline) — Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Benchmark**: 5 realistic national policy bills (8 states → top-4 openings → top-3 rebuttals)
- **Automated Scores**: Agent **8.31/10**, Moderator **8.14/10**, Overall **8.22/10**
  - Policy Grounding: `84.0%` · Sector Specificity: `69.3%` · Clear Stand: `72.5%` · Core Unassessed Cop-outs: `21.0%`
  - Selection Precision: `80.0%` · Mandate Specificity: `54.0%` · Avg Latency: `105.8s`
- **Eval Judge Scores**: Agent **7.03/10**, Moderator **7.05/10**, Overall **7.04/10**

## Root-Cause Diagnosis
1. **State agents blind to their own sectors in Round 0 (`build_impact_prompt`)**: `build_impact_prompt` omitted the state's economic profile (`focus`, `stance`) and told states to answer `UNASSESSED` if not explicitly named. As a result, Karnataka said `UNASSESSED` on semiconductors, UP said `UNASSESSED` on MSP, West Bengal & Maharashtra said `UNASSESSED` on coal/carbon cess, Assam missed the refinery cess on E20, and Delhi missed the Rs 30,000 crore metro grant cut.
2. **Cookie-cutter declarations (`digital-gig-labor-code`)**: All 8 states returned nearly identical 1-line `POSITIVE` statements without differentiating startup/compliance burdens vs worker-welfare gains vs low sector exposure.
3. **Moderator selection & mandate depth (`moderator_graph.py`)**: Moderator did not deeply analyze state declarations to advance the highest-stakes opposing states (e.g. 50% precision on `agri-msp-export-bill`, selecting Kerala on `coal-carbon-cess-reform`), and opening/rebuttal mandates (`54%` specificity) never named the specific state conflicts surfaced in council messages.
