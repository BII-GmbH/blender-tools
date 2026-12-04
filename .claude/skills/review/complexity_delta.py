"""Show which functions a change made longer or more complex.

    python .claude/skills/review/complexity_delta.py [BASE]

BASE defaults to origin/main. Compares every changed .py file at the merge base with the
working tree and lists functions that are new or grew, with their length in lines,
branch count and deepest nesting. Only functions over the limits below are listed; a
growing function that stays under them is fine.
"""

import ast
import subprocess
import sys

MAX_LINES = 80
MAX_BRANCHES = 15
MAX_DEPTH = 4

BRANCHES = (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.BoolOp, ast.IfExp,
            ast.comprehension, ast.Match, ast.ExceptHandler)
NESTING = (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.Match)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")


def depth(node, level=0):
    deepest = level
    # An elif is an If inside the orelse of an If; it does not nest deeper.
    elif_node = (node.orelse[0] if isinstance(node, ast.If) and len(node.orelse) == 1
                 and isinstance(node.orelse[0], ast.If) else None)
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        nests = isinstance(child, NESTING) and child is not elif_node
        deepest = max(deepest, depth(child, level + nests))
    return deepest


def functions(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                branches = sum(isinstance(n, BRANCHES) for n in ast.walk(child))
                found[name] = (child.lineno, child.end_lineno - child.lineno + 1, branches,
                               depth(child))
                visit(child, f"{name}.")
    visit(tree, "")
    return found


def over(stats):
    _, lines, branches, nesting = stats
    return lines > MAX_LINES or branches > MAX_BRANCHES or nesting > MAX_DEPTH


def main():
    base_ref = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    base = git("merge-base", base_ref, "HEAD").stdout.strip() or base_ref
    changed = git("diff", "--name-only", "--diff-filter=AM", base, "--", "*.py").stdout.split()
    changed += git("ls-files", "--others", "--exclude-standard", "--", "*.py").stdout.split()
    rows = []
    for path in sorted(set(changed)):
        old = functions(git("show", f"{base}:{path}").stdout)
        try:
            with open(path, encoding="utf-8") as handle:
                new = functions(handle.read())
        except FileNotFoundError:
            continue
        for name, stats in new.items():
            before = old.get(name)
            if not over(stats) or (before and stats[1:] <= before[1:]):
                continue
            was = "new" if before is None else f"was {before[1]} lines, {before[2]} branches, depth {before[3]}"
            rows.append(f"{path}:{stats[0]} {name}: {stats[1]} lines, {stats[2]} branches, "
                        f"depth {stats[3]} ({was})")
    print("\n".join(rows) if rows else "No function over the limits grew or was added.")


if __name__ == "__main__":
    main()
