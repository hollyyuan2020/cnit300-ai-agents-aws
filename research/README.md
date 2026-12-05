# Research notes: the evidence behind the course

Every learning objective in this course cites the market evidence it answers. The
`market-analyst` agent writes the notes here; the instructor reviews them before any
objective is written. A test (`validation/test_traceability.py`) checks the format and
that every objective's citation resolves.

## Format

File: `research/market-<YYYY-MM>.md`. It starts with front matter:

```
---
title: AI agent skills on AWS: market scan
date: 2026-12-05
author: market-analyst (reviewed by <instructor>)
---
```

Each signal is a level-3 heading with a stable id, then its evidence and at least one
source link:

```
### S1: Employers want agents that call tools, not just chatbots

Evidence: what was observed, with numbers where possible.
Implication for the course: what to teach, add, or drop.
Confidence: high, because ...

Sources:
- [Title](https://...) (accessed 2026-12-05)
```

## Citing a signal

In a module's `module.yaml`, each objective lists the signals it answers:

```yaml
objectives:
  - id: obj1
    statement: "Build an agent that calls an AWS Lambda function as a tool"
    bloom: create
    assessed_by: ["testing_results.agent_calls_tool"]
    evidence: ["market-2026-12#S1", "market-2026-12#S4"]
```

`market-2026-12#S1` means signal `S1` in `research/market-2026-12.md`.
