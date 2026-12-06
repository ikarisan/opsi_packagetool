# Task 1 report: contributor technical reference

## Work completed

Created `docs/entwicklung.md` from the README's English and German technical sections. The moved material covers project ground rules, repository layout, execution flow, client package lifecycle and detection, installer types, design rationale, tests, packages without uninstall entries, and deliberate scope boundaries. Technical examples, commands, claims, and test details were retained. Only Markdown link destinations were adjusted for the new directory; all 24 referenced Markdown targets resolve from `docs/entwicklung.md`.

The README was not edited. No runtime or dependency tests were run, as requested for this documentation-only task.

## Checks

- English moved section compared against its README source after line-ending normalization and the documented link-path adjustment: **pass** (56,519 characters).
- German moved section compared against its README source after line-ending normalization and the documented link-path adjustment: **pass** (58,536 characters).
- Relative Markdown link targets: **pass** (24 checked, none missing).
- `git diff --check`: **pass**.

## Changed files

- `docs/entwicklung.md` — new bilingual contributor-oriented technical reference.
- `.superpowers/sdd/2026-12-06-opsi-panel-onboarding/task-1-report.md` — this report.

## Self-review and concerns

The moved English and German sections match their sources; no technical content was intentionally rewritten. Review found no broken relative Markdown links or whitespace errors. No outstanding concerns. The pre-existing untracked `docs/superpowers/` directory was not included in this task's commit.
