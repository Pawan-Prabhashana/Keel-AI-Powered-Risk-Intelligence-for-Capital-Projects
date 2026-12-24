<p align="center">
  <img src="docs/images/keel_logo.png" alt="" height="120">
</p>

<h1 align="center">Keel</h1>

<p align="center">
  Delivery risk intelligence for the equipment that capital projects wait on.
</p>

<p align="center">
  <a href="https://keel-ai-powered-risk-intelligence-f.vercel.app/portfolio"><b>Open the live demo</b></a>
</p>

A late transformer can stall a power plant for months. Keel watches every long-lead shipment, estimates how likely it is to miss its date, works out why, and finds the cheapest way to fix it. It asks a person only when their judgment would change the outcome.

![Portfolio overview](docs/images/portfolio.png)

## What it does

| | |
|---|---|
| **Predicts** | A gradient-boosted model, trained on 7,030 real international deliveries, scores the chance of a late handover and explains each score with SHAP values. |
| **Simulates** | A Monte Carlo schedule model turns milestones, supplier history and open risks into a delivery date distribution and an expected cost. A strike or a struggling factory hits every shipment it touches at once. |
| **Plans** | An integer programme picks the set of mitigations that saves the most within a budget. |
| **Investigates** | Three agents search the web for political, tariff and logistics risks. A fourth tries to prove them wrong. |
| **Escalates** | A tested policy decides what reaches a person, and records why. |
| **Learns** | Each human decision adjusts later judgments by a capped, reversible amount. |
| **Answers** | An assistant answers questions using Keel's own tools, then checks every figure in its answer against the data. |

Everything except the web agents and free-form questions works without an API key.

<table>
  <tr>
    <td><img src="docs/images/shipment.png" alt="A shipment's simulated delivery dates and delay drivers"></td>
    <td><img src="docs/images/planner.png" alt="The best mitigation plan for a budget"></td>
  </tr>
  <tr>
    <td><img src="docs/images/review.png" alt="A finding with its full reasoning chain"></td>
    <td><img src="docs/images/assistant.png" alt="The assistant, with figures checked"></td>
  </tr>
</table>

## Quick start

You need Docker.

```bash
docker compose up --build
```

Open <http://localhost:3000>. The first start builds a demo portfolio of 14 shipments and replays eight weeks of monitoring, which takes a few seconds.

To turn on the web agents and the full assistant, copy the settings file, add a model key and start again:

```bash
cp backend/.env.example backend/.env
```

| Model | Cost | Settings |
|---|---|---|
| Gemini Flash-Lite | Free tier, no card | [`GEMINI_API_KEY`](https://aistudio.google.com/apikey) |
| Any OpenAI-style endpoint, such as a local Ollama | Depends | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| Claude | Paid | [`ANTHROPIC_API_KEY`](https://platform.claude.com/) |

Claude searches the web itself. The others search the news through [Tavily](https://tavily.com), which allows some searches without a key. A monitoring pass makes about 7 to 15 model calls and up to 12 searches. Lower `SEARCHES_PER_AGENT` to use less.

On a slow connection, build one image at a time. An interrupted download picks up where it left off:

```bash
docker compose build backend
docker compose build frontend
docker compose up
```

## How well the model works

Measured on 1,476 shipments from 2014 and 2015 that were held back from every design choice. The model is refitted each quarter on what was known at the time, 30 days before each delivery.

| Method | ROC AUC | Brier score |
|---|---|---|
| **Keel** | **0.813** | **0.110** |
| The lane's own late rate | 0.791 | 0.117 |
| Network late rate | 0.525 | 0.133 |

The gain over the lane's own record is modest and real: +0.022 AUC, with a 95% interval of 0.007 to 0.036. Checking the riskiest fifth of shipments catches 47% of the late ones. The [model card](docs/model-card.md) covers the data, method and limits.

## How it fits together

```mermaid
flowchart LR
    subgraph Inputs
        S[Milestones and<br/>supplier history]
        W[Web news]
    end
    subgraph Pass[Monitoring pass]
        A[Specialist agents] --> K[Sceptic]
        M[Delay model] --> C[Monte Carlo<br/>simulation]
        K --> C
        C --> P[Escalation policy]
        K --> P
        P --> X[Shared causes]
    end
    W --> A
    S --> M
    X --> Q[Review queue]
    C --> O[Budget optimiser]
    Q -->|human decision| L[Learned adjustments]
    L --> P
    L -->|risk set aside| C
```

A few decisions worth knowing about:

- **Probabilities come from statistics, not from a language model.** Agents contribute events with a severity and a confidence. The simulation turns those into dates and money.
- **Claims need sources.** An agent's citation is kept only if its URL appeared in that agent's search results. If the searches fail, the pass says so instead of reporting an all-clear. A serious claim without a verified source loses confidence.
- **The sceptic can only lower confidence.** It cannot talk the system into more alarm.
- **New evidence beats learned silence.** If a risk grows past what a person accepted, or the date slips again, it comes back.
- **Keel never acts.** It proposes plans. A person approves or rejects them, and nothing is booked or bought.

## Development

You need Python 3.12 and Node 22.

```bash
make install
make dev-api     # http://localhost:8000/docs
make dev-web     # http://localhost:3000, in a second terminal
make test        # lint, types, unit and API tests, production build
```

| Path | Contents |
|---|---|
| `backend/ml` | Delay model, simulation, optimiser and trained artifacts |
| `backend/agents` | Risk panel, assistant, tools and the figure check |
| `backend/services` | Monitoring pass, escalation policy, learning, shared causes, search |
| `backend/api` | HTTP API |
| `backend/demo` | The fictional demo scenario |
| `frontend` | Next.js console |

Retrain with `make train`. CI retrains on every push and fails if the results drift from the published ones.

## Public demo on Vercel

`vercel.json` deploys the console and a read-only backend as one project. Import the repository on Vercel and press Deploy. There is nothing to configure.

The demo needs no keys. Visitors can explore everything, run the planner and ask the assistant its built-in kinds of question, but nothing they do is stored and no model is called. That is deliberate: a public page would spend your quota, and Google does not allow its free tier in apps offered to people in the EEA, Switzerland or the UK.

## Before you put a full copy online

- The console has no login. Compose binds it to your own machine. Put a reverse proxy with authentication in front of it.
- Set `KEEL_API_KEY` so that only the console can change data through the API.
- State lives in SQLite and in memory, so run one backend container. Moving to several would mean replacing the pass lock, rate limiter and cache.
- The demo's dates are relative to the day it was built. Run `docker compose down --volumes` and start again to refresh them.

## Data and credits

- Delivery records: USAID Supply Chain Management System delivery history, a public United States government dataset.
- Embeddings: [potion-base-8M](https://huggingface.co/minishlab/potion-base-8M) by Minish Lab, MIT licence.
- Map: Natural Earth, through [world-atlas](https://github.com/topojson/world-atlas).
- The demo's companies, projects and events are invented.

Licensed under [Apache 2.0](LICENSE.md).
