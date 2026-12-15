# Contributing to ShellBot

ShellBot (the code, config folder and `sfctl` still say ShellFrame) is a desktop terminal for AI command-line tools: a
pywebview window, one Python `Api` object behind it, and a PTY or tmux session per tab. Thank you for looking.

Read these three first; they are short and they are kept current:

| Page | What it answers |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Which module owns what, the import layers, where new code goes |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) | Gotchas: reload vs restart, installers, signing, logs (written in Chinese) |
| [`docs/changelog-guide.md`](docs/changelog-guide.md) | How a release note is written (a test enforces it) |

If you are a coding agent, [`AGENTS.md`](AGENTS.md) is the same material in one screen.

## 1. Set up

You need Python 3.10 or newer (CI uses 3.13), `tmux` on macOS and Linux, and a window toolkit pywebview can use:
the system web view on macOS, WebView2 on Windows, GTK 3 and WebKit2GTK on Linux. The one-line installer in the
[README](README.md#install) gets a new computer there; for development from a clone:

```bash
git clone https://github.com/h2ocloud/shellbot.git && cd shellbot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # pywebview, pyte (pywinpty on Windows)
./run.sh                                      # creates .venv itself on a first run, then starts the app
```

Also needed:

- **Node.js 22** for the `tests_*.js` files (pure front-end logic). `./run_tests.sh` fails without it.

Optional:

- **Playwright** for the `tests_*_ui.py` files: `.venv/bin/pip install playwright && .venv/bin/python -m playwright install chromium webkit`.
  Without it those files print `SKIP` and exit 0; the runner shows them as skipped, not passed.

On Windows see [`WINDOWS.md`](WINDOWS.md). Your running ShellBot and a development copy share the same config folder
unless you set `SHELLFRAME_CONFIG_DIR`; the tests never touch it (see below).

## 2. Run the tests

```bash
./run_tests.sh                          # everything: tests_*.py, test_*.py and tests_*.js. Must stay green
SF_TEST_LOG_DIR=/tmp/sf-logs ./run_tests.sh   # the same, and each test's whole output saved as <folder>/<test file>.txt
.venv/bin/python tests_architecture.py  # one file; every test file is a plain script that exits non-zero on failure
node tests_ime_dedup.js                 # a JS test; the function under test is extracted from web/ so there is no copy
```

- There are about 385 test files (368 Python, 68 of them UI tests, and 17 Node) and no test framework to learn: each file prints `[PASS]` / `[FAIL]` lines and ends
  with the exit code. The runner judges by exit code only.
- The suite takes a long time on a laptop because the UI tests start real browsers. While you work, run the file for
  the area you touch plus `tests_architecture.py` and `tests_repo_hygiene.py` (both take a second); run everything
  before you open a pull request, or let CI do it (`.github/workflows/tests.yml`: macOS runs the full suite,
  Windows runs imports and its platform checks).
- **Tests never touch your settings.** `run_tests.sh` sets `SHELLFRAME_TESTS=1`; `sf_config.config_dir()` then gives
  every test process a temporary folder. Code that reads or writes `config.json` goes through
  `sf_config.config_file()`; `tests_config_isolation.py` fails if you build the path by hand.
- Test behaviour, not source text. If a test must read source, use `_testsrc.app_source()` so it survives a method
  moving between `main.py` and a mixin.

### Writing a UI test

Look at a recent one, for example `tests_entry_row_ui.py`, before writing yours. The conventions:

1. A docstring that says what was asked for, what the test shows and how to run it.
2. It loads the **real page** (`web/index.html` or `web/office.html`) in Playwright with a **stand-in Python side**
   (a fake `pywebview.api`) or, for the integration ones, the real mixin through `expose_function`.
3. **Demo data only**: invented bot names, tasks and paths. No real people, customers, hosts or tokens (see section 5).
4. Run in Chromium and, when it is installed, WebKit (the app's engine on macOS). Print `SKIP` and exit 0 when
   Playwright is missing.
5. Save screenshots of the states a reviewer should see into `qa-shots/<test-name>-*.png` and name them in the docstring.
6. Never use the browser's native `alert` / `confirm` / `prompt` in the page (`tests_no_native_dialogs.py` fails);
   use `SFDialog`.

## 3. Where your change goes

Find the area in the [module map](docs/architecture.md#2-module-map) and put the code there. The short version:

- A new function the page calls (`pywebview.api.x`) goes in the matching `api_<domain>.py` mixin, not in `main.py`.
  `tests_architecture.py` fails when `main.py`, the `Api` class or a module grows past its ceiling, when a method is
  defined twice, and when `web/index.html` calls a method the backend does not have (calls from `web/*.js` are not
  checked yet).
- Nothing imports `main`. Mixins reach `main.py` globals through `from api_host import main`, and the number of such
  references per mixin is capped; prefer moving the helper into a module of its own.
- New page code goes in its own `web/<name>.js` (+ `.css`), loaded from `index.html`; `index.html` is size-budgeted.
  If the office page loads it and the phone app should too, add it to `link_office.ASSETS`.
- `config.json` is written only through `save_config` / `update_config` (or under `sf_config.CONFIG_LOCK`). Never hold a
  lock across `evaluate_js` or a subprocess.
- A user-visible feature needs a guide entry: an entry in `guide.json` and `data-guide="<id>"` on its element
  ([`docs/guide.md`](docs/guide.md)); `tests_guide.py` fails until both exist.
- Words the person reads are bilingual: `t('English', '中文')` in the page and the Japanese catalog in
  `web/i18n_ja.js` (`tests_*ja_scan.py`, `tests_cjk_scan.py` tell you what is missing). Text sent to agents follows
  `sf_lang`.
- A new AI program or connected service has a how-to: [`docs/adding-a-provider.md`](docs/adding-a-provider.md),
  [`docs/connectors.md`](docs/connectors.md).

### Applying a change to a running copy

`sfctl reload` hot-reloads `bridge_telegram.py` only. Everything else (`main.py`, `api_*.py`, `web/`, any new module,
and the other `bridge_*` / `tg_*` files) needs `sfctl restart`; tmux sessions survive it. If a change "did not take
effect", check this first.

## 4. Pull requests and releases

- Fork, branch from `main`, keep one topic per pull request, and describe the symptom, the cause and how you checked
  the fix. CI must be green.
- A user-visible change adds a `## vX.Y.Z` section to `CHANGELOG.md`, English first and Chinese second, with symptom,
  cause, fix and the test that covers it ([`docs/changelog-guide.md`](docs/changelog-guide.md);
  `tests_changelog_format.py` fails otherwise). Take the number from `python3 scripts/bump_version.py` (it picks one
  larger than every version on `origin` and the tags); the maintainer may renumber when merging.
- A purely internal change (refactor, tests, docs) goes under `### Internal` of the section being prepared, or
  needs no entry when nothing a user or contributor could notice changed.

How a release is made, for maintainers:

1. `python3 scripts/bump_version.py` (`--minor` for a feature), write the `## vX.Y.Z` section, run `./run_tests.sh`.
2. Commit with a message that starts with `vX.Y.Z`.
3. `scripts/release.sh` checks that the tree is clean and the message matches, tags, pushes the commit and the tag,
   and creates the GitHub release from the changelog section. Machines running ShellBot see the new version by comparing git commits.

## 5. This is a public repository

Everything tracked in git is read by strangers: code, comments, docstrings, test fixtures, docs and screenshots.

- No personal names (other than an author line), customer or company names, private hostnames or IP addresses, tokens or
  anything copied from a private conversation. Describe a report as "reported in daily use". `tests_repo_hygiene.py`
  checks the patterns it knows; it cannot check your judgement.
- Screenshots and test data use demo data (`qa-shots/` is public too).
- A secret never goes in a file, a log line, an argument or an error message; the system key store through
  `connectors.secrets` is the only place, and `mask()` is the one door text goes through before it is shown.
- Found a security problem? Do not put the details in a public issue. Report it privately from the repository's
  **Security** tab ("Report a vulnerability"); only the maintainers see it.

## 6. Where to ask

Open an issue for a bug (what you did, what you saw, what you expected, your OS and the output of `sfctl version`) or an idea (the problem first, then the shape of a solution). For a larger change, say what you plan
before you build it; the oversized files (`main.py`, `bridge_telegram.py`, `web/index.html`, `web/office.html`) may
only shrink, and a change that touches them is easier to merge when it lands in a new module
([where the next splits go](docs/architecture.md#9-where-the-next-splits-go)).
