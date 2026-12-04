---
name: ship
description: Takes a finished branch of the blender-tools repo to a pull request - public check, pyflakes and the tests of the touched plugins, the review skill, one round of fixes for real findings, then commit, push and a short PR. Use only when the user says "ship", "ship this" or "open the PR with everything". Never start it on your own.
---

# Ship

Goal: the PR that reaches a human is checked, tested, reviewed once and short to read.
Invoking `ship` allows: committing this change on the current branch, pushing it, opening a
pull request and editing its body. It does not allow merging, force-pushing, or committing to
`main`; each needs the user's word.

## Steps

1. **Branch.** Refuse on `main` and on an empty diff. `git fetch origin main`. If
   `git merge-tree --write-tree origin/main HEAD` reports conflicts, merge `origin/main` and
   resolve what is mechanical; stop and ask for anything that needs a decision.
2. **Checks.** Run, and fix what the branch caused, unused imports and variables included
   (CI only warns about those, so this is the place they get fixed):

   ```powershell
   python scripts/check_public.py
   uvx ruff check --select F .
   ```

   Then the Blender suites of the plugins the diff touches (`AGENTS.md`, "Tests"). BII
   Umgebung has no suite: if it changed, load it in Blender headless (`register()` and
   `unregister()`) at least. Keep one line of proof per check, such as
   "BII Import tests: 198 passed, 6 skipped".
3. **Review.** Run the `review` skill on the diff in a subagent, so it does not see your
   reasoning about the change.
4. **Fix once.** Fix every `must` and the `should` findings that are a few lines each. Do not
   build anything that needs a decision (new mechanism, removed feature, changed file format);
   list it for the user. Run the checks of step 2 again. One round only.
5. **Commit and push.** Commit only the files of this change, never a blanket `git add -A`
   over unrelated edits. Push. Open the PR with `gh pr create` (as a draft if the user said so).
6. **PR body.** Short:
   - What changed and why, in 2-5 sentences, in the users' terms.
   - Checks: the proof lines from step 2.
   - To try in Blender: concrete steps for what no test covers. Never claim UI or 3D behavior
     you did not see run.
   - Open points: review findings you did not fix, with one line each.
7. **Report** in at most three lines: PR link, what was fixed, what is left for the user.

Stop and report in one line when a check is still red after one fix, or when a step needs a
decision.
