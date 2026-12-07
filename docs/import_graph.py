#!/usr/bin/env python3
"""Import graph of ShellBot's Python modules, from the AST (no imports are executed).

    python3 docs/import_graph.py          # run from the repository root

Prints: the modules that import `main` or `api_host`, the cycles among top-level imports (there must be none),
the cycles that only exist through imports inside functions, the layer (longest top-level import chain) of every
module, and the most imported modules. docs/architecture.md section 8 explains how to read it.
Test files and files starting with an underscore are left out.
"""
import ast
import collections
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def modules():
    mods = {p.stem: p for p in ROOT.glob("*.py") if not p.name.startswith(("tests_", "test_", "_"))}
    for p in ROOT.glob("connectors/**/*.py"):
        parts = p.relative_to(ROOT).with_suffix("").parts
        mods[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = p
    return mods


def edges(mods):
    top, lazy = collections.defaultdict(set), collections.defaultdict(set)
    for name, path in mods.items():
        pkg = name if path.name == "__init__.py" else name.rpartition(".")[0]

        def walk(node, in_function):
            for child in ast.iter_child_nodes(node):
                inside = in_function or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                bucket = lazy if inside else top
                if isinstance(child, ast.Import):
                    names = [a.name for a in child.names]
                elif isinstance(child, ast.ImportFrom):
                    base = (pkg + "." + (child.module or "")).rstrip(".") if child.level else (child.module or "")
                    names = [base] + [base + "." + a.name for a in child.names]
                else:
                    names = []
                for n in names:
                    if n in mods and n != name:
                        bucket[name].add(n)
                walk(child, inside)

        walk(ast.parse(path.read_text(encoding="utf-8")), False)
    return top, lazy


def cycles(graph):
    index, low, stack, on, found, counter = {}, {}, [], set(), [], [0]

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph.get(v, ()):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                found.append(sorted(comp))

    for v in list(graph):
        if v not in index:
            visit(v)
    return found


def main():
    mods = modules()
    top, lazy = edges(mods)
    both = {m: top[m] | lazy[m] for m in mods}
    print(f"{len(mods)} modules")
    for target in ("main", "api_host"):
        print(f"imports {target}: top-level", sorted(m for m in mods if target in top[m]),
              "| inside a function", sorted(m for m in mods if target in lazy[m] and target not in top[m]))
    print("top-level cycles:", cycles(top) or "none")
    print("cycles through function-level imports:", cycles(both) or "none")
    depth = {}

    def level(v, seen=()):
        if v not in depth:
            deps = [w for w in top[v] if w not in seen + (v,)]
            depth[v] = 1 + max((level(w, seen + (v,)) for w in deps), default=-1)
        return depth[v]

    for m in mods:
        level(m)
    for n in sorted(set(depth.values())):
        print(f"layer {n}:", " ".join(sorted(m for m, d in depth.items() if d == n)))
    fan_in = collections.Counter(w for m in mods for w in both[m])
    print("most imported:", fan_in.most_common(12))


if __name__ == "__main__":
    main()
