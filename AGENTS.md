# Working in blender-tools

Blender extensions and scripts of BII GmbH. Most code here is written by agents, so these rules
are what keeps it maintainable. Read them before you change anything.

## Layout

- `plugins/bii_blender_tools`: BII Tools. IFC/FBX helpers and equipment rigs (`equipment/`,
  dProB `.dequip` and Simbox export).
- `plugins/bii_blender_import`: BII Import. Plans (PDF/TIFF), signals, Kabelkanäle, STEP import.
- `plugins/bii_blender_umgebung`: BII Umgebung. Kilometrierung, rails, terrain, map textures and
  buildings from OSM and the Geo-Box. German UI and docs.
- `skills/`: Agent Skills for *users* of the plugins. Their code examples must match the plugin
  APIs.
- `.claude/skills/`: skills for *working on this repo* (`review`, `ship`).
- `pipelines/`, `equipment/`: standalone scripts and generator files.
- `scripts/`: build and check scripts. `tests/`: test suites that run in Blender.

## The repo is public

Never commit any of these:

- Secrets: passwords, tokens, client secrets, keys, `.env` files with values.
- IP addresses, internal host names other than the Geo-Box defaults already in BII Umgebung.
- Closed information about dProB or Simbox: source code, C# file, class and namespace names,
  ADR numbers, internal tickets, internal paths, server and log internals. Describe the file
  formats our exporters write, not how the closed products implement them.
- Customer or project data: real plan sheets, real line numbers (Strecke) with km values, real
  coordinates of project sites, customer names. Tests and docs use made-up values (Strecke 9999,
  "Musterstadt", round synthetic coordinates).

`python scripts/check_public.py` catches the obvious cases. CI runs it; run it yourself first.

## Git and collaboration

- Check the working tree before editing. Preserve existing changes and untracked files.
- Use a separate branch for each task and a separate worktree for concurrent work.
  Never develop directly on `main` or force-push a shared branch.
- Stage only files or changes that belong to the task. Report unrelated problems separately.
- Get explicit approval before merging a PR or publishing a release.

## Working with agents

- Check existing implementations first. Discuss major architectural changes before coding.
- Make routine implementation decisions independently. Explain assumptions that affect behavior.

## Pull requests

- Open PRs as drafts by default. Mark them ready when requesting approval.
- Describe the problem, the solution and any breaking changes or known limitations.
- List the checks you ran and their results. Say what remains unverified.
- Write commit messages that make sense as release notes.

## Code

- Keep it simple. No abstraction until a second real caller needs it. Some UX roughness is
  fine; the tools are used in-house and we iterate quickly.
- No backwards compatibility. We do not support old versions, old files or old settings. Do not
  write migration code, version checks for old data or fallbacks for old names. If old files
  break, say so in the PR.
- Delete dead code in the same change that makes it dead. No commented-out code.
- No special cases for one file, one project or one sheet layout. A heuristic needs a named
  constant with a comment that says what it is tuned for, and a test on synthetic data.
- Keep logic that does not need Blender out of operators and panels, in plain functions or
  modules, so it can be tested. Operators and UI stay thin.
- Before you add a helper, look for one in the other plugins (projections, tile math, asset
  library lookup, cache folders). Reuse inside a plugin; plugins do not import each other.
- Do not swallow errors (`except Exception: pass`). Catch the specific error or let it raise.
- Long functions grow by accretion. If your change makes a function longer than about 100
  lines, split it first.

## Tests

Run the suite of every plugin you change (about 20 s each):

```powershell
blender -b --factory-startup --python-exit-code 1 --python tests/bii_blender_tools/run_in_blender.py
blender -b --factory-startup --python-exit-code 1 --python tests/bii_blender_import/run_in_blender.py
```

The import tests need the wheels in `plugins/bii_blender_import/wheels`
(`python scripts/build_extension.py plugins/bii_blender_import` downloads them). BII Umgebung has
no suite yet; new pure logic there gets one under `tests/bii_blender_umgebung`.

- A bug fix comes with a test that failed before the fix.
- A test must be able to fail: assert the result, not only that nothing raised.
- Test data is generated in the test or is small synthetic data in the repo.

CI (`.github/workflows/checks.yml`) runs the public check, Ruff and both suites on every pull
request.

## Before a PR is opened or marked ready

Run these and fix everything they report, including the unused imports and variables your
change left behind:

```powershell
python scripts/check_public.py
uvx ruff check --select F .
```

CI fails on undefined names and syntax errors, but only warns on unused code. Clean that up
yourself instead of leaving it for CI or the reviewer.

## Docs

- Each plugin has a README. Update it in the same change when behavior or API changes.
- When you change a function that a skill in `skills/` uses, update the skill.
- Release notes come from the commit messages (see the release workflows). Do not add
  changelog files.

## Releases

Raise `version` in the plugin's `blender_manifest.toml`, merge to `main`, run the plugin's
release workflow. See README.md.
