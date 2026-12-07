# Comment stripping tool (2026-12-08)

`scripts/strip_comments.py` removes comments from ShellBot's own source without changing what the code does. It
proves every file before writing it and leaves a file untouched, with the reason, when a proof fails. It was NOT
applied to the repo; this branch holds only the tool, its keep list, its tests and this report.

## What it does

| type | how comments are found | proof before a file is written |
|---|---|---|
| `*.py` | `tokenize` COMMENT tokens | `ast.dump(ast.parse(before)) == ast.dump(ast.parse(after))`, `compile()` of the result, the token stream without COMMENT/NL tokens equal, and exactly the kept comments left |
| `web/*.js` | acorn `onComment` (`scripts/strip_comments_js.js`) | the result parses, the token stream (type + source text) is equal, the AST without positions is equal (this catches a changed automatic semicolon insertion), and exactly the kept comments left |
| `web/*.css` | a state machine that respects strings, escapes and `url(...)` | the text without comments is equal with whitespace runs collapsed; a second, regex-based scanner must find the same comments |
| `web/*.html` | only the bodies of `<script>` without `src` (as JS) and `<style>` (as CSS) | each block passes its own proof, and the text outside the processed bodies is byte-identical |

Editing rules: a line that held only a comment goes whole; a trailing comment goes with the whitespace before it; a
block comment between two tokens on one line leaves a space (`a/* x */+b` becomes `a +b`); a multi-line comment that
joined two lines of code leaves the line break (so `return /*\n*/ x` keeps its ASI meaning); 3+ blank lines created
by a removal shrink to 2; blank lines inside strings and template literals are never touched.

Always kept, whatever the keep list says:

- Python: the shebang, the encoding line, directives (`noqa`, `nosec`, `type:`, `pragma`, `pylint:`, `fmt:`,
  `isort:`, `mypy:`, `pyright:`, `flake8:`, `ruff:`, `yapf:`). Docstrings are strings, not comments, so they stay.
- JS: `/*!` and `//!` banners, `@license` / `@preserve` / `@copyright`, `@ts-`, `@jsx` / `@flow`, `eslint-`,
  `/* global */`-style lint headers, coverage ignores, `prettier-ignore`, `sourceMappingURL`, HTML-like `<!--`/`-->`.
- CSS: `/*!` banners, and a comment fused between two tokens (`a/**/b`), because whitespace would change its meaning.
- HTML: `<!-- -->` comments are never removed; `<script src>`, non-JS `type=` scripts and blocks containing `<!--` are
  left as they are and noted.

Never touched: `*.json`, `*.md`, `*.sh`, `qa-shots/`, vendored or minified files (a line over 2,000 characters, a
`vendor` / `lib` / `node_modules` / `third_party` folder, `*.min.*`), tests (`tests_*.py` / `tests_*.js`, unless
`--include-tests`), `docs/`, the tool's own three files, anything matched by `--exclude`. With no paths it takes
the files `git ls-files` lists: every `*.py` plus the `*.js` / `*.css` / `*.html` under `web/`. Untracked files
are not processed unless named. (`docs/index.html` is outside `web/` and is not processed.)

## Keep list (`scripts/strip_comments.keep`)

One entry per line. `file:GLOB` skips a file entirely (all its comments stay). `[py]` `[js]` `[css]` `[all]`
choose the section; other lines are regexes searched in the comment as written (`# ...`, `// ...`, `/* ... */`),
`/REGEX/i` for case-insensitive. `--keep-pattern REGEX` adds one for every language; `--keep-file FILE` replaces the
default file (`--keep-file ''` uses none).

Default contents:

1. `file:` the security modules (all comments kept): `a2a_reply.py`, `even_agent.py`, `even_store.py`,
   `even_live.py`, `api_server.py`, `frame_link.py`, `link_secrets.py`, `connectors/secrets.py`, `sf_notify.py`,
   `agent_status.py`, `deliverables.py`, `restart_wait.py`.
2. `[all]` `/security|安全|never|不要|do not|don't|must not|secret|token|license|copyright|SPDX/i` (warnings,
   security notes, license and copyright lines in every file). It is broad on purpose ("token" also keeps notes
   about parser tokens); tune it there.
3. Test anchors (see "Proof on a scratch copy" below): `[py]` a comment that is nothing but emoji, the
   `sf_lang.pick(` compatibility marker, `# Ensure user is tracked`; `[js]` four anchor comments in
   `web/index.html`; `[css]` `/* Account switcher` in `web/index.html`.

A keep rule keeps the matching comment line only, so a kept line can be the first line of a longer comment block
whose other lines go (the `web/index.html` anchors lose their continuation lines). That is harmless for code; it
reads a little odd.

## Dry run on this tree (base 8effca9, `--check`)

| type | files | would change | comments removed | comment lines | bytes | comments kept | skipped |
|---|---|---|---|---|---|---|---|
| py | 152 | 131 | 3,939 | 3,939 | 316,910 | 261 | 12 (keep file) |
| js | 40 | 40 | 1,278 | 1,542 | 139,190 | 68 | 0 |
| css | 20 | 20 | 156 | 205 | 15,565 | 14 | 0 |
| html | 2 | 2 | 1,978 | 2,098 | 173,676 | 74 | 0 |
| **total** | **214** | **193** | **7,351** | **7,784** | **645,341** | **417** | **12** |

The full `--check --report` output, with the per-file table and the per-rule file lists, is
[`strip-comments-2026-12-08-check.md`](strip-comments-2026-12-08-check.md).

"Comment lines" counts every line a removed comment touched (a trailing comment's line stays, without the comment).
The 21 Python files that would not change have no removable comment. Largest: `web/index.html` 1,516 lines,
`bridge_telegram.py` 1,219, `main.py` 630, `web/office.html` 582, `api_history.py` 272.

Skipped (left untouched): only the 12 security modules above (`kept on purpose`). No file failed a proof, no file
was skipped as vendored/minified, and no HTML `<script>`/`<style>` block was skipped: every inline block of
`web/index.html` and `web/office.html` parsed with acorn.

## Kept on purpose

| rule | comments | files |
|---|---|---|
| keep file `file:` globs | all of them | the 12 security modules listed above |
| `/security\|安全\|never\|不要\|do not\|don't\|must not\|secret\|token\|license\|copyright\|SPDX/i` | 378 | 91 (listed per file in the check report) |
| Python tool directive (noqa, type:, pragma, ...) | 16 | 14 (`agent_model.py`, `api_connect.py`, `api_desktop.py` (2), `api_history.py`, `api_schedules.py`, `app_bundle.py`, `board_table.py`, `bridge_telegram.py`, `connectors/remote_mcp.py`, `connectors/services/_claude_connector.py`, `deliv_judge.py`, `link_bots.py` (2), `main.py`, `usage_probe.py`) |
| shebang | 9 | `main.py`, `relay_server.py`, `sf_agent_hook.py`, `sfctl.py`, `shellbot_mcp.py`, `scripts/bump_version.py`, `scripts/cjk_scan.py`, `scripts/gen_office_places.py`, `scripts/user_files_guard.py` |
| emoji-only comment (`[py]`) | 5 | `main.py` |
| `sf_lang.pick(` compatibility marker (`[py]`) | 3 | `api_accounts.py`, `api_remote.py` (2) |
| index.html anchor comments (`[js]`, reconcile / nudge / sid) | 3 | `web/index.html` |
| `# Ensure user is tracked` (`[py]`) | 1 | `bridge_telegram.py` |
| `// if_idle` (`[js]`) | 1 | `web/index.html` |
| `/* Account switcher` (`[css]`) | 1 | `web/index.html` |

No license or copyright header exists in the tree today; the keep rule and the JS banner rule cover them if added.
`--report FILE.md` writes this per-rule list with the per-file counts of every rule.

## Proof on a scratch copy

A `git archive` copy of the branch in the scratchpad, then `--write` on non-test Python + `web/` (193 files changed,
7,822 lines deleted, 1,899 lines edited), then:

- `python3 -m compileall -q .`: exit 0. `node --check` on every `web/*.js`: all pass.
- 85 Python tests and all 17 `tests_*.js` (102 in all): the 15 the brief names; every other `tests_*.py` that reads
  source (`read_text()`, `inspect.getsource`, `.py')`) and does not start a browser, tmux or a subprocess; and 23
  more non-UI tests found by the static scan below. **All 102 pass** with the default keep list.
- Static anchor scan, for the tests that were not run (UI and subprocess ones): every string literal (6+ characters)
  in every tracked `*.py` / `*.js` / `*.sh` / `*.html`, tests included, that is present in a file before stripping
  and absent after it, and is used by a file that names and reads that file. 679 such pairs; read by hand, the only
  ones a test uses as a source anchor were the six below (the rest are behaviour strings, or negative `not in`
  checks that stripping cannot break).
- Without the keep-list test anchors these failed (each passes on the unstripped tree):

| test | why it broke | handling |
|---|---|---|
| `tests_icons.py` | asserts `"🚀" in main.py`; the default preset writes the icon as `"\U0001F680"` and the emoji only appears in the comment `# 🚀` | `[py]` keep a comment that is nothing but emoji. Better long-term: the test checks `\U0001F680` |
| `tests_session_sync_race.js` | cuts the real functions out of `web/index.html` between the comments `// 同一時間只跑一輪 reconcile。`, `// Expose for Python to nudge`, `// 正在建立中的 sid。` | `[js]` keep exactly those three comments. Better long-term: anchor on code (`async function ...`) |
| `tests_link_ui_i18n.py` | looks for `sf_lang.pick(` in `api_remote.py`; it is only left in the comment `# sf_lang.pick("legacy English", "legacy Chinese")`, a marker kept for this check | `[py]` keep `# Compatibility marker ...` and `# sf_lang.pick(` comments. Better long-term: drop the stale assertion |
| `tests_bridge_home.py` | `src.index("active_sid = self.get_active_sid(user_id)\n        # Ensure user is tracked")` in `bridge_telegram.py` | `[py]` keep `# Ensure user is tracked`. Better long-term: anchor on the code line alone |
| `tests_bridge_autostart.py` | `"true    // if_idle" in restore` (`web/index.html`, the label of a boolean argument) | `[js]` keep `// if_idle...` |
| `tests_grok_usage_pill.py` (UI, not run; found by the static scan) | `html.find("/* Account switcher", style_at)` ends the `#usage-brief` CSS it loads | `[css]` keep `/* Account switcher`; checked on the stripped copy that both anchors are still found in order |

Size budgets in `tests_architecture.py` (lines before -> after; all only shrink):

| file | budget | before | after |
|---|---|---|---|
| main.py | 6,150 | 5,852 | 5,320 |
| Api class in main.py | 3,000 | 2,609 | 2,382 |
| bridge_telegram.py | 7,300 | 6,992 | 5,911 |
| frame_link.py | 2,100 | 2,100 | 2,100 (keep file) |
| agent_status.py | 1,950 | 1,943 | 1,943 (keep file) |
| api_history.py | 1,600 | 1,511 | 1,251 |
| usage_probe.py | 1,400 | 1,399 | 1,315 |
| web/index.html | 10,250 | 10,175 | 8,807 |

All non-test Python: 68,435 -> 65,457 lines. `web/` js+css+html: 33,779 -> 30,834 lines. After stripping, the
`LEGACY_MAX` ceilings could be lowered, but that is a separate decision.

## Tests of the tool

`tests_strip_comments.py` (47 checks, no browser, no tmux): `#` in strings and f-strings, docstrings kept,
directives kept, shebang and encoding line, `http://` in strings, blank-line squeeze, blank lines inside a
triple-quoted string untouched, keep patterns, a file whose AST would change is left byte-identical by `--write`,
an unparseable file skipped, `file:` globs and sections, minified detection, CSS `url(//x)` and `/* */` in a string,
`/*!` banner, fused `a/**/b`, JS regex literal with `//`, template literal with `/* */` and `//`, space left between
tokens, ASI-preserving line break after `return`, banners/eslint/sourceMappingURL/@ts-/@license kept, HTML comments
kept, `<script src>` and `type="text/template"` untouched, a script acorn cannot parse left untouched and noted.
The JS and HTML cases report SKIP when node or acorn is missing.

## acorn

acorn is not in the repo. On this Mac it resolves from `~/node_modules/acorn` (8.15.0) through node's
parent-folder lookup, so it works for any checkout under the home folder. Elsewhere set `NODE_PATH` or
`STRIP_COMMENTS_ACORN`. Without acorn the JS helper exits 3 with a message, the Python side prints a WARNING and
leaves every JS and HTML file untouched (seen on the scratch copy under `/private/tmp` before `NODE_PATH` was set);
`--require-js` turns that into exit 1 so a run cannot silently skip the web files.

## Command for the integrated tree

From the repo root of the integrated tree, with everything to be stripped committed (the default file list is
`git ls-files`):

```
python3 scripts/strip_comments.py --check --require-js --report /tmp/strip-check.md     # read the summary first
python3 scripts/strip_comments.py --write --require-js --report /tmp/strip-write.md
python3 -m compileall -q . && ./run_tests.sh
```

Then review `git diff --stat` and commit. Re-check any new test that greps source or comments: the keep list only
covers the six found here.

## Not proven

- The UI / Playwright tests were not run on a stripped tree (not allowed here). The static scan found one anchor
  among them (`tests_grok_usage_pill.py`, now kept); a scan can miss an anchor built at run time.
  `./run_tests.sh` on the stripped integrated tree is the proof for those.
- Tests that start tmux, a browser or a subprocess were not run on the stripped copy either.
- Line numbers shift, so tracebacks, logs and any `file:line` reference in docs or notes no longer match the old
  numbers. The AST proof does not compare line numbers on purpose.
- The proofs say the code is the same; they do not say a removed comment was unimportant. The security modules and
  the keep regex are the guard for that; the rest relies on the owner's "can all be deleted".
