# Riskbot (SustainableC)

Riskbot answers three hard risk questions with transparent, checkable math. An analyst can use it through a web UI, and other applications and AI agents can use it through a REST API and an MCP server.

It runs locally, on synthetic sample data or data you supply. It is a portfolio and learning project, not a production risk system, and it does not provide investment or regulatory advice.

## Run it locally

Requires **Python 3.11+** and **Node 22**. From the repository root, in one terminal:

```bash
pip install -e ".[dev]"
python -m riskbot.app api --no-auth
```

In a second terminal:

```bash
cd web
npm install
npm run dev
```

Open <http://localhost:5173>, choose **Use sample dataset** on any question, then **Configure run** and **Start run**.

`--no-auth` turns off the API's token check. That is fine on your own machine, because the API only listens on `127.0.0.1` by default. Do not combine it with `--host 0.0.0.0`. To use tokens instead, see [riskbot/api/README.md](riskbot/api/README.md); the web UI does not send tokens yet.

### Settings (optional)

To keep settings in a file, copy [`.env.example`](.env.example) to `.env` in the repository root. For example, `RISKBOT_AUTH=off` there replaces `--no-auth`. `.env` is gitignored, so your values stay on your machine.

### Other ways to run it

```bash
python -m riskbot.app demo      # all three questions in the terminal, no web UI needed
python -m riskbot.app mcp       # MCP server over stdio for Claude Desktop / Claude Code
```

API documentation is at <http://localhost:8000/v2/docs> while the API is running.

## The three questions

| | Question | Risk dimensions |
|---|---|---|
| Q1 | How much could this portfolio lose in a bad week, and how far should we trust that number? | Market, model, data |
| Q2 | Could a bank-like balance sheet survive a rate shock combined with a deposit run? | Interest-rate, credit, liquidity and funding, concentration, governance |
| Q3 | How exposed is this portfolio to the low-carbon transition, and how reliable is the underlying data? | Climate transition, sustainability, data |

## How each question is answered

- **Variations, not a single number.** Each question runs under a grid of methods and assumptions (for example normal, Student-t, historical, filtered historical simulation and extreme-value-theory tails for Q1). The output shows the range, the spread between methods, and which assumption flips the conclusion.
- **Step-by-step math.** Every figure comes with a trace: the formula, the substituted inputs, each intermediate value, the assumptions and an input hash so the run can be reproduced exactly.
- **Structured qualitative assessment.** Governance, concentration, disclosure and data-quality factors are scored with explicit rubrics, labelled as judgment, and editable by the analyst with every change logged.
- **Validation built in.** Each model is tested against closed-form results, simulations with known answers or published tables, and Q1 variations are backtested (Kupiec, Christoffersen, Basel traffic light).

## Architecture

```
 Web UI ────────── REST ─┐                    ┌─► Math core (pure Python, no AI)
                         ├─► Service layer ───┤     market · balance sheet · climate
 Claude / agents ─ MCP ──┘   (one contract)   └─► Orchestration (LangGraph)
                                                    variations · verification · analyst sign-off
```

- **Math core:** deterministic models and traces; the only source of numbers.
- **Orchestration:** LangGraph runs each question as a resumable, auditable workflow and pauses for analyst review. An optional language model may draft rubric wording; a verifier rejects any number it writes that is not in the run's traces.
- **Interfaces:** every client receives identical objects from the same service layer. The **web UI** is the primary client and **AI agents** use the MCP server. Sign-off is human-only.

The contract that links every component is in [riskbot/contract/CONTRACT.md](riskbot/contract/CONTRACT.md).

## Benchmarks

Benchmarks follow a protocol fixed before any results were produced: [benchmarks/PROTOCOL.md](benchmarks/PROTOCOL.md). Results are in [BENCHMARKS.md](BENCHMARKS.md).

## Tests

```bash
python -m pytest riskbot        # v2 (Python)
cd web && npm test              # web UI
```

After changing the contract, run `python -m riskbot.app export` and then `npm run sync:fixtures` in `web/`. A test fails if the web UI's copies are out of date.

## Repository map

| Folder | What it is |
|---|---|
| [`riskbot/`](riskbot/contract/CONTRACT.md) | v2: math core, services, orchestration, REST API, MCP server |
| [`web/`](web/README.md) | v2 web UI (React + TypeScript) |
| [`benchmarks/`](benchmarks/PROTOCOL.md) | Benchmark protocol, harness and results |
| [`engine/`](engine/README.md), [`desktop/`](desktop/README.md), [`shared/`](shared/README.md), [`samples/`](samples/README.md) | v1: Python engine, Windows WPF app, API contract and sample portfolio |

## Not built yet

- The v1 desktop app and its Excel feed do not use the v2 service.
- The web UI cannot send API tokens.
- The web UI is designed for laptop screens, not phones.

## Riskbot v1

The original Windows desktop workstation (C# WPF with a Python engine) is documented in [docs/V1.md](docs/V1.md), with setup steps in [RUN.md](RUN.md).

## License

[MIT](LICENSE)
