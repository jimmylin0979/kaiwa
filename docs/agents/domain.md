# Domain Docs

How the engineering skills use this repo's domain documentation. The repo has a single context.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root.
- **`docs/adr/`**: the ADRs that touch the area you're about to work in.

`/domain-modeling` adds to both as terms and decisions are resolved.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as `GLOSSARY.md` defines it, not a synonym it lists under _Avoid_.

If the concept you need isn't in the glossary, either reconsider the term or note the gap for `/domain-modeling`.

## Flag ADR conflicts

If your output contradicts an existing ADR, say so explicitly:

> _Contradicts ADR-0001 (one instance per learner), but worth reopening because…_
