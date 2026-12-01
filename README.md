# Agentic Council — Multi-Agent Federal Policy Deliberation Platform

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-46E3B7?style=for-the-badge&logo=render&logoColor=white)](https://agentic-council.onrender.com)
[![Watch Full Demo Video](https://img.shields.io/badge/YouTube-Watch%20Demo%20Video-red?style=for-the-badge&logo=youtube)](https://youtu.be/eq6kSK9gmZo)

Agentic Council is an asynchronous simulation platform built with Python (FastAPI, AsyncIO, Uvicorn) that models multi-agent federal council deliberations on national public policy proposals. The system orchestrates autonomous state delegates with distinct economic profiles, regional interests, and political alignments across structured debate rounds, producing real-time streamed arguments, interactive visual maps, and quantitative economic verdicts.

> 🌐 **Live Demo**: [https://agentic-council.onrender.com](https://agentic-council.onrender.com)  
> 📺 **Full Video Walkthrough**: [Watch the complete 7-minute deliberation simulation on YouTube (https://youtu.be/eq6kSK9gmZo)](https://youtu.be/eq6kSK9gmZo)

---

## Engineering Impact & Key Metrics

- **Eliminated single-LLM bias and skipped regional viewpoints** by replacing monolithic one-shot prompts with **10 isolated state council personas** across **5 structured parliamentary debate rounds** (Impact Declarations, 5-State Opening Chamber, 3-State Rebuttals, Right of Reply, and Final Verdict), verified by **625/625 passing automated test scenarios**, giving each delegation distinct economic priorities and ruling-party alliances.
- **Prevented context overloading and indistinguishable generic summaries** by scoping each delegate's prompt to its **own role, round transcript slice, and targeted rebuttal opponent**, as measured by **zero dropped turn verdicts and live token-level thought/speech separation**, enabling transparent cross-examination and an automated Right of Reply for the most challenged state.
- **Turned conflicting state arguments into an actionable federal verdict** across **36+ Indian state and union territory jurisdictions** on an interactive map, as measured by **automated positive/negative impact classification and real-time active-speaker highlighting**, by synthesizing floor transcripts into winner/loser economic heatmaps.
- **Enabled reproducible multi-perspective policy debates across 6 cloud and local AI providers** (`OpenRouter`, `OpenAI`, `Anthropic`, `Groq`, `LM Studio / Ollama`, and `Mock`) with **up to 100 replayable council transcripts per user**, by persisting full round-by-round arguments, moderator rulings, and verdicts across desktop and mobile views.

---

## Overview & Deliberation Walkthrough

> 🌐 **Live Application**: [https://agentic-council.onrender.com](https://agentic-council.onrender.com)  
> 🎬 **Watch the full run**: [YouTube Full Video Demo](https://youtu.be/eq6kSK9gmZo)

Agentic Council simulates a multi-agent deliberation process across structured sequential rounds:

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
> **Chamber Selection**: The AI moderator reviews all state declarations, selects the top 5 most affected states for the primary deliberation chamber (benching lower-impact states), and delegates present formal opening positions in randomized speaking order.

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

## System Architecture

```
Agentic-Council/
├── app/
│   ├── auth/           # Credential vault, HMAC-signed cookies, and session guard
│   ├── http/           # Server-Sent Events (SSE) broadcast engine and client registry
│   ├── personas/       # State persona profiles, geopolitical interests, and alliances
│   ├── prompts/        # Deliberation, cross-examination, and verdict prompt templates
│   ├── providers/      # OpenRouter, OpenAI, Anthropic, Groq, LM Studio/Ollama, and Mock drivers
│   ├── simulation/     # Orchestrator, round barriers, keyword analysis, and state machines
│   ├── utils/          # Thought buffer parsing, content sanitization, and JSON extraction
│   ├── config.py       # Pydantic settings schema and environment parsing
│   └── main.py         # FastAPI application exposing REST and SSE streaming endpoints
├── public/             # Responsive web UI (desktop + mobile), auth pages, themes, and India GeoJSON map
├── tests/              # Pytest unit, integration, adversarial, and regression tests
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

## Testing

Execute the test suite using `pytest` (625 automated tests):
```bash
python -m pytest tests/ -v
```

The test suite covers:
- Thought buffer token streaming and tag extraction
- JSON response extraction and markdown code block parsing
- Persona profile construction and alliance mapping
- Round barrier concurrency and execution synchronization
- Keyword analysis and sentiment aggregation
- Session security and credential encryption
- REST API and Server-Sent Event endpoints
- End-to-end deliberation pipeline execution

---

## License

This project is licensed under the MIT License. See the LICENSE file for details.
