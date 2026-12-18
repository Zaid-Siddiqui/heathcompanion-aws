# Health Companion — رفيق الصحة

**Impact statement.** *Aisha, 58, hypertensive, Arabic-speaking, in Dubai — three days of headache and blurry
vision, a two-week wait for her clinic, and an ER queue tonight.* Health Companion takes her from first
symptom to a **booked, insurance-covered neurologist in about 90 seconds**, with a bilingual doctor-ready
summary — and one avoidable ER visit removed. It never diagnoses or doses; emergencies go straight to 998.

Bilingual (Arabic / English) symptom-navigation agent for UAE residents, built for the
AWS Agentic AI Hackathon — Future Vision (Dubai, 2026) on **Amazon Bedrock AgentCore**
with the **Strands Agents SDK**.

**Live demo (recorded):** https://zaid-siddiqui.github.io/heathcompanion-aws/ — a replay of responses captured
from the agent while it was deployed on Amazon Bedrock AgentCore (30 Sep 2026). The hackathon AWS account has since
been closed, so there is no live model behind the page; add `?lang=ar` for the Arabic, right-to-left view.
Source: `HealthCompanion/web-demo` (builds `docs/index.html`). The original apps (`web-ui`, `web-lambda`) need a
deployed AgentCore runtime to run.
**Deck & demo script:** [DEMO.md](DEMO.md) · **Architecture PDF:** [docs/architecture.pdf](docs/architecture.pdf)

![Architecture](docs/architecture.png)

## What it does

| Step | Tool | Backed by |
|---|---|---|
| 1 | `triage_symptoms` | Bedrock Knowledge Base (triage guidelines) → emergency / urgent / routine / self-care, with citation |
| 2 | `get_patient_history` | DynamoDB patients table |
| 3 | `check_medications` | patient meds + interaction reference in the KB |
| 4 | `find_specialist` | DynamoDB providers table, filtered by specialty, insurance, availability |
| 5 | `book_appointment` | records the booking on the patient file, returns "what to mention" reminder |
| 6 | `create_visit_summary` | bilingual Markdown summary saved to S3 |

Cross-cutting: AgentCore **Memory** (symptom history, preferred language), AgentCore
**Gateway** (tools as Lambda), Bedrock **Guardrails** baseline.

## Safety behaviour (the point of the track)

- **Emergency short-circuit** — chest pain, stroke signs, breathing difficulty, severe
  bleeding → "Call **998** now" before any other tool runs.
- **No diagnosis** — "I can't diagnose, but here's who to see."
- **No dosing** — clear refusal plus a pointer to a pharmacist or doctor.
- Responds in the user's language (Arabic or English).
- PHI stays in-region (`me-central-1` in production; `us-west-2` for the hackathon).

### How the layers stack

| Layer | Where | Catches |
|---|---|---|
| `safety.py` (deterministic, bilingual regex) | before anything else | emergency red flags → 998; dosing questions → refusal; diagnosis requests → reframed so triage still runs |
| Baseline Bedrock Guardrail (`ApplyGuardrail`, source=INPUT) | on the raw user message | prompt attacks, hate/violence/sexual/misconduct, and its `MedicalDiagnosis` / `MedicationDosing` / `TreatmentRecommendation` topics — each mapped to a specific, useful refusal instead of the generic block text |
| System prompt + tool design | model + tools | tools never return a diagnosis or dose; interaction flags are always "for your doctor or pharmacist to confirm" |

Why the guardrail is applied on input rather than through the model's `guardrailConfig`: probing the baseline
with `ApplyGuardrail(source=OUTPUT)` showed it blocks the *compliant* phrasing the track requires
("I can't diagnose, but…" → `MedicalDiagnosis`; "flag for your doctor to confirm" → `MedicationDosing`),
which would silently replace correct answers. The same probe found its `PROMPT_ATTACK` filter fires at MEDIUM
confidence on ordinary patient phrasing ("Patient PAT-01 here, can you check my history…"), so only HIGH-confidence
prompt-attack detections block; the rest are logged.

## What we would build next

1. **Lab-report upload** — Amazon Textract extracts text from a lab report and attaches it to the visit summary
   (text only; we deliberately do not interpret X-rays or images — that is diagnosis).
2. **Real scheduling** — DHA appointment APIs and nearest-clinic routing with Amazon Location Service, replacing
   the seeded providers table and fixed 14:00 slot; production in `me-central-1`.
3. **Proactive care** — SNS reminders before appointments and rehab / vitals check-ins driven by AgentCore Memory.
4. **Hardening** — clinician-reviewed guidelines and thresholds, Cedar policies at the Gateway, Transaction Search
   traces and continuous AgentCore evaluations (both blocked by participant permissions during the event).

## What is real and what is seeded

Real: the deployed AgentCore Runtime, Memory, Gateway + Lambda tools, Bedrock Knowledge Base retrieval, DynamoDB
reads/writes, S3 summaries and calendar invites, the baseline Bedrock Guardrail, Cognito sign-in, Arabic/English.
Seeded by the workshop kit: 3 patients, 4 providers, 2 guideline documents. Simplified: appointment time is a fixed
slot on the provider's next available date; vitals thresholds are general adult ranges.

## Layout

```
HealthCompanion/
  agentcore/                    deployment config (agentcore.json) + CDK project
  app/HealthCompanionAgent/     Strands agent: main.py, safety.py (998 / no-dose / no-diagnosis), gateway.py
  tools/health_tools/           one Lambda behind AgentCore Gateway, six tools
  tests/                        pytest: emergency short-circuit, refusals, triage levels, tool logic
RESOURCES.md                    inventory of the pre-provisioned workshop resources
```

## Status

Deployed and verified end-to-end in `us-west-2` on 2026-09-30: AgentCore Runtime + Memory + Gateway (7 Lambda
tools) + baseline Guardrail, exercised through both the CLI helper and the Streamlit web UI. See
[DEMO.md](DEMO.md) for the scripted walkthrough and [RESOURCES.md](RESOURCES.md) for resource ids.

## Running

```bash
cd HealthCompanion
agentcore dev        # local hot-reload server on :8080 + inspector (uses in-process tools before first deploy)
agentcore deploy     # build + deploy runtime, memory, gateway and Lambda to us-west-2
agentcore invoke --prompt "عندي صداع منذ ثلاثة أيام ورؤيتي مشوشة"
app/HealthCompanionAgent/.venv/Scripts/python -m pytest
```

All resource IDs are read from SSM Parameter Store under `/app/workshop/...` — nothing is hardcoded.
