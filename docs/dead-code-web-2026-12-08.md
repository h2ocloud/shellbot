# Dead front-end code in `web/` — 2026-12-08

Branch `chore/dead-web`, based on v0.74.0 candidate `8effca9`. Every removal below has no reference besides its
own definition, checked with `git grep -w` over `web/**`, `*.py`, `tests_*`, `docs/**`, `*.json`, and (for locals) a per-file
`grep -w` of the name. The list of never-read locals came from an acorn scope scan made by the earlier session
(its output was read, the scan was not re-run). Rules that come from code (`'sfb-' + x`, template literals, Python state names)
were treated as used.

Tests run on this branch (not the full `./run_tests.sh`): all 17 node tests `tests_*.js` (17/17, run after each
batch); `tests_scroll_history_gesture.py` 9/9; `tests_tab_login_ui.py` 22/22; `tests_sched_panel_ui.py` 44/44;
`tests_pending_rail_ui.py` 192/192; `tests_office_ui.py` 116/116; `tests_chat_draft_ui.py` 18/18;
`tests_office_objects_ui.py` 190/190; `tests_entry_row_ui.py` 174/174; `tests_office_ops_ui.py` 300/300;
`tests_board_new_ui.py` 109/110; an acorn parse of every inline `<script>` in `index.html` and `office.html`.

`tests_board_new_ui.py` fails one check, "[webkit] the form is in English: fields, chips, usage line, hint",
on this branch (twice, once alone) and in the same way with every `web/` file put back to `8effca9`. It is
not caused by these removals (the usage line it reads is filled in asynchronously; chromium passes the same
check). It needs its own look.

## Removed

| File | Name or selector | Lines | Evidence |
|---|---|---|---|
| `web/index.html` | `const ansiToHtml` (ANSI SGR to HTML converter for the old `<pre>` history overlay) | 112 | No caller in the repo. The overlay now writes the tmux `-e` capture straight into xterm (CHANGELOG-archive: "不再走自寫的 ansiToHtml"); only the archive changelog mentions the name. |
| `web/index.html` | `const AA_ORDER` (agent-status sort order) | 1 | Name appears nowhere else. |
| `web/index.html` | `.bridge-help` CSS rule | 1 | Class is set nowhere (web, Python, tests, docs). |
| `web/index.html` | local `container` in the sidebar drag `mousedown` handler | 1 | Assigned, never read in the handler. |
| `web/index.html` | local `dirty` in the preset rows (declare and two writes) | 4 | Written on input and save, never read. |
| `web/index.html` | local `isZh` in `doUpdate` release notes | 1 | Never read; the notes are not filtered by language. |
| `web/board.js` | `const isZh` | 1 | Local in the file's IIFE, never read; text goes through `SFJa.pair`. |
| `web/entry.js` | `const isZh` | 1 | Same. |
| `web/ops_state.js` | `const isZh` | 1 | Same. |
| `web/tablogin.js` | `const isZh`, `const host` | 2 | Same; `host()` had `isZh` as its only caller. |
| `web/schedules.js` | `const isZh` (5 lines), `const host` | 6 | Same; `host()` had `isZh` as its only caller. |
| `web/board_new.js` | `const clock` | 1 | Local, never read (`p2`, `hm` still used elsewhere). |
| `web/office_objects.js` | `const num` | 1 | Local, never read. The file is a phone asset, but a never-read local inside the IIFE changes nothing for the phone. |
| `web/pending.css` | `.pend-empty`, `.pend-full` | 2 | Classes set nowhere; `pending.js` builds no `'pend-' + x` names. Both added in `f2e81da` and never used. |
| `web/office.js` | `tabState`, `peerState`, `cliName`, `avatar`, `queueWords`, `loopOf`, `personKey` in the destructuring of `pure` (`SFOfficeCore`) | 0 (one line shortened) | None of them is read in `office.js` (only the header comments name `tabState`/`peerState`, which describe `office_core.js`). The exports stay in `office_core.js`; `office.js` is not a phone asset. |
| `web/chat.js` | `sameWords`, `inline` in the destructuring of `RULES` (`chat_rules.js`) | 0 (one line shortened) | Neither is read in `chat.js` (`inline` otherwise only occurs in the class name `cm-inline` and a comment). The exports stay in `chat_rules.js`. |

Total: 136 lines (`index.html` 120, `schedules.js` 6, `tablogin.js` 2, `pending.css` 2, five files 1 each), plus
nine unused names dropped from two destructuring lines.

## Candidates not removed

| File | Name or selector | Reason kept |
|---|---|---|
| `web/icons.css` | `.sx-status .sfi` (in a selector list with `.sx-pill .sfi`) | No reference, but `icons.css` is a phone asset (`link_office.ASSETS`) and removing it means trimming a selector list, not deleting a whole rule. Older version compatibility; also not checked in time. |
| `web/office.html` | `ST_COLOR` (line ~2750), `DAYMS` (line ~3133) | Never read, but each shares a line with used constants, and `office.html` is served to the phone. Older version compatibility; also not checked in time. |
| `web/office_holiday_draw.js` | `V` in the destructuring of `E` | Phone asset; only part of a line. Not checked in time. |
| `web/bots.js` (~644), `web/tabmodel.js` (~182) | `p`, `i` in a multi-name `const` | Only part of a declaration; not checked in time. |
| `web/board.js:32` | `timer` (holds the `setInterval` handle, never cleared) | Written, not read. The file's header says "It has no timer of its own" while line 102 starts a 20 s poll: worth a look, but it is behaviour, not dead code. |
| `web/index.html` (~2671, ~2844) | local `composing` in the two IME handlers | Mostly mirrors `_imeComposing`; it is the core input path (IME, Zhuyin). Not touched without a dedicated IME test. |
| `web/i18n.js` | 34 keys with no lookup found by the earlier scan (`chatThinking` … `boardNotTold`) | Not confirmed by the `tests_i18n*` scans in time; `i18n.js` is a phone asset and paired machines on older versions share the catalogue. Older version compatibility. |
| `web/index.html` | `.k-loop`, `.k-cron`, `.k-sched`, `.st-running` | Built in `index.html` (`loop-row k-${r.kind} st-${r.status}`, ~line 4896). Used. |
| `web/office_ops.css` | `.b-*`, `.g-e`, `.g-x`, `.op-s*`, `.op-t-*`, `.op-c-*` | Built in `office_ops.js` (`b-${lv}`, `g-${g}`, `op-s${span}`, `op-t-${tone}`, `op-c-${tone}`). Used. |
| `web/chat.css`, `web/office_objects.css` | `.cm-h2` … `.cm-h6` | Built in `chat_rules.js` (`cm-h${level}`). Used. |
| `web/office.html` | `.cm-note` | `office.html` builds `cm cm-${who}` from message data. Used. |
| `web/tabmodel.css` | `.tm-unknown`, `.tm-warn`, `.tm-ok` | Built as `'tm-' + st.cls`. Used. |
| `web/*.css` | `.tone-*`, `.c-*`, `.st-ran`, `.st-unarmed`, `.st-failing` | Built from data (`' tone-' + o.tone` in `chat.js`, `'c-' + e.cls` in `office.html`, `st-${m.state}` in `schedules.js`). Used. |
| `web/connect.css`, `web/deliverables.css` | `.cn-list`, `.pend-pills`, `#pend-jump-t` | Files owned by other agents tonight; not edited. |

Other checks:

- Unloaded files: every `web/*.js` and `web/*.css` basename is referenced from `web/`, `*.py` or a test
  (`git grep -lF <basename>`). None is unloaded.
- Functions: no function declaration or function-valued `const` in `web/` (outside the files owned by other
  agents) has a single repo-wide occurrence; the one hit, `bindRefreshStatus`, is an IIFE.
- `console.log`: none in `web/` (`git grep -n 'console\.log' -- web` is empty).
- Duplicate, fully overridden CSS rules: not done tonight.
