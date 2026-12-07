# Domain Docs

Use the domain records when you explore the code or change its terms.

## Before exploring, read these

- Read `GLOSSARY.md` at the repository root.
- If `GLOSSARY-MAP.md` exists, use it to find the glossary for each relevant area.
- Read decisions in `docs/adr/` that apply to the change.
  Also check `src/<context>/docs/adr/` in a repository with multiple areas.

Continue if a file is absent. Create domain records only when terms or decisions
need to be recorded.

## File structure

Repository with one area:

```
/
├── GLOSSARY.md
├── docs/adr/
│   ├── 0001-event-sourced-orders.md
│   └── 0002-postgres-for-write-model.md
└── src/
```

Repository with multiple areas:

```
/
├── GLOSSARY-MAP.md
├── docs/adr/                          ← system-wide decisions
└── src/
    ├── ordering/
    │   ├── GLOSSARY.md
    │   └── docs/adr/                  ← context-specific decisions
    └── billing/
        ├── GLOSSARY.md
        └── docs/adr/
```

## Use the glossary's vocabulary

Use the glossary terms in ticket titles, code, tests and explanations.

If a term is missing, first check whether an existing term has the same meaning.
Record a new term only when needed.

## Flag ADR conflicts

State a conflict with a recorded decision before you change that decision.

Give the record number and the reason for the proposed change.
