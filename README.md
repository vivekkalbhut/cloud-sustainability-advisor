# GreenShift Cloud Sustainability Advisor (ADK-Python)

A production-structured, multi-agent **Google Agent Development Kit (ADK)** Python application that helps organizations evaluate migrating synthetic on-premises data center workloads to **Google Cloud (GCP)** and produces boardroom-ready **Executive Sustainability & Carbon Savings Reports**.

> **Synthetic & Public Data Notice**: All example organizations, data center inventories, and contacts are strictly synthetic. Carbon-Free Energy (CFE%), regional grid intensity, PUE/WUE, and EPA equivalency reference figures are sourced exclusively from publicly published datasets (Google Cloud Region Carbon data, GHG Protocol Scope 2/3 guidance, and U.S. EPA GHG Equivalencies). Zero proprietary, customer, or hardcoded secret data exists in this repository.

---

## Problem & Solution

**Problem**: Enterprises exploring cloud migration struggle to translate raw on-premises server counts, cooling PUE, and local electricity grids into credible, executive-grade sustainability comparisons across candidate GCP regions and modernization strategies.

**Solution**: **GreenShift Cloud Sustainability Advisor** combines deterministic GHG Protocol Scope 2 (both **Location-based** and **Market-based**) + estimated **Scope 3** embodied hardware carbon calculators with a multi-agent ADK orchestration graph:
- Runs **parallel discovery** (on-premises emissions analysis + low-carbon GCP region ranking & RAG methodology retrieval).
- Uses **strategic Gemini Flash vs. Pro routing** so fast tool/triage steps stay low-latency while multi-scenario trade-offs (**Lift-and-Shift vs. Cloud-Optimized**) and C-suite narratives use Pro reasoning.
- Enforces **self-evaluation critic auditing**, **anti-greenwashing & prompt-injection guardrails**, **Cloud DLP PII redaction**, **OpenTelemetry distributed tracing**, **Intent vs. Outcome structured JSON logging**, and **Human-in-the-Loop (HITL) confirmation** before exporting executive reports.

---

## Multi-Agent Architecture

```mermaid
flowchart TD
    User["User / Sustainability Lead"] --> Plugins["Global ADK Plugins: SustainabilityGuardrailPlugin + ObservabilityPlugin (Intent vs Outcome + OTel + PII Redaction)"]
    Plugins --> Coord["CoordinatorAgent (gemini-2.5-flash)<br/>Intent triage, memory recall & quick Q&A"]
    Coord --> Seq["AssessmentPipeline (SequentialAgent)"]

    subgraph Parallel["1. DiscoveryAndBenchmarkStage (ParallelAgent)"]
        OnPrem["OnPremEmissionsAnalyst (Flash)<br/>estimate_onprem_datacenter_emissions"]
        Scout["CloudRegionBenchmarkScout (Flash)<br/>recommend_low_carbon_gcp_regions<br/>retrieve_sustainability_benchmarks (RAG)"]
    end

    Seq --> Parallel
    Parallel --> Arch["2. SavingsStrategyArchitect (gemini-2.5-pro)<br/>calculate_migration_sustainability_savings<br/>Drafts 6-section Executive Report"]

    subgraph Loop["3. ReportQualityRefinementLoop (LoopAgent, max=2)"]
        Critic["SustainabilityCriticAgent (Flash)<br/>approve_report_quality (escalate=True)"]
        Reviser["ReportReviserAgent (Pro)<br/>Fixes flagged defects"]
        Critic -->|"Defects found"| Reviser --> Critic
    end

    Arch --> Loop
    Loop -->|"Approved"| Pub["4. ExecutiveReportPublisher (Flash)<br/>publish_executive_sustainability_report"]
    Pub --> HITL{"HITL Confirmation Gate<br/>(ADK ToolConfirmation + ResumabilityConfig)"}
    HITL -->|"Approved"| Export["Export Executive Report (.md & .json)"]
    Export --> AsyncMem["AsyncMemoryConsolidator (Background asyncio.Task)<br/>PII-scrubbed -> SQLite / Vertex AI Memory Bank"]
```

---

## AgentOps Architecture Traceability (All 19 Rubric Criteria)

| Category | Criterion | Implementation Evidence |
|---|---|---|
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | Google-style `Args:`/`Returns:` docstrings on all 6 tools in `sustainability_advisor/tools/` |
| | Descriptive Naming | `estimate_onprem_datacenter_emissions`, `recommend_low_carbon_gcp_regions`, `estimate_gcp_region_carbon_footprint`, `calculate_migration_sustainability_savings`, `retrieve_sustainability_benchmarks`, `publish_executive_sustainability_report` |
| | Explicit JSON Schemas | Strict Pydantic v2 `BaseModel` (`extra="forbid"`, bounds, enums, `@model_validator`) in `sustainability_advisor/schemas/models.py` |
| | Guided Error Handling | `ToolErrorResponse` with `error_code`, `invalid_fields`, `valid_options`, fuzzy suggestions, and `recovery_hint` |
| **2. Context & Memory** | Robust System Instructions | Shared `CORE_SUSTAINABILITY_CONSTITUTION` + 7 specialist prompts in `sustainability_advisor/prompts/constitutions.py` |
| | History Compaction | ADK `EventsCompactionConfig` (`LlmEventSummarizer` on Flash) + optional `ContextCacheConfig` in `sustainability_advisor/memory/compaction.py` |
| | Persistent Session State | ADK `DatabaseSessionService` (SQLite / Cloud SQL Postgres) & `VertexAiSessionService` (`memory/session_store.py`) + persistent SQLite/Vertex AI Search RAG store (`memory/benchmark_store.py`) |
| | Async Memory Operations | Non-blocking `AsyncMemoryConsolidator` via `asyncio.create_task` + `VertexAiMemoryBankService` in `sustainability_advisor/memory/async_memory.py` |
| **3. Orchestration & Logic** | Multi-Agent Patterns | ADK `LlmAgent` Coordinator + `SequentialAgent` + `ParallelAgent` + `LoopAgent` in `sustainability_advisor/agents/` |
| | Strategic Model Routing | Centralized `ModelRouter` (`gemini-2.5-flash` vs. `gemini-2.5-pro`) in `sustainability_advisor/config/models.py` |
| | Guardrails & Policy Plugins | Global `SustainabilityGuardrailPlugin(BasePlugin)` (`plugins/guardrails.py`) + self-eval `SustainabilityCriticAgent` (`agents/critic.py`) |
| | Human-in-the-Loop Hooks | `ResumabilityConfig(is_resumable=True)` + `FunctionTool(..., require_confirmation=True)` + `tool_context.request_confirmation(...)` in `tools/report_publisher.py` & `cli.py` |
| **4. Observability & Tracing** | Structured JSON Logging | `structlog` Google Cloud Logging JSON formatter with trace correlation (`observability/logging.py`) |
| | Intent vs. Outcome Capture | Global `ObservabilityPlugin(BasePlugin)` (`plugins/observability.py`) logging paired `intent_id` pre/post events & `matched_intent` |
| | Distributed Tracing | OpenTelemetry `TracerProvider` with `CloudTraceSpanExporter`, OTLP, and in-memory test exporter (`observability/tracing.py`) |
| | PII Redaction | Google Cloud DLP (`google-cloud-dlp`) + local defense-in-depth scrubber (`observability/pii_redaction.py`) wired into logging and memory pipelines |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | ADK `evals/golden_dataset.evalset.json`, `evals/test_config.json`, `evals/run_eval.py`, `tests/`, and `.github/workflows/ci.yml` |
| | Infrastructure as Code | Modular Terraform (`terraform/`) + `Dockerfile` + `Makefile` + Vertex AI Agent Engine deploy script (`scripts/deploy_agent_engine.py`) |
| | Secure Secret Management | Google Cloud Secret Manager loader with TTL caching and zero hardcoded keys (`sustainability_advisor/config/secrets.py`) |

---

## Quickstart

### 1. Local Installation
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env with your Gemini API key (or set GOOGLE_GENAI_USE_VERTEXAI=true + gcloud auth application-default login)
```

### 2. Try the Offline Demo (No API Key Required)
```bash
python3 -m sustainability_advisor.cli --demo-offline
```
Runs a synthetic assessment for *Northstar Logistics Corp* (250 legacy CRAC servers in US Midwest → `northamerica-northeast1`), exercises persistent RAG, PII redaction, the interactive HITL approval prompt, report export, and async memory consolidation.

### 3. Run Interactive ADK Web UI or Live CLI
```bash
# Option A: Official ADK Web UI (includes native HITL confirmation dialogs & trace viewer)
adk web .

# Option B: Interactive CLI with persistent sessions & HITL approve/reject prompt
python3 -m sustainability_advisor.cli --user-id sustainability_lead --session-id northstar-q1
```

**Sample Prompt**:
> *"Our synthetic company Northstar Logistics Corp runs 200 general enterprise servers in a standard raised-floor data center in the US Midwest with 0% renewables. Please evaluate migrating to a low-carbon North America GCP region and produce an executive sustainability savings report."*

---

## Testing & Automated Evaluations

```bash
# Lint & type checks
make lint
make typecheck

# Full unit & integration test suite (schemas, math, PII, tracing, plugins, HITL, memory)
make test

# Deterministic offline golden evaluation suite (used in PR CI)
make eval-offline

# Live LLM evaluation using ADK AgentEvaluator against evals/golden_dataset.evalset.json
make eval-live
```

---

## Infrastructure as Code & GCP Deployment

### Provision Cloud Run, Secret Manager, IAM, Artifact Registry & GCS via Terraform
```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
# Update project_id and container_image in terraform/terraform.tfvars
cd terraform
terraform init
terraform plan -var-file=terraform.tfvars
terraform apply -var-file=terraform.tfvars
```

Populate Secret Manager values out-of-band (never commit secrets to Git):
```bash
echo -n "$YOUR_KEY" | gcloud secrets versions add sustainability-advisor-gemini-api-key --data-file=-
```

### Deploy to Vertex AI Agent Engine (ADK CLI)
```bash
# Preview deployment manifest first
python3 scripts/deploy_agent_engine.py --project your-synthetic-gcp-project-id --region us-west1 --dry-run

# Deploy live
python3 scripts/deploy_agent_engine.py --project your-synthetic-gcp-project-id --region us-west1
```

---

## Public Methodology Sources
- Google Cloud Region Carbon-Free Energy & Grid Intensity: https://cloud.google.com/sustainability/region-carbon
- GHG Protocol Scope 2 Guidance: https://ghgprotocol.org/scope-2-guidance
- GHG Protocol Scope 3 Value Chain Standard: https://ghgprotocol.org/corporate-value-chain-scope-3-standard
- U.S. EPA Greenhouse Gas Equivalencies Calculator: https://www.epa.gov/energy/greenhouse-gas-equivalencies-calculator
