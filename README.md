# Agentic Council — Multi-Agent Federal Policy Deliberation Platform

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-46E3B7?style=for-the-badge&logo=render&logoColor=white)](https://agentic-council.onrender.com)
[![Watch Full Demo Video](https://img.shields.io/badge/YouTube-Watch%20Demo%20Video-red?style=for-the-badge&logo=youtube)](https://youtu.be/eq6kSK9gmZo)

Agentic Council is an asynchronous simulation platform built with Python (FastAPI, LangGraph, AsyncIO, Uvicorn) that models multi-agent federal council deliberations on national public policy proposals. The system orchestrates autonomous state delegates with distinct economic profiles, regional interests, and political alignments through moderator-directed council tool calls, producing real-time streamed arguments, interactive visual maps, and quantitative economic verdicts.

> 🌐 **Live Demo**: [https://agentic-council.onrender.com](https://agentic-council.onrender.com)  
> 📺 **Full Video Walkthrough**: [Watch the complete 7-minute deliberation simulation on YouTube (https://youtu.be/eq6kSK9gmZo)](https://youtu.be/eq6kSK9gmZo)

---

## Engineering and evaluation

- LangGraph moderator chooses council tasks and participants through native tool calls; delegates execute concurrently with bounded concurrency.
- Users approve later phases through round-start controls. Sessions retain separate state, credentials and streamed transcripts.
- A visible browser recorder measures live completion, participation, tool results, latency and impact-label accuracy on fictional policy briefs.
- Controlled offline experiments measure fault handling and paired serial/parallel scheduling. Scripted outputs are excluded from model-quality scores.

Evaluation results are generated from recorded runs rather than inferred from test counts. See [the evaluation protocol](evals/README.md) for dataset definitions, reproducible commands, artifact formats and limits on resume claims.

---

## Overview & Deliberation Walkthrough

> 🌐 **Live Application**: [https://agentic-council.onrender.com](https://agentic-council.onrender.com)  
> 🎬 **Watch the full run**: [YouTube Full Video Demo](https://youtu.be/eq6kSK9gmZo)

Agentic Council uses a moderator to direct deliberation. The walkthrough below illustrates a typical set of stages; the moderator chooses the actual tasks and follow-ups.

### 1. Policy Ingestion & Configuration
![Policy Configuration & Ingestion](assets/demo/01-policy-setup.gif)
> **Delegation Setup**: Select cloud providers or local inference engines (e.g. LM Studio with `qwen2.5-3b`), enter unstructured policy proposals (such as the *National E20 Fuel Mandate*), and initiate automatic policy summarization and intent extraction.

---

### 2. Round 0: Impact Declarations
![Round 0 Impact Declarations](assets/demo/02-round0-impact-declarations.gif)
> **Initial Impact Declarations**: All participating state council delegations independently evaluate immediate economic, fiscal, and regulatory consequences on their primary industries, triggering real-time state highlighting on the national Leaflet map.

---

### 3. Round 1: Opening Statements & Moderator Selection
![Round 1 Opening Statements](assets/demo/03-round1-opening-statements.gif)
> **Chamber Selection**: The AI moderator reviews all state declarations, selects the top 5 most affected states for the primary deliberation chamber (benching lower-impact states), and delegates present formal opening positions in parallel.

---

### 4. Round 2: Cross-Examination & Streaming Reasoning
![Round 2 Cross-Examination](assets/demo/04-round2-rebuttals-reasoning.gif)
> **Direct Rebuttals & Reasoning**: Opposing state delegations challenge specific claims from other states (e.g. agrarian vs industrial priorities). Users can inspect real-time streaming thought processes and chain-of-thought traces as delegates formulate counter-arguments.

---

### 5. Round 3: Right of Reply
![Round 3 Right of Reply](assets/demo/05-round3-right-of-reply.gif)
> **Targeted Defense**: The moderator detects the most criticized state (Punjab) and grants it the floor for a focused strategic defense and final policy clarification.

---

### 6. Round 4: Synthesis, Economic Verdict & Regional Heatmap
![Round 4 Synthesis and Economic Verdict](assets/demo/06-round4-verdict-heatmap.gif)
> **Council Verdict & Geospatial Heatmap**: The moderator synthesizes the debate, determines winner and loser classifications, and projects a comprehensive positive (green) and negative (red) economic impact heatmap across Indian states.

---

## Moderator orchestration

Each policy run creates a fresh LangGraph supervisor. The latest [five-pass evaluation](EVALUATION.md) records all 30 browser runs, tuning history, scores and remaining factuality defects. The session moderator uses native model tool calls to choose the next work, participants, and assignment:

- Phase-specific native tools (`run_declaration_council`, `run_opening_council`, `run_rebuttal_council`, `run_reply_council`) launch council subgraphs. LangGraph `Send` dispatches state delegates concurrently, and joins their completed evidence before returning a tool result.
- `publish_verdict(summary, positive, negative)` ends the graph with the moderator's synthesis. Every configured state must have contributed an impact declaration, and impact lists must contain valid, unique, nonoverlapping states.

The graph loops from moderator to tools and back to moderator until a verdict is published. The moderator chooses participants and assignments within phase and panel limits. Mixed-impact deliberations require openings and rebuttals; one reply is optional. Explicitly neutral/unassessed declarations can permit a short verdict, with a remaining formatter/detector mismatch documented in EVALUATION.md. Completed phases cannot repeat. Independent council calls in one model response run concurrently against the same evidence snapshot, within aggregate participant limits. Model-visible context uses bounded excerpts; complete public traces remain available for audit. Round-completion events are independent of optional standalone model summaries (`ROUND_SUMMARIES=false` by default). Dependent work waits for the next moderator decision. The familiar rounds below illustrate a typical debate, rather than a prescribed sequence.

The first council phase starts with Begin Simulation. Later moderator-selected phases emit `round_ready` and wait for the user to click **Begin next round**, including before the verdict. Independent councils selected together share one phase approval and then execute in parallel. There are no speech delays, verdict timers, or artificial assessment holds. FastAPI, policy intake, session credentials, history, stop controls, and SSE remain in place. Council IDs are allocated dynamically; clients should use event labels rather than assume that verdict is always round 4. `POST /api/round/begin` releases only the currently pending phase in that session. Wrong or future round IDs cannot pre-approve work. Pending phase controls are replayed when SSE reconnects. Set `USER_ROUND_CONTROL=false` for unattended execution.

OpenAI-compatible providers and Anthropic use their native tool protocols through the existing driver layer. The selected model must support tool calling; unsupported responses fail explicitly. The mock provider supplies a deterministic offline moderator for tests. Delegates keep their existing persona prompts and streamed public responses.

Each moderator decision receives current coverage and remaining-budget feedback. While declarations are missing, only declaration tasks are offered; missing state names are returned in validation errors. Invalid tool arguments return errors to the moderator for correction. Decision limits and a shared worker concurrency limit bound execution; delegate failures fail the run instead of becoming invented evidence. Stopping a run cancels the graph and its workers. Graph state is held in memory for each run and is isolated by session; process restart recovery and durable graph checkpoints are not implemented.

| Setting | Default | Purpose |
|---|---|---|
| `USER_ROUND_CONTROL` | `true` | Wait for a user click before each phase after the first |
| `MODERATOR_MAX_STEPS` | `16` | Maximum moderator decisions, including corrections and verdict |
| `COUNCIL_CONCURRENCY` | `6` | Maximum active delegates across all council calls in a run |
| `PANEL_SIZE` | `5` | Suggested opening panel size for the moderator |
| `REBUTTAL_SIZE` | `3` | Suggested rebuttal panel size for the moderator |

## System Architecture

```
Agentic-Council/
├── app/
│   ├── auth/           # Credential vault, HMAC-signed cookies, and session guard
│   ├── http/           # Server-Sent Events (SSE) broadcast engine and client registry
│   ├── personas/       # State persona profiles, geopolitical interests, and alliances
│   ├── prompts/        # Deliberation, cross-examination, and verdict prompt templates
│   ├── providers/      # OpenRouter, OpenAI, Anthropic, Groq, LM Studio/Ollama, and Mock drivers
│   ├── simulation/     # LangGraph moderator, parallel council subgraphs, and session state
│   ├── utils/          # Thought buffer parsing, content sanitization, and JSON extraction
│   ├── config.py       # Pydantic settings schema and environment parsing
│   └── main.py         # FastAPI application exposing REST and SSE streaming endpoints
├── public/             # Responsive web UI (desktop + mobile), auth pages, themes, and India GeoJSON map
├── evals/              # Evaluation runner, scoring, fault injection and reports
├── tests/              # Small evaluator correctness checks
├── run.py              # Application launch entry point
├── requirements.txt    # Project runtime dependencies
└── .env.example        # Environment variable configuration template
```

---

## Key Features

- **Asynchronous Deliberation Pipeline**: Built on Python `asyncio` with barrier synchronization (`RoundBarrier`) and per-run cancellation tokens ensuring deterministic turn progression and clean `/api/stop` teardown across concurrent agents.
- **Multi-Provider LLM Integration**: Pluggable provider architecture supporting OpenRouter, OpenAI, Anthropic, Groq, local inference engines (LM Studio and Ollama via OpenAI-compatible APIs or Cloudflare tunnels), and deterministic mock drivers.
- **Real-Time Streaming**: Server-Sent Events (SSE) engine broadcasting live agent thoughts, argument tokens, and consensus updates directly to the client interface, with automatic non-streaming fallback if a stream returns empty.
- **Simulation Replay & Lifecycle Controls**: Supports instant simulation stop, fresh **New Sim** reset, and up to 100 saved policy runs per user (synced across local storage and Firestore) with full stage-by-stage restoration.
- **Secure Key Management**: Client-provided API credentials are protected via per-session isolation (`KeyVault`) and HMAC-SHA256 signed cookies.
- **Flexible Authentication**: Configurable authentication supporting standard credentials, `optional` / `open` guest modes, and Firebase / Google OAuth integration.
- **Responsive Theme-Aware Interface**: Light and dark themes, desktop viewport-responsive scaling, and a 3-tab mobile layout (`Model & Policy`, `Map`, `Session & Council`) with viewport-locked internal scrolling.

---

## Getting Started

### Prerequisites

- Python 3.11 or higher (verified on Python 3.14)
- Git

### Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/Pragadeesh-13/Agentic-Council.git
   cd Agentic-Council
   ```

2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # Linux / macOS:
   source .venv/bin/activate
   ```

3. Install required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

### Configuration

Create a `.env` file based on `.env.example`:
```bash
cp .env.example .env
```

Configure the relevant environment variables:

| Variable | Description | Default |
|---|---|---|
| `PORT` | HTTP server port | `3000` |
| `LLM_PROVIDER` | LLM service provider (`openrouter`, `openai`, `anthropic`, `groq`, `lmstudio`, `mock`) | `openrouter` |
| `LLM_MODEL` | Model identifier string | `openai/gpt-6.1-sol-pro` |
| `LLM_API_KEY` | Server-level default API key for the selected provider | `""` |
| `SHOW_REASONING` | Toggle live streaming of agent reasoning and thought buffers | `true` |
| `AUTH_MODE` | Authentication requirement level (`required`, `optional`, `open`) | `required` |
| `PUBLIC_URL` | Base public URL for the server instance | `http://localhost:3000` |
| `PANEL_SIZE` | Number of state delegates selected for detailed debate rounds | `5` |
| `REBUTTAL_SIZE` | Number of state delegates selected for direct rebuttal rounds | `3` |
| `AUTH_DB_PATH` | SQLite file containing local accounts and revocable sessions | `data/auth.sqlite3` |

Password sign-in requires an account created through the signup page. Passwords are stored as salted scrypt hashes. Google sign-in validates Firebase tokens on the server and uses the verified account profile. Application sessions expire after seven days and are revoked on logout.

Keep `AUTH_DB_PATH` on persistent storage to retain accounts and sessions across server restarts. Provider credentials and simulation history are held in memory; provider keys are stored per session in the vault and must be entered again after a restart. Anonymous browsers in `optional` or `open` authentication mode receive separate guest sessions.

### Running the Application

Launch the server using the entry point script:
```bash
python run.py
```

Alternatively, run directly via Uvicorn:
```bash
uvicorn app.main:app --host 0.0.0.0 --port 3000
```

Once running, navigate to [http://localhost:3000](http://localhost:3000) in your web browser (or try the deployed version directly at [https://agentic-council.onrender.com](https://agentic-council.onrender.com)).

---

## Evaluation

Open the application with `?evaluate=1` to record live debates in the integrated browser. The recording panel exposes current metrics and exports public event traces for scoring. Live evaluations always use the user interface; the CLI does not run live-model debates.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m evals.run offline --trials 3 --compare-serial
python -m evals.run browser-report --recordings /absolute/path/to/recording.json
```

The old regression/adversarial suite and its test-count claims have been removed. The remaining small checks verify metric calculations and controlled orchestration outcomes. For the six-case dataset, quality definitions, human review rubric and how to use measured results in a resume, see [evals/README.md](evals/README.md).

---

## License

This project is licensed under the MIT License. See the LICENSE file for details.
