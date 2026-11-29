## Summary

<!-- One or two sentences. What does this PR do? -->

## Motivation

<!-- Why is this change worth making? Link to an issue if applicable. -->

## Key changes

- 
- 

## Test results

<!-- Paste the relevant tail of `make check` output, or summarize:
     ruff: passed, mypy: passed, pytest: N passed -->

```
$ make check
...
```

## Done when

<!-- The task's definition of done, as declared in /start-task: one
     line per check — an allowlisted command with its expected result
     (`make check` → exit 0, `pytest tests/… -q` → N passed), or a
     statement ending in `(manual)`; `(assumed)` marks lines an
     autonomous run wrote without the human. /pr-review runs the
     commands, reads for the rest, and marks each one ✓ / ✗. -->

- 
- 

## Verification steps

<!-- How can a reviewer reproduce / sanity-check the change? -->

1. 
2. 

## Related issues

<!-- e.g. Closes #123, Refs #456 -->

## Checklist

- [ ] Commits follow Conventional Commits (`feat:` / `fix:` / `chore:` / `docs:` / `test:` / `refactor:`)
- [ ] `make check` passes locally (lint + mypy + tests)
- [ ] No secrets in code, commits, or PR body
- [ ] No edits under `data/raw/` or to existing files in `models/`
- [ ] Tests or examples updated where behavior changed
- [ ] Docs (README / CLAUDE.md / rules) updated if conventions changed
