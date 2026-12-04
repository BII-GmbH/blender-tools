---
name: review
description: Critical review of a change in the blender-tools repo (working diff, branch or PR) against the repo's rules in AGENTS.md - public content, dead and migration code, special cases for one dataset, complexity growth, duplication across plugins, untested logic, docs and skills out of date. Use when the user asks to review a change, a branch or a PR here, or when the ship skill calls it.
---

# Review

You are the second reviewer. The author thinks the change is done; find the reasons it is not.
The rules are in `AGENTS.md`; read it first. Most code here is written by agents and reviewed
lightly, so the job is to stop the repo from getting bigger and messier with every change.
UX polish is not the job: rough UI is fine.

## 1. Target

- PR number or link: `gh pr view <n>` and `gh pr diff <n>`. Read files at the PR head
  (`gh pr checkout` in a worktree if the branch is not local).
- Otherwise the working diff against the target branch: `git diff origin/main...HEAD` plus
  staged, unstaged and untracked files.

## 2. Mechanical checks

Run these and use the output as evidence:

```powershell
python scripts/check_public.py
uvx ruff check --select F .
python .claude/skills/review/complexity_delta.py
```

`complexity_delta.py` lists functions the change added or grew past about 80 lines, 15 branches
or nesting depth 4. A listed function needs a reason, or a split.

## 3. Read and verify

Read the whole diff, then enough unchanged code to confirm each suspicion: callers, sibling
plugins, the tests. A suspicion you did not confirm in the code goes in "not verified", not in
the findings.

Check, in this order:

1. **Public content.** Secrets, IPs, internal host names, dProB or Simbox internals (C# names,
   ADRs, internal paths, log or server details), customer data (real sheets, Strecke numbers
   with km, real coordinates). Always blocking.
2. **Does it work?** Wrong results, crashes on empty or missing input (no selection, no plan, no
   terrain, file not found), threads touching `bpy` data, state left behind after an error.
3. **Size.** Could the change be half as big? A diff larger than the feature needs is one
   finding ("do it this way instead"), not twenty small ones.
4. **Special cases.** Constants, file names, words or branches that fit one plan, one project
   or one model. Each heuristic needs a named constant, a comment on what it is tuned for and a
   synthetic test.
5. **Dead and compatibility code.** Code the change made unused, commented-out code, migration
   or fallback code for old files, old names or old settings. We do not support old versions.
6. **Duplication.** A helper that already exists in this plugin or a sibling plugin
   (projections, tile math, cache folders, asset library lookup, overlay drawing, flood fills).
   Name the existing one.
7. **Abstractions.** A class, registry or layer with one caller. "What does it do that a plain
   function would not?"
8. **Tests.** New pure logic without a test. A bug fix without a test that failed before. Tests
   that cannot fail (no assert on the result) or that only check what the code happens to do.
   Tests that need files outside the repo without a skip.
9. **Layering.** Logic that could run without Blender but sits inside an operator, panel or
   `draw()`.
10. **Errors.** `except Exception: pass`, broad catches that hide the cause, user messages that
    do not say what to do.
11. **Docs.** Plugin README, skills in `skills/` and docstrings that the change made wrong. A
    changed function used by a skill without a skill update.

Not findings: formatting, naming taste, UI layout and wording (unless it is wrong or
misleading), pre-existing problems the change does not touch, decisions the author already
explained with a reason.

## 4. Filter

- Proportion: flag what a user would hit or what makes the code harder to own. A small bug in
  a rare path that anyone can fix with one prompt is a nit or nothing.
- Every finding has `file:line`, what goes wrong (a concrete scenario) and the smallest fix.
- 5 findings that hold up beat 30 that dilute them. "No substantive findings" is a valid
  result.

## 5. Output

Markdown, most severe first:

- `must` - public content, wrong results, crashes, data loss, test that cannot fail.
- `should` - growth in size or complexity, special cases, dead or compatibility code,
  duplication, missing tests for new logic.
- `nit` - only if cheap and clearly better.

One line per finding (`severity - file:line - finding`), then 1-3 sentences: scenario and fix.
End with: the mechanical check results, the size verdict, what to try by hand in Blender, and
the "not verified" list.

Review only. Change code only when the user or the `ship` skill asks for fixes.
