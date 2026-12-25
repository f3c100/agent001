# Smart Travel & Budget Concierge Agent

[![CI](https://github.com/f3c100/agent001/actions/workflows/ci.yml/badge.svg)](https://github.com/f3c100/agent001/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Google ADK](https://img.shields.io/badge/Google%20ADK-2.17%2B-4285F4)
![License](https://img.shields.io/badge/license-MIT-green)

> **Security & Synthetic Data Notice:** This repository is a strictly synthetic/toy demonstration built for the **AI in 5 Days** agent assessment. All airlines, hotels, activities, prices, exchange rates, and reservations are 100% fictional (`travel_concierge/data/synthetic_catalog.json`). It contains zero proprietary code, customer data, internal URLs, or real API credentials.

---

## Problem & Solution

### The Problem
Planning a multi-day trip under a strict budget is tedious and error-prone: travelers juggle flights, hotels, dining tiers, activities, currency conversions, and personal preferences (home airport, dietary restrictions, traveling with kids). Single-prompt chatbots routinely hallucinate prices, ignore total-budget math, and forget user preferences across sessions.

### The Solution
**Smart Travel & Budget Concierge** is a production-oriented **multi-agent system built with Google ADK (Agent Development Kit)** that decomposes trip planning into specialized agents backed by deterministic tools, persistent cross-session memory, bounded maker-checker budget enforcement, Human-in-the-Loop (HITL) booking approvals, OpenTelemetry tracing, and full CI/CD automation.

---

## Architecture

```mermaid
flowchart TD
    User["Traveler (ADK Web / CLI / FastAPI / A2A)"] --> App["ADK App Wrapper<br/>ObservabilityPlugin · ContextFilterPlugin · ReflectAndRetryToolPlugin<br/>ContextCacheConfig · EventsCompactionConfig · ResumabilityConfig"]
    App --> Root["travel_concierge_coordinator (LlmAgent · Flash)<br/>Memory Preload/Save · Quick FX/Dest · HITL Booking"]

    Root -->|"Delegate full trip planning"| Seq["trip_planning_pipeline (SequentialAgent)"]
    Seq --> Par["parallel_discovery_stage (ParallelAgent)"]
    Par --> Flight["flight_research_agent (LlmAgent · Flash-Lite)<br/>search_flights · convert_currency"]
    Par --> Stay["stay_activity_research_agent (LlmAgent · Flash-Lite)<br/>search_hotels · search_activities · optional MCP"]

    Flight --> Loop["budget_refinement_loop (LoopAgent, max_iterations=3)"]
    Stay --> Loop
    Loop --> Planner["itinerary_planner_agent (Maker · Pro)<br/>Reads state['flight_research'] + state['stay_and_activity_research']<br/>Revises on state['budget_audit_report']"]
    Planner --> Auditor["budget_auditor_agent (Checker · Pro)<br/>calculate_trip_budget · validate_and_finalize_budget"]
    Auditor -.->|"Over budget -> revise"| Planner
    Auditor -->|"Deterministic guardrail passed -> escalate=True"| Done["Verified Itinerary & Itemized USD Ledger"]

    Root -->|"Explicit booking >= $1,500"| HITL["reserve_synthetic_trip (FunctionTool)<br/>Native ADK require_confirmation HITL Gate"]
    Root -.->|"after_agent_callback (PII-redacted)"| Mem[("SQLite Session & Long-Term Memory")]
    App -.->|"Pre/Post-Action PII-Redacted JSON Logs & Spans"| OTel["OpenTelemetry Traces & /metrics"]
```

---

### Strategic Model Routing

Each agent role is assigned an explicit Gemini model tier via [`travel_concierge/routing.py`](travel_concierge/routing.py) (`ModelRouter`) rather than sharing a single global model:

| Agent Role | Tier | Default Model | Complexity Rationale |
|---|---|---|---|
| `flight_research_agent` | **Fast** | `gemini-2.5-flash-lite` | Parallel low-complexity catalog & FX tool lookup |
| `stay_activity_research_agent` | **Fast** | `gemini-2.5-flash-lite` | Parallel hotel & activity filtering |
| `travel_concierge_coordinator` | **Balanced** | `gemini-2.5-flash` | Low-latency intent routing, memory updates, and HITL handoff |
| `itinerary_planner_agent` | **Reasoning** | `gemini-2.5-pro` | Multi-constraint itinerary synthesis and cost trade-off revisions |
| `budget_auditor_agent` | **Reasoning** | `gemini-2.5-pro` | Financial policy verification and savings-plan auditing |

---

## Assessment Criteria Implementation Map

| Assessment Pillar | Implemented Capabilities | Source Evidence |
|---|---|---|
| **1. Tool & Interface Design** | Pydantic domain contracts & uniform `ToolResult` envelopes (`ok` / `error` / `retryable`); strongly typed catalog, FX, budget, and preference tools; deterministic guardrail blocking over-budget approval; native ADK `FunctionTool(..., require_confirmation=...)` HITL gate with idempotent reservation IDs; standalone **MCP Server** (`mcp.server.mcpserver.MCPServer`) + `McpToolset` adapter. | [`schemas.py`](travel_concierge/schemas.py), [`catalog_tools.py`](travel_concierge/tools/catalog_tools.py), [`budget_tools.py`](travel_concierge/tools/budget_tools.py), [`booking_tools.py`](travel_concierge/tools/booking_tools.py), [`travel_mcp_server.py`](travel_concierge/mcp_server/travel_mcp_server.py), [`mcp_integration.py`](travel_concierge/tools/mcp_integration.py) |
| **2. Context & Memory** | Persistent `SqliteSessionService` + structured inter-agent state handoff (`output_key` + `{key?}` templates); custom `SqliteMemoryService(BaseMemoryService)` with **PII redaction prior to persistence**, deduplication, user isolation, and lexical+priority ranking; `user:travel_preferences` cross-session state + `preload_memory_tool` / `load_memory_tool` + `after_agent_callback` auto-consolidation; `ContextFilterPlugin`, `ContextCacheConfig`, `EventsCompactionConfig`, and `ResumabilityConfig`. | [`sqlite_memory_service.py`](travel_concierge/memory/sqlite_memory_service.py), [`memory_tools.py`](travel_concierge/tools/memory_tools.py), [`agent.py`](travel_concierge/agent.py) |
| **3. Orchestration & Logic** | **Strategic task-complexity model routing** (`Flash-Lite` / `Flash` / `Pro` via `ModelRouter`); Coordinator router (`LlmAgent`) delegating to a `SequentialAgent` chaining a concurrent `ParallelAgent` into a bounded maker-checker `LoopAgent` with deterministic loop termination (`tool_context.actions.escalate = True`); `ReflectAndRetryToolPlugin`; **A2A AgentCard** discovery at `/.well-known/agent.json`. | [`routing.py`](travel_concierge/routing.py), [`agent.py`](travel_concierge/agent.py), [`pipeline.py`](travel_concierge/sub_agents/pipeline.py), [`research_agents.py`](travel_concierge/sub_agents/research_agents.py), [`planning_agents.py`](travel_concierge/sub_agents/planning_agents.py), [`a2a_card.py`](travel_concierge/a2a_card.py) |
| **4. Observability & Tracing** | Custom `ObservabilityPlugin(BasePlugin)` logging **intended actions before execution** (`user.message`, `agent.start`, `llm.before_call`, `tool.before_call`) alongside post-execution latency, token accounting, and **OpenTelemetry spans**; comprehensive **PII & secret redaction** (`pii.py`) wired into `JsonLogFormatter`, OpenTelemetry spans, and `SqliteMemoryService`; `/metrics` endpoint; ADK-schema-validated golden `EvalSet` + `EvalConfig` and automated trajectory gate. | [`plugin.py`](travel_concierge/observability/plugin.py), [`pii.py`](travel_concierge/observability/pii.py), [`telemetry.py`](travel_concierge/observability/telemetry.py), [`logging_config.py`](travel_concierge/observability/logging_config.py), [`travel_concierge.evalset.json`](eval/travel_concierge.evalset.json), [`run_eval.py`](eval/run_eval.py) |
| **5. Infrastructure & CI/CD** | Clean PEP 621 `pyproject.toml`, `Makefile`, FastAPI production service (`/healthz`, `/readyz` with model routing table, `/metrics`, `/.well-known/agent.json`, `/v1/chat`), multi-stage non-root `Dockerfile`, GitHub Actions CI (Ruff lint, Python 3.12 & 3.13 unit/integration/eval suite, secret-leak hygiene scan, Docker build & container health smoke test), Cloud Run `--source` script, Vertex AI Agent Engine deploy script, and Terraform IaC. | [`pyproject.toml`](pyproject.toml), [`server.py`](travel_concierge/server.py), [`Dockerfile`](Dockerfile), [`ci.yml`](.github/workflows/ci.yml), [`security_check.py`](scripts/security_check.py), [`deploy_cloud_run.sh`](deployment/deploy_cloud_run.sh), [`deploy_agent_engine.py`](deployment/deploy_agent_engine.py), [`main.tf`](deployment/terraform/main.tf) |

---

## Quick Start

### 1. Clone and Install
```bash
git clone https://github.com/f3c100/agent001.git
cd agent001
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

### 2. Run the Zero-Key Offline Multi-Agent Demo
You can exercise the full ADK `Runner` → `ParallelAgent` → `LoopAgent` (over-budget rejection + iteration-2 revision + deterministic exit) → SQLite Session/Memory → OpenTelemetry pipeline **without any API key**:

```bash
travel-concierge --demo-offline \
  --prompt 'Plan a 4-night Kyoto trip for 2 from SFO under $3,200.'
```

### 3. Run Live with Gemini & ADK Web UI
Copy `.env.example` to `.env` and set your own `GOOGLE_API_KEY` (from Google AI Studio) or configure Vertex AI variables:

```bash
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY (never commit .env)

# Launch interactive ADK Developer UI
adk web .
```

Or launch the FastAPI service (with `/healthz`, `/metrics`, `/.well-known/agent.json`, and `POST /v1/chat`):
```bash
uvicorn travel_concierge.server:app --host 127.0.0.1 --port 8080 --reload
```

### 4. Optional: Standalone MCP Utility Server
Run the local synthetic MCP server (or set `ENABLE_MCP_TOOLS=true` in `.env` to auto-attach via `McpToolset`):
```bash
travel-concierge-mcp
```

---

## Testing, Evaluation & Security Hygiene

All tests and trajectory evaluations run **100% offline** in CI with zero external dependencies:

```bash
# Lint & format verification
ruff check .
ruff format --check .

# Unit + end-to-end integration tests
pytest -v tests/unit tests/integration

# Golden ADK EvalSet schema validation + trajectory & budget-invariant gate
python -m eval.run_eval

# Secret-leak and repository hygiene scan
python scripts/security_check.py
```

---

## Deployment Options

* **Google Cloud Run (no local Docker required — builds remotely via Cloud Build):**
  ```bash
  export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
  export GOOGLE_CLOUD_LOCATION="us-central1"
  bash deployment/deploy_cloud_run.sh
  ```
* **Vertex AI Agent Engine:**
  ```bash
  export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
  export AGENT_ENGINE_STAGING_BUCKET="gs://your-staging-bucket"
  python deployment/deploy_agent_engine.py
  ```
* **Infrastructure as Code (Terraform):** See [`deployment/terraform/main.tf`](deployment/terraform/main.tf) and [`variables.tf`](deployment/terraform/variables.tf).

---

## Project Structure

```text
agent001/
├── .github/workflows/ci.yml              # Automated lint, tests, eval gate, secret scan, Docker build
├── deployment/
│   ├── deploy_cloud_run.sh               # Remote-build Cloud Run deployment
│   ├── deploy_agent_engine.py            # Vertex AI Agent Engine deployment
│   └── terraform/                        # Parameterized Cloud Run IaC
├── eval/
│   ├── travel_concierge.evalset.json     # ADK EvalSet golden cases
│   ├── eval_config.json                  # ADK EvalConfig thresholds
│   └── run_eval.py                       # Automated trajectory & telemetry evaluator
├── scripts/
│   └── security_check.py                 # Secret & hygiene scanner
├── tests/
│   ├── unit/                             # Deterministic tool, memory, OTel, A2A unit tests
│   └── integration/                      # Full ADK Runner, LoopAgent, FastAPI & eval tests
├── travel_concierge/
│   ├── agent.py                          # Root coordinator, ADK App, plugins & callbacks
│   ├── a2a_card.py                       # A2A AgentCard manifest
│   ├── cli.py                            # CLI runner (live + offline demo)
│   ├── config.py                         # Typed env configuration
│   ├── mock_llm.py                       # Deterministic BaseLlm for offline demos/CI
│   ├── routing.py                        # Strategic model routing (Flash-Lite / Flash / Pro)
│   ├── schemas.py                        # Pydantic v2 domain & API models
│   ├── server.py                         # FastAPI service (/healthz, /readyz, /metrics, /v1/chat, A2A)
│   ├── data/                             # 100% synthetic toy travel catalog
│   ├── mcp_server/                       # Standalone MCP server (stdio transport)
│   ├── memory/                           # PII-redacted SQLite BaseMemoryService & SessionService
│   ├── observability/                    # PII redaction, pre-action JSON logs, OTel spans & plugin
│   ├── sub_agents/                       # ParallelAgent, LoopAgent, SequentialAgent composition
│   └── tools/                            # Catalog, budget guardrail, HITL booking, memory, MCP tools
├── Dockerfile                            # Multi-stage non-root runtime container
├── Makefile                              # Developer workflow shortcuts
├── pyproject.toml                        # Package metadata, dependencies, ruff & pytest config
└── .env.example                          # Sanitized configuration template
```
