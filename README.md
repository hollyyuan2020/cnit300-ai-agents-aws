# CNIT 300: Building AI Agents on AWS

**A course designed from the job market up, built by AI agents, approved by an instructor,
and tested like software.**

Students build real AI agents on AWS: agents that reason, call tools, remember, and run in
the cloud safely and cheaply. This repo is where the course is made. It does not start
from an old syllabus. It starts from evidence about what employers need right now, and
every learning objective links back to that evidence.

```mermaid
flowchart LR
    M["market-analyst<br/>job postings, AWS releases,<br/>certifications"] --> R[("research/<br/>dated, sourced signals")]
    R --> H1{{"Instructor review"}}
    H1 --> C["curriculum-architect<br/>course map + objectives<br/>(each cites a signal)"]
    C --> H2{{"Instructor review"}}
    H2 --> D["content-developer + lab-engineer<br/>lessons, labs, offline tests"]
    D --> G{"Gates<br/>schema · traceability · lab tests<br/>SME review · rubric"}
    G -- fail --> D
    G -- pass --> P{{"Instructor approves PR"}}
    P --> X(["Release + Word handout"])
```

## What makes it different

- **Evidence → objective → lab → test.** Every objective cites a market signal
  (`research/market-YYYY-MM.md#S3`), and a test fails if the signal is missing or has no
  source. A reviewer can follow any lab back to the job postings that justify it.
- **Agents propose; the instructor decides.** Each stage ends in a pull request. The
  instructor's accept, cut, and change decisions are recorded there with the reasons.
- **Labs are tested without an AWS bill.** CI fakes AWS (moto) and the model (recorded
  responses), so every lab is checked on every change at no cost. The instructor can run
  an opt-in live check on a real AWS account that creates, verifies, and deletes everything.
- **An expert reviewer agent.** `sme-reviewer` checks each lesson against current AWS
  documentation for correctness, least-privilege IAM, cost, and cleanup.
- **One library, several formats.** The same modules assemble into a semester course, a
  10-week course, or a weekend workshop.

## Status

| Stage | State |
|---|---|
| Tooling (gates, orchestrator, Word handouts, approval-gated releases) | ready, from the curriculum-as-code pilot (CNIT 381) |
| Market scan | next |
| Course map | after the instructor reviews the scan |
| Modules | three built in full first |

See [STATUS.md](STATUS.md) for detail and [CLAUDE.md](CLAUDE.md) for the rules the agents
follow.

## Try it

```
make setup      # Python dependencies
make validate   # schema, structure, and traceability gates
make test       # lab tests (offline)
make build      # Word handouts into build/docx/
```

Agent runs (`make develop`) use [Claude Code](https://claude.com/claude-code) on the
instructor's login; there are no API keys or AWS credentials in this repo.

Built by Holly Yuan with Claude Code.
