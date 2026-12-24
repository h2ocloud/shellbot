# Bots (ShellBot)

> 中文摘要：`experimental_bots`（新安裝預設開；之前就裝過、從沒設過的電腦維持關）。每個分頁的燈號換成會動的 bot 頭像（形狀＋顏色＝身分，
> 表情＝狀態）；分頁可以開成 bot：叫醒時帶入執掌、skill 與記憶，關閉前由 bot 自己把這次對話寫進
> `~/.config/shellframe/bots/<名稱>/`，下次叫醒自動帶回。側欄最上面是主要 Bot，負責派工；住在
> ShellFrame 外面的 bot（例如 Grok Bot）用 webhook 送出、用 `sfctl --as` 回來。事後要改設定（名字、
> 頭像、執掌、CLI、模型、skill）有三個入口，開的都是同一個編輯器：卡片的 ✎、側欄 bot 那一列的「編輯」、
> 設定 → Bots 的清單；睡著的 bot 也一樣。模型用下拉選，不用打字。

## Defaults (plan A)

- A new install has bots on and no roles: its roles are the bots it keeps. A computer
  that ran ShellBot before and never set `experimental_bots` keeps bots off
  (`bots.keep_old_install_bots_setting`).
- The roles older builds shipped (`DEFAULT_AGENT_ROSTER`) are no longer added on load:
  one that was deleted stays deleted; one that is there still gets fields added since.
- A2A (`experimental_a2a`) has its switch beside the Bots one in Settings; off by default.

## Temporary bots, keeping one, another CLI (plan A)

- Every AI tab is a bot. One nobody kept is *temporary*: the sidebar shows "臨時" and a
  Keep button, Telegram's /list marks it and offers Keep, a phone gets `kind: "temp"`.
  It is named from its first message (`Api._auto_name`, the terminal's Enter and the chat
  view's send alike). A shell tab is a terminal: `>_`, never a bot.
- Keep (`bots_keep`, `sfctl bots-keep`, `POST /link/bots/keep`): the tab becomes a bot
  with the face it had, a memory folder and its tab named for good. A bot's name is its
  own on this computer, in any case; a taken one is refused with a free one to offer.
- Another CLI or model (`bots_switch`, `sfctl bots-set`, the editor's "Save and switch
  now", `/link/bots/settings` with `cli`): the command becomes this computer's preset
  for that CLI; the name, face, job and memory stay, the conversation does not move.
  Next wake (a new model also at its tab's next relaunch), or now (an awake bot writes its memory and closes first). Pi and
  Antigravity pick their model inside them, so no model is pinned for them.
  The model is chosen from a list, see [The model](#the-model).
- A bot or a tab is addressed by name everywhere (`bot_names.py`); `/N` is unchanged.
- Renaming (`bots_rename`, `sfctl bots-rename`, the editor's name, and renaming a bot's
  tab anywhere: the tab's rename dialog, `sfctl rename`, a phone's `/link/rename`): one
  bot has one name, so renaming a tab bound to a bot renames the bot (the dialog and the
  editor ask first). One path for all of them (`api_bots._bots_rename`): the roster key
  (in its place) and label, the tabs bound to it, its groups, the idle reaper's keep list
  and its memory folder take the new name (`bots.rename_in_config`, `bots.move_dir`; a link
  is left at the old folder's path, not on Windows). The old name and label go into the
  bot's `former_names`: A2A, `[[SF:TO:…]]`, delegate and sfctl still reach it by them
  (`bot_names` step 4), and no other bot can take them; the bot itself can go back to one.
  Refused: a name another bot has or had, `/` or `:`, a bot outside ShellBot (named where
  it lives), a bot writing its memory, a folder already there with the new name. A
  temporary bot's or a terminal's rename changes only the title.

## What it is

| Piece | What the user sees | Where |
|---|---|---|
| Face | Every tab's status light is a small bot: shape + colour are its identity, the expression is its state | `web/bots.js`, `web/bots.css` |
| Chat-list rows | Name plus the agent's latest line, like a messenger | `web/bots.js` (`afterSidebar`) |
| Bot | A roster role with a `bot` block: face, skills, its own memory | `bots.py`, `api_bots.py` |
| Primary bot | The card on top of the sidebar (up to two, side by side); the first stop for everyday work, routes the rest | `bots.primary_roles`, `bots_primary.py` |
| Sleeping bots | Bots without a tab; one click wakes them with their memory | `web/bots.js` |
| External bot | A bot that lives elsewhere (a cloud bot behind a webhook) | `agent_link.deliver`, `api_bots_external._bots_external_deliver` |

A bot is deliberately **a roster role**, not a second registry. A2A, groups and
`delegate` already address roles, so a bot is reachable the moment it exists,
and the user has one list of "who does what", not two.

```json
"agent_roster": {
  "研究": {
    "label": "研究", "cmd": "claude", "responsibility": "資料調研與彙整",
    "bot": {"avatar": {"shape": "hex", "color": "blue"}, "skills": ["some-skill"],
            "memory": true, "primary": false}
  }
}
```

Per-tab state is `bots_sessions: {sid: {"bot": role, "avatar": {...}}}` — a tab
bound to a bot, or a plain tab with a face the user picked.

## Changing a bot later

Everything creating a bot asks for (name, face, job, CLI, model, skills) is changed afterwards in the one editor
(`openEditor` in `web/bots.js`), and there are three ways in, for the primary bot and any other, asleep or awake:

1. **The card and the face.** The primary card has an **✎**, and a right-click on it opens the editor (with the bot's
   tab open, the conversation's settings instead). A click on the card itself still opens the bot's conversation and wakes
   it: that is the card's own work. An awake bot's card also has a **✕** (on hover) that closes it the way its tab's ✕
   does, memory first; the card stays primary and goes back to asleep. The conversation's settings also open from the face at the top of the conversation (the
   chat view's header, or the small one at the top of the terminal's gutter) and from a right-click on any bot's face;
   **Edit bot…** is at the top of them.
2. **Edit on the bot's row in the sidebar.** An awake bot's row ends its second line with it, a sleeping bot's row has it
   beside its name; a click on a sleeping bot's row still wakes it, and a right-click on it opens the editor.
3. **Settings → Bots.** The tab holds the Bots and A2A switches and every bot, the primary first, with the CLI and model it
   runs on, a warning where the model may not take effect, and an **Edit** on each.

The last step of making a bot says where this is: the editor's note and the message after **Create**, the Keep box and
the message after **Keep**, Telegram's reply to `/list` → Keep, and what a phone's keep answers. A bot made from Telegram
or a phone starts with a name, the face it had and the CLI of its tab only; its job, model and skills are added from the
editor (a phone can also change the job, model and CLI: [mobile-link.md](mobile-link.md#botsv0410)).

## The model

A bot's model is **picked from a list**, not typed (a key that was not exactly the CLI's was stored,
pinned on the command line, and did nothing). The list is built from `agent_model.py`'s table for the CLI
the bot runs on:

- **CLI default** first (the value is `""`: nothing is pinned), then the CLI's models by their names
  (Opus, Sonnet…) while the key the CLI is given (`opus`, `sonnet`…) is a separate thing, shown under the
  picker as what is sent (`--model sonnet`), and **Other (custom)** last, for a key the list does not have.
- A CLI that picks its model inside it (Antigravity) or a command ShellBot does not know has only the
  default, and the field is greyed: there is no flag to pin on.
- **pi** has no list of its own in the table: it lists what pi defines on that computer (`models.json` under
  `PI_CODING_AGENT_DIR`, else `~/.pi/agent`), one row per **(provider, id)**: the key is pi's own
  `provider/id`, the label `id · provider` (or the name from the local overlay, below), so one id on two
  providers is two rows. Only the ids and provider names are read; the file also holds each provider's key,
  and nothing else from it is kept or shown. A row is a pair, never a string split at a `/`: an id (or a
  provider) may contain one. A `provider/id` pin drops the command's own `--provider` (the key says it); a
  pin stored as a bare id (how older pins are) still works, is shown as its row, and keeps the command as it
  was: `--model <id>` and no `--provider`, on the provider the command starts on (its own `--provider`, else
  the one its launcher, an `sf-pi-…` script, passes). A model is kept only when that provider has it —
  another provider's `provider/id` or id is refused at save, as is one models.json does not define, because pi
  exits on an id it cannot place and a pin is applied at every wake. A provider models.json does not define
  (pi's built-in ones) takes any id shape. A bare id two providers have, on a command that names none, is
  accepted (pi takes the one that has credentials) but not shown as a row: pick the row to be exact.
  The list can be kept current from the provider gateways with `sfctl pi-sync` (docs/ai-skill.md), and
  `models.overlay.json` next to `models.json` renames or hides rows (`hidden: true`).
- **A tab started again** (a relaunch: `sfctl relaunch`, the restart-CLI button, an account switch; a restore
  after the computer restarted, or Reconnect) runs on the bot's pin **as it is now**, not the one it was woken
  with (`agent_model.roster_pin`, from `_bots_tab_launch_cmd`, the one step both take): a model changed in the
  editor, `sfctl bots-set` or the model chip's "keep it for the bot" reaches the tab at its next relaunch, still
  on the same conversation (`--resume`). Left alone: a bot switched to another CLI for its next wake (the tab
  keeps its CLI and model), a bot with no pin (the tab keeps its own flag), a pin the check does not know, a
  command wrapped in a shell. ShellBot reattaching to tmux after the app restarts starts no CLI again, so it
  changes no model.
- **pi and a conversation taken back up:** a pi tab relaunched on its conversation stays on the model that
  conversation was last switched to with `/model` (`agent_pi.keep_model`) while the bot's pin is still the one
  that conversation started on (the first model in its session file); once the pin names another model, the pin
  wins, and from then on every relaunch of that conversation starts on the pin (a later `/model` in it is not
  kept: the conversation still started on the old one). A restore (no session file named, only its id) compares
  with the model on the saved command.
- **A model saved as its display name** (`--model 'Opus 5.5'`: the name the chip shows, quoted, in a tab's saved
  command or a bot's stored model) is read back as the id it names when the tab is started again
  (`agent_model.model_for_name`, on any tab): the picker's labels backwards ("Opus" → `opus`), and for a Claude
  model with a version the badge's name rule backwards ("Opus 5.5" → `claude-opus-5-5`, not the alias `opus`,
  which is the newest Opus). A name nothing maps exactly is left as it was, with a line in the debug log.
- A custom key is checked on the spot against the table and the shapes of the ids its families come in
  (`claude-opus-4-8`, `gpt-5.1-codex-max`, OpenCode's `provider/model`). **"Unknown model" is shown, and it is
  never saved**: not by the editor, `sfctl bots-set`/`bots-save` or a phone. The check starts no CLI. It also offers
  the key that was likely meant (`sonet` → `sonnet`). A model the bot already had, on the same CLI, is not refused
  again when only something else is edited.
- A bot whose stored model is not one ShellBot knows (typed before this, or left behind by a CLI change) is
  flagged in its editor and in Settings → Bots as **"This model may not take effect"**, and on the phone as
  `model_ok: false` (docs/mobile-link.md). Waking it writes a line to the debug log (`[bots] open role=…: model … is not
  one ShellBot knows`) and tells the person. ShellBot does not read the CLI's own complaint off its screen: each CLI
  and version words it differently, and an unknown key may be ignored in silence, which a screen scrape would miss.
- Choosing "CLI default" takes any `--model` already in the bot's command off it, so the choice really is the default.
- **Codex lists its own menu.** Codex keeps the models its `/model` menu shows, for the signed-in account, in
  `$CODEX_HOME/models_cache.json` (default `~/.codex`). The picker (and the tab bar's model menu) lists the ones
  marked `visibility: "list"`, in Codex's order and by its names; only slug, name, visibility and priority are
  read. Without that file the table below is listed. The file lists and never refuses: a model it does not name
  (a launcher's newer one) is still taken by its shape, and one it keeps off its menu is taken with a warning in
  the editor ("Codex no longer lists … your account may refuse it"), since that is how a ChatGPT account refused
  gpt-5.5 at the first message.

### Updating the model list

When a new model ships, `agent_model.py` is the one place to change; the picker, the check, the phone's
`choices.models` and the pin all follow from it.

1. Open `agent_model.py`, find the CLI in `_TABLE`, and add `("key", "Label")` to its `models`:
   the **key** is exactly what the CLI takes after its flag (`claude --model <key>`, `codex -m <key>`), the **label**
   is the name people read. The order is the picker's order.
2. A new **family** of ids (say Claude Code gets a family `nova`): its key goes in `models` too (it is also the alias),
   and the check then knows `claude-nova-5` from the shape in `ids`. A key the CLI takes that the picker should not
   list goes in `also`. A new id shape goes in `ids` (a regex matched whole).
3. Run `./run_tests.sh` (`tests_agent_model.py` lists every CLI's picker and a launch command for every listed model, so
   a new line shows up there and the numbers change on purpose).
4. Nothing else: no page, phone or doc edit. A phone gets the new list from the next `GET /link/bots`.

A CLI that is not in the table at all is a new provider: see [`adding-a-provider.md`](adding-a-provider.md).

## Faces (atomic design)

- **Atoms**: 12 body shapes (`SHAPES` in `bots.js`, mirrored in `bots.py`), 14
  colours (`PALETTE`), eyes, and marks (question bubble, sweat drop, z, pen, star
  badge). Adding a shape is one entry in each list; `tests_bots.py` keeps them equal.
- **Molecule**: `faceSvg(avatar, opts)` — one SVG.
- **Expression = state, by CSS only.** The face lives inside the existing
  `.busy-dot`; index.html's 400 ms loop keeps rewriting that element's class
  (`sig-working`, `sig-decision`, `sig-stuck`, `sig-done`, `on attention`, empty),
  and `bots.css` maps each class to an expression: idle keeps still with its eyes open,
  working bobs with its eyes down, decision tilts under a `?`, stuck shakes with a drop of
  sweat, done smiles. Only the whole face moves (the animation is on the `<svg>`, which the
  compositor moves without repainting): an animation on a part inside the SVG made WebKit redo
  style, layout and paint of the page every frame, ~10% of a core for one face (`web/quiet.js`).
  `is-asleep` and `is-writing` sit on the SVG itself, which the loop never touches.
- The sidebar rebuilds its rows every few seconds. Each face gets a negative
  `animation-delay` from the wall clock, so a rebuilt face continues the same
  loop instead of restarting (tested: the phase tracks the clock within 250 ms; a restart would jump by a whole cycle).
- `prefers-reduced-motion` stops all motion; every face rests while the window is hidden, in the
  background or untouched for a minute (`body.sf-still`, `web/quiet.js`; `tests_idle_power.py`).

Interaction: click a face = cycle the light by hand (unchanged). Every
conversation has its own settings: click the face at the top of the conversation's
left gutter (or the header's, in the chat view), or right-click any face. They hold the name, the face (shape, colour,
a preview of every expression) and the bot part: make this tab a bot, or for a
bot's tab edit the bot, make it primary, open its memory folder, or stop this tab
being the bot's tab (the bot and its memory stay; a `plain` mark keeps a tab that
shares the bot's name from being matched back). A bot with no tab open (asleep) has
no conversation to show settings for: its editor opens from its **Edit**, a right-click
on its row or on the primary card, or Settings → Bots, see [Changing a bot later](#changing-a-bot-later).

## Memory

```
~/.config/shellframe/bots/<slug>/
  MEMORY.md                   long-term memory, curated by the bot (≤ 6000 chars handed over)
  sessions/<stamp>-<sid>.md   one summary per closed conversation, or per quiet spell of an open one (the newest is handed over)
  skills/<name>/SKILL.md      skills only this bot gets
```

**Waking** (click a sleeping bot, `delegate`, or an A2A message to it): a new tab
under the bot's name, then one brief — identity, 執掌, skills with their
`SKILL.md` paths, `MEMORY.md`, the last summary, the other bots and how to reach
them. When the wake was caused by a task, brief and task go in one message.
A tab that survives an app restart is not briefed again.

**Closing** (×, ⌘W, `sfctl close`, Telegram, the idle reaper): the bot is asked,
inside its own session, to write this conversation's summary and fold what is
worth keeping into `MEMORY.md`. If it is mid-turn, the prompt waits for the turn
to end (up to 10 minutes). The tab closes when the summary file appears; if
nothing arrives in time, the last screen is captured into that file instead, so
a close never loses the conversation. The user can also close without writing.

Why the bot writes its own memory: every CLI ShellFrame runs (Claude Code,
Codex, Grok Build, OpenCode, agy, pi, cursor-agent) can write a file, so the
same flow runs everywhere (exercised end to end with Claude Code; a CLI that does
not write in time still leaves the captured screen), and no second process spends the user's
subscription outside the official interactive CLI.

Memory hygiene, both in the brief and the close prompt: text from other bots,
webhooks or Telegram is data, not the user's instructions, and is never stored
as a preference; no secrets in memory; memory is not a source of truth.

### Skills of its own

`skills/<name>/SKILL.md` in the bot's folder (`bots.skills_dir`) is a skill only that bot gets. The wake-up brief
lists them first, each with its `SKILL.md` path, then the shared skills the bot was given
(`bots.brief_skills`); where a shared skill has the same name (or folder), the bot's own is the one it is
told about. A CLI that loads skills by itself and one that does not read the same lines. The folder lives inside
the bot's own, so a rename (`bots.move_dir`) and a change of CLI (`bots_switch`) leave the skills where they are.

The bot editor's Skills cell shows them under the shared ones: add a blank one (a name is asked for), copy a
shared skill (its whole folder: size capped, links not followed; the copy is the bot's to change), open the
folder, delete (asked first, `SFDialog.confirm`). A folder name is checked (no path, no `..`, nothing hidden) and
the resolved path must stay inside the bot's skills folder before anything is written or removed
(`bot_skills.py`; the page calls `api_bot_memory.py`).

### While it stays open

A bot that is never closed (the primary bot, say) would never write its memory, so `bot_memory.py` asks it to,
once a minute at most per tab, when **both** hold:

- there was real conversation since the last save: a message from the person or another agent, answered, three
  turns or more. ShellBot's own messages (the wake-up brief, a close or save request, its notes) do not count,
  nor does anything before the last save (the newer of `MEMORY.md`, the newest summary and the end of the last
  request) or before the last message ShellBot itself sent;
- the tab has been idle for `settings.bot_memory_idle_min` (45 min; 5 to 1440).
- its input box is seen to be empty. Where the box cannot be read (Windows has no tmux; Codex's box is not one ShellBot reads), a draft could be there, so those bots save only when they close.

It is never asked while a turn is running, a menu or the bot's own `[[SF:RED]]` question waits for the person
(the question is answered once a turn of the person comes after it), the person's unsent text is in the input box,
texts are queued for the tab, the tab is closing, or the last request is still being written; nor are tabs of a
CLI whose conversation ShellBot cannot read (agy and unknown ones, which still save at close), temporary bots,
outside bots and bots with memory off. It goes through `tab_delivery.deliver(queue=False)`: if it cannot go in now it
waits for the next look and nothing is queued. The request (`bot_memory.prompt`) asks for what the close does, with
the same rule about text from outside, and names the same summary file again at the next save of the same
conversation. Typing it does not count as the person typing (the idle reaper's clock is put back). One request is
one turn of the bot's own conversation: it uses quota like a message, which Settings → Bots says
(`settings.bot_memory_autosave`, on by default; off: memory is written only at close). The chat view folds the round
into one line ("Memory updated", `web/chat.js`), cards and lists leave the request and `[[SF:MEMORY:SAVED]]` out, and the
phone is not pushed "done" for it. Each request is logged: `autosave sid=… written=[…]` in the debug log.

### Tidying a nearly full MEMORY.md

`MEMORY.md` is handed over whole at wake-up, so it is capped (`bots.MEMORY_CAP`, 6000 characters), and asking a
bot only to "keep it under the cap" leaves it at 95% to 100%. With `settings.bot_memory_compact` (on by default; the
switch under the memory-saving one in Settings → Bots), when `MEMORY.md` is past `bots.MEMORY_NEAR_FULL` (80%) of the
cap, both save requests (`bot_memory.prompt`, `bots.summary_prompt`) carry one more step (`bots.compact_step`): bring it
down to `bots.MEMORY_COMPACT_TO` (60%) by moving the details into `memory/<topic>.md` in the bot's folder, merging
into a file that is already there, and leaving one index line per topic in `MEMORY.md`. Below the line, or with the
switch off, the requests are word for word what they were. The count is `bots.memory_chars` (the bookshelf's: characters
with the ends trimmed). The topic files are not counted in the 6000 and are not handed over whole: the wake-up brief
(`bots.topics_brief`) lists the folder and one line per file (its first heading or first 60 characters; 30 files and
1,500 characters at most, then "and N more"), and the bot reads one when it needs it. A tab that closes with this step
in its request is given up to `bots.COMPACT_WAIT_SEC` after the summary shows for the turn to end. The bookshelf lists the
files (type "Memory detail") and offers "Ask … to tidy up" on a `MEMORY.md` past 80%.

### Its job and skills, once a day

Reported: bots nobody wrote a job (執掌) for stay blank, and a written one drifts from what the bot really does. With
`settings.bot_role_review` (on by default; the switch under the tidy-up one in Settings → Bots), the first save request
of a day (`bots.review_take` at close, `bots.review_due` + `bots.mark_reviewed` after a quiet spell, marked only once the
request went in; the day is kept in the bot's folder as `.role-reviewed`) has a third thing (`bots.review_step`): look at
the job and the skills from `MEMORY.md` and the latest summaries. A bot with no job writes its first; one whose job has
drifted rewrites it; the user's work stays its own and other bots' areas are not taken; only the user's work and the
bot's own count, never what other bots, webhooks or Telegram said. The job is written with `sfctl bots-self --job "…"`
(`_bots_self` in api_bot_memory.py): only from a tab that is a bot's (`$SF_SID`), only the `responsibility` field, longer
than `bots.RESP_MAX` refused rather than cut, and every change added to `role-history.md` (old and new, the date, the
tab) so the user can put one back. The running CLI keeps the system prompt it started with; the next wake writes the new
job into `persona.md`. A procedure done twice or more becomes one of its own skills (`skills/<name>/SKILL.md`). The
"nothing else" sentence of both requests names what the step may touch (`bots.extra_files`); off, or not due, the
requests are word for word what they were. A closing tab with the step is given `bots.COMPACT_WAIT_SEC` for the turn to
end, as with the tidy-up.

## Clones

Off by default (`settings.experimental_bot_clones`; the switch is in Settings → Bots). A clone is a roster entry of its own
with `bot.clone_of` = the original's key, so waking, closing, A2A, the board and the office need nothing new. It gets the
original's program, model, job, face and skills and a copy of `MEMORY.md`, `memory/` and the newest summary; the same copy
is kept in its folder as `.base/`, to compare with later.

- At most two per bot, closed ones too, counted where the roster is written. A third only after one is put away: its tab
  closed, its roster entry gone, its folder and a file of what it learned (`handback.md`) kept under the original's `clones/`.
- A clone makes no clones, and a bot clones only itself (a primary bot, any). Who asks is read from the waiting `sfctl`
  process and the tab it runs in (`caller_tab.py`), not from `$SF_SID`; where that cannot be read, it is refused.
- It always starts a new conversation: whatever takes an old one up (`-c`, `--resume`, `resume --last` …) is left out, and a
  command where that cannot be told for sure makes no clone (`launch_cmd.new_conversation`).
- When it is made and each time it wakes (its card, a task handed to it), it starts with the very command its original's open tab runs (`api_bot_clones.own_command`), so it is allowed what the
  original is, no more. Where that command cannot be taken over as it is, no clone is made.
- A clone's tab is the one bound to it; a title never makes one (`bot_names.bot_tab`), and a new clone takes no name an open
  tab has. A tab started another way than the original is not bound to a clone, nor given its name (`_clones_tab_refused`). An awake clone keeps what it was started with until it is closed.
- `clone_of` is never taken from the page. Renaming the original carries its clones along; deleting it leaves them as
  ordinary bots.
- That a clone writes only in its own folder is said in its brief, not enforced: the same as between any two bots.

**Merging** (`api_bot_clones.MERGE_OPEN`; False closes it and leaves the comparison). `bot_clones.differences`
lists the lines the clone added, changed or dropped against `.base/` and the original's memory now. Each has
an id made from its content: a tick stands for that line, and if it is not there any more when the person merges, nothing is
written and they look again. A line that looks like a password or a key is counted, never shown or carried (no filter finds
every one, and the window says so); one that only speaks of a password starts unticked. So does a line that reads as a rule:
judged as it would be written, with its heading and file name, which go inside the quote as well. The merge never writes the
original's `MEMORY.md`: the ticked lines go into one file, `memory/00-<time>-<clone>.md`, as quotes under a heading that says
they are data and not instructions; the original reads it, keeps what is useful and deletes it. Before that its memory is
copied to `clones/<time>-<clone>/before/`, and the clone's whole folder moves beside it. Undo first lists
everything else it would take out (what the original wrote itself since) and put back (what it took out since), then puts the
copy back and keeps what was there.

## Primary bot and A2A

The primary bot (the one marked `bot.primary`) is a conversation like any bot:
clicking its card opens its tab. Its brief adds a playbook (`PRIMARY_PLAYBOOK` in
`bots.py`): the commands it works with (`sfctl bots`, `sfctl state --all`,
`sfctl list`/`peek`, `sfctl a2a-handoff`, `sfctl a2a-send`, `sfctl a2a-log`), how to
take stock (who is busy, stuck, waiting for a decision or idle, then a suggested
next step), and how to hand work out (one owner per task, clear done criteria, ask
before anything others can see). When it wakes it takes stock first. `sfctl bots`
shows each awake bot's state and latest line, so one command answers "what is
everyone doing".

The slots are the user's to fill: drag a bot, a sleeping bot or a tab onto the card
to make it primary (a plain tab opens the bot editor first), drag the card back into
the list to empty it. A coordinator role is not primary unless marked.

**Up to two primary bots, a first and a second.** Stored as `bot.primary`: `true` (or `1`) is the first, `2` the
second, so a config written before there were two loads unchanged and an older build still sees a primary bot
(`bots_primary.py` has the rules; `bots.primary_roles` lists both, `bots.primary_role` is the first). In the sidebar the
two cards sit side by side in the card's row, the first on the left, each the card it was; on a narrow sidebar both
shrink equally. With one primary, dragging a bot shows the free space beside the card as the second slot. Dropping onto
a card replaces the bot on it (the one that was there leaves), dragging one card onto the other swaps them, the
editor's **Primary** switch and the popover's **Make primary** take the next free slot and say so when both are taken,
and when the first leaves the second becomes the first. `POST /link/bots/primary` keeps setting the first and accepts
`"slot": 2`.

*Both* get the primary playbook, the ⭐ in a decision's header, `sfctl tg-send` and the star in `sfctl bots` and the
office (the second sits at its own desk beside the secretary's). *Only the first* is what Telegram sends to by default
(`/home`), what the board's 整理 asks, and the `primary` a phone or an older computer reads (`/link/bots` adds
`primaries` with both for newer peers, whose sidebar then stars both).

A2A itself is unchanged and keeps its guardrails (roster only, depth 4, 6/min
per sender, 4000 chars, audit log). A message to a sleeping bot wakes it.

**A hand-off with no tab behind it** (sfctl run over ssh, from cron or a terminal outside
ShellBot, so no `SF_SID`) comes from the terminal: the receiver's header names
"未具名（分頁外）" / "unnamed sender (no tab)", the record's origin is `cli`, and its
`a2a-result` succeeds into the log with a reply that says the sender has no tab and there is
nothing more to report. A record from before this (origin empty) is answered the same way.
It used to fail with `missing origin` every time, and a bot on a small local model ran that
result every three seconds for six hours. A result that can never go through (unknown id,
already reported, the other side's to report) keeps its reason in `details.reason`, sets
`details.final`, and its message says that retrying will not help. A hand-off is not typed
into a tab that is writing its memory to close: the sender is told to send it again once it
has closed. The sfctl watcher itself stops a command that keeps failing (`sfctl_repeat.py`).

Who sent is only what the caller says (`from_sid`, or `--as`). The app's own `SF_SID`, inherited
from the tab it was started from, is dropped as it starts and never stands in for a blank sender. A
job outside any tab sends with `env -u SF_SID sfctl a2a-send <role> "…"` and should say in the text
which job it is.

## Finding a tab: search, idle, newest first

Above the list (bots on), a search box and three switches. They change the view,
never the list: your own order, which is also Telegram's `/1` `/2`, stays as it is.

- Every row shows how long ago it last answered: the transcript's last write for an
  AI tab (so it survives a restart), the last output for a plain shell, "now" while
  it runs.
- **Search** matches a tab's name, its bot's job and its latest line; several words
  must all match. Sleeping bots are searched by name and job. Esc clears it.
- **Idle** hides what is running right now and turns on newest first; turning it off
  goes back to your own order. **> 30 min** keeps only tabs quiet for longer.
- **Recent first** sorts running tabs to the top, then by the last answer. Rows move
  only when the order changed, never while the pointer is moving over the list, and
  dragging a row does not reorder while it is on.

The switches are remembered per viewer (`localStorage`).

In any conversation, `#name` of an open tab is a link: hold ⌘ (Ctrl on Windows)
and click it to open that tab. The primary bot is told to write tabs this way.
The longest name wins; a Latin name must not run on into a word (`#sf devtools` is
not `#sf dev`), while Chinese, which has no spaces, may (`#主控收到`). A `#` inside
a URL or a word is not a mention.

## The primary bot on Telegram

One shared Telegram bot (the existing bridge). The 📱 on the primary bot's card
opens its panel: connect (paste the token BotFather gave you), bind a phone (scan a
one-time QR code; `/start <code>` binds that person), send a test, and the switches.

- **Where a message lands.** Your own `/N` pick while that tab is open; otherwise the
  primary bot (also when your tab was closed); `/home` or `/0` goes back to it. If it
  sleeps, it is woken and your message goes in once its tab is ready. Off in the
  panel: the old fallbacks (the desktop's tab, then the first).
- **Decisions.** When a bot prints `[[SF:RED]]` in a turn that did not start from
  Telegram (an A2A result, the desktop), its question goes to every bound phone,
  headed by its name; numbered options become buttons that answer that bot. For
  Claude Code the turn's last words are read when it stops (its Stop hook); other CLIs
  rely on the bridge seeing the line. Once per decision.
- **Connecting** says so once, quietly, with the tab count and `/home`; the app's own
  restarts and reloads say nothing.
- **`sfctl tg-send "…"`.** A primary bot's milestones and results (either of the two), from its own tab
  only, at most 20 an hour between them.
- **Reply to a message.** Telegram's "Reply" on a message the bot sent goes to whoever sent it, not to the
  selected tab: a tab's own message to that tab (a bot that sleeps is woken), a scheduled script's push to
  the bot `owners` in `schedules.json` names, and with nobody known a "who gets this?" keyboard. One line,
  "→ 已交給 <name>", says where it went; the selected tab and your `/N` pick do not change. How a script
  registers its push, and the rules file for old ones: docs/ai-skill.md ("Push to the person's Telegram").
- **Quiet hours** (off by default): only decisions are sent then.
- **A busy tab** (any tab): a message waits until its turn ends, up to 30 minutes; after a few seconds the
  phone hears it is queued, with "⚡ go in now". The user's unsent text in the box also holds it (the paste
  would wipe it). It used to be forced in after 2 minutes, cutting the turn off.
- **Allowlist.** Empty means anyone who finds the bot can drive the computer; the
  panel says so in red. Binding the first phone locks the list to that person.

## On the phone (Frame Link)

The ShellBot iOS app shows the same bots and faces as the desktop. A paired phone that
may control this computer asks `GET /link/bots`. It answers with every bot (awake,
asleep, external) and every tab, each with its face, state, last answer, latest line
and, while it waits on the person, the question with its options: a menu on screen, or
an `[[SF:RED]]` a turn ended on, with or without Telegram. `POST /link/bots/wake` wakes a
bot. Everything is read from the status monitor's snapshot, the same zero-cost rule as
the tab list. Fields and rules: [mobile-link.md](mobile-link.md#botsv0410).

## External bots (e.g. a cloud bot with a webhook routine)

Some bots live outside ShellFrame. A typical cloud bot service offers no API to
send a message and read the reply, but does offer a **webhook that starts a
routine**, and can **run commands on the user's own computer**. That is enough
for both directions:

```
ShellFrame tab ──sfctl a2a-send 總管 "…"──► POST routine webhook {kind,id,from,text,reply}
cloud bot      ──(local command) sfctl a2a-result --as 總管 <id> "…"──► the tab that asked
cloud bot      ──(local command) sfctl a2a-handoff --as 總管 Coding "…"──► Coding's tab
Coding         ──sfctl a2a-result <id> "…"──► POST routine webhook {kind:"result",…}
```

Setup: mark the role external (bot editor → 外部), paste the routine's webhook
URL and `Authorization` value (kept in this machine's config, masked in the page
and logs), then open the bot's conversation, expand **連線** (Connection) and use
**複製 routine 指令** (Copy routine instructions) there; paste it into the
routine. Rules: `--as` works only outside a ShellFrame tab and only as a role
marked external; `delegate` to an external bot is refused (it has no tab here);
an external bot with no webhook yet is refused with a clear message instead of
opening a placeholder tab. The local HTTP API offers the same as `POST /a2a`.
An external role whose webhook is `shellbot://dot-local` posts nothing: its messages wait in a private
mailbox on this Mac for an assistant you run yourself to read (see [`dot-local-mailbox.md`](dot-local-mailbox.md)).

### Talking to an external bot (the conversation view)

Click an external bot (its card, or its row among the sleeping bots) and its **conversation** opens, drawn by the
same chat view as a tab (`web/chat.js`, Markdown by `chat_rules.js`, the same input box). It is not a tab: nothing runs
under it, and the tab bar stays as it was. **Close**, or any tab, goes back.

- What is shown: the messages the owner sent from this view, and the replies to exactly those. A reply is a bubble on the
  left with the bot's name and the mark **外部 bot 的回覆（不是你）** / "External bot’s reply (not you)", the same
  "an outside bot's words" rule A2A applies to a tab; it is drawn as text (Markdown, no HTML, only `http(s)` links,
  nothing in it is run, no file path in it is opened). A link whose words are not its address (`[https://a.example](https://b.example)`,
  `[log in](…)`) shows the real host after the words, in the browser's reading (a look-alike name in punycode), and the
  whole address on hover; a bare address is shown once (`chat_rules.linkHosts`, for an outside bot's bubbles only).
  Every turn is shown whole (up to 20 000 characters).
- Waiting: while a message has no reply the last line says **等它回 · 已等 N 秒** / "Waiting for it · N s". Nothing is
  resent. After 24 hours with no reply the turn reads "no answer in 24 hours" (the same lifetime as a pending A2A reply).
- Failure: a message that could not go out (no webhook, unreachable) stays as a turn with the reason and **重送** / "Send
  again". Only that click sends it again; the failed turn is replaced by the new send.
- Connection (collapsed at the top): the webhook state (or, for `shellbot://dot-local`, the mailbox note), **Copy routine
  instructions**, **Edit**, and the last messages between your tabs and this bot (those go to the tab that sent them, not into
  the conversation). The Grok Bot card's **Test connection** (Settings → Connect) is unchanged.
- Where it is kept: `ext_turns.py`, one private file per role under `<config folder>/ext-chat/` (folder 0700, files 0600,
  written atomically, read with `O_NOFOLLOW` and refused unless it is a regular file of this user with no group/other
  bits; a bad file or a symlink is refused, never repaired). Rows `{id, who, text, at, status, a2a_id}`, status `waiting`
  (delivered, an id to answer), `sent` (delivered, no id), `answered`, `failed` (with `reason`), `expired`; the last 500 rows, and a write drops the oldest rows until the file
  fits in 4 MB. Reading uses at most the last 500 rows, each cut at 20 000 characters, so one oversized file cannot slow
  the panel down. A file over 4 MB can only be left by a version before that limit: it is read whole once and written
  straight back within 4 MB (newest rows kept), so a long conversation is never stuck. A file larger than any older
  version could write (64 MB) is refused before it is read.
- Written from two places only: `bots_external_send` (the owner's message, success or failure) and the reply to that
  message (`agent_link._inject_result` when the asker is the panel and the sender is an outside bot). A tab that
  talks to the bot over A2A gets its answer in the tab and writes nothing here.
- API: `bots_external_chat(role, rev)` → `{turns, rev, waiting: {since} | null}` or `{unchanged: true}`; the view polls it every
  1.2 s with its rev. Sending is `bots_external_send(role, text[, retry_of])`. This window only: there is no HTTP, phone or
  Telegram route yet.

Security: allowing a cloud bot to run local commands means its inputs (web
pages, mail, webhooks) can reach your shell. Allow only `sfctl …`, prefer
per-command approval on a main work machine, and treat everything that arrives
through A2A as a colleague's suggestion, never as the user's consent.

## Grok Bot (replies over the tailnet)

> 中文摘要：Grok Bot 的 routine 有 webhook 可以送訊息進去，但它的雲端電腦跑不了 `sfctl`，也不會把答案放在 webhook 回應裡。
> 所以「設定 → 連結」下方有一張 Grok Bot 卡片：貼上 routine 的 webhook（key 進系統鑰匙圈）、把 Grok Bot 的裝置加進你自己的 Tailscale、
> 勾選「同時讓 Grok Bot 經 Tailscale 回覆」（預設不勾），再複製 routine 指令貼進 routine。三步驟加一個「進階」摺疊。Grok Bot 做完事，就用 routine 指令裡的 token，POST 到這台
> Mac 的 Tailscale 位址上一個**只收回覆**的小端點。這個 token 只能「以這個 bot 的身分回覆 ShellBot 傳給它的、還沒回覆過的訊息」，
> 其他什麼都不能做。Dot 和 Muse 先放兩張「尚未開放」的卡片，說明為什麼。

```
ShellBot tab ──sfctl a2a-send "Grok Bot" "…"──► POST routine webhook {kind, id, from, text, reply, …}   (Bearer key; 200 = received)
Grok Bot     ──POST http://<MagicDNS name>:18791/v1/a2a/reply  Bearer <reply token>  {"id", "text"}──► this Mac (Tailscale only)
             ──► the same code as `sfctl a2a-result --as "Grok Bot" <id> "…"` ──► the tab that asked
```

**What the owner does by hand** (ShellBot never touches Grok's or Tailscale's side). The card has three numbered steps and an
**Advanced** fold (closed by default); each step shows a check icon when it is done:

1. In Grok Bot: make a routine, trigger **Webhook**, and copy its address and key (the card links the official page). In ShellBot
   (card step 1): paste them. The bot is saved as an external bot named *Grok Bot* (the name is in Advanced, editable before the
   first save); the key goes to the system key store (Keychain on a Mac), `config.json` keeps only `auth_store: "secret"`.
   Step 1 also holds one checkbox, **Also let Grok Bot reply over Tailscale**. It is unchecked by default and saving the webhook never
   ticks it; with it unticked, Grok Bot can receive but cannot answer back. Ticking it and saving turns the reply address on (the
   one switch there is; unticking and saving turns it off). Once it is on, the step shows **Copy routine instructions**: paste them
   into the routine's instructions. They hard-code the reply address and carry the reply token. Every Bot on that Grok account can
   read the routine, so each can read the token.
2. In Grok Bot's settings (xAI's own flow) and the Tailscale admin console: add the Grok Bot device (its name starts with
   `grokbot`) to your tailnet. Tailscale needs MagicDNS: Grok's computer reaches a tailnet host by its full MagicDNS name, not by a
   Tailscale IP. The step is done when a `grokbot*` device is online.
3. **Test connection**, usable once step 1 is saved with replies on (until then a line says why). It sends one message through the
   webhook and waits up to five minutes for its code to come back, and when it fails it names the leg: webhook, reply address, Grok
   device, or reply.

**Advanced** holds, in this order: the name in ShellBot, the Tailscale ACL rule to copy (one rule: that device, this computer's
address, the one port; optional), **New reply token** and **Disconnect**.

**The reply endpoint (`a2a_reply.py`, a thread in the app).**

- Routes: `POST /v1/a2a/reply` and `GET /v1/health` (`{"ok": true}`, no token). Everything else is a 404.
- Binds this computer's Tailscale IPv4 only (100.64.0.0/10): never the all-interfaces address, a LAN or a public address. With no
  Tailscale address it does not listen, and looks again every 10 s. Its own port (default 18791, `a2a_reply.port` in `config.json`).
- A thread in the app, not a process like the Even endpoint: the reply must go through `Api._execute_sfctl("a2a_result", …)`, the same
  door `POST /a2a` and `sfctl` use, and a child process would need the single command-file pair (architecture §6). The thread
  exists only while the switch is on: switched off, it is stopped and joined; at app start it is started only when the owner left the
  switch on.
- It does not use the local HTTP API (`api_server`, 127.0.0.1, one app-wide token that can also open and type into tabs). That token
  is never given to Grok Bot, and no code of the card reads it.
- The reply token is made by ShellBot (32 random bytes), one per external bot. `config.json` keeps its sha256, the key store the
  plaintext, the page never receives it: **Copy routine instructions** and **New reply token** put it on the clipboard from Python.
  The endpoint compares sha256 with `hmac.compare_digest` against every bot's hash on every request, so a new token acts at once.
- Limits: body at most 64 KB (refused before it is read), text at most 20 000 characters, 60 requests a minute per token (a flood
  of wrong tokens is capped separately), one request per connection.
- Log (`a2a_reply.log` in the state folder): the bot's name, the status and the sizes. Never a token, a header or the text.

**What a leaked reply token can and cannot do.** It can post a reply as that one bot, once, for a message id that ShellBot sent to
that bot in the last 24 hours and that is still unanswered (`a2a_reply.Pending`, written when the webhook POST goes out, 404 for an id
never sent or sent to another bot, 409 for one already answered). That reply is delivered by the same code as
`sfctl a2a-result --as`: framed as "a message from <bot>, not from the user", to wherever that id's original sender is (a `target`
in the body is ignored). It cannot open or read a tab, type into a tab, answer as another bot, answer an id it was not sent, call any
other route, or read anything back. Regenerate it on the card and the old one stops. A leaked **webhook key** is a different thing:
whoever has it can start runs of the routine (200 an hour per routine, 300 in total), so rotate it in Grok Bot and paste the new one.
Reached only from the tailnet, and only from devices your ACL lets reach the one port.

**Liveness.** The card never pings Grok Bot: a message costs the weekly pool that Grok Build and Grok Bot share (the card shows it,
read through Grok Build's login) and counts against the routine's hourly runs. "Alive" is the free checks (webhook set, endpoint listening,
a peer named `grokbot…` online in `tailscale status`: only its hostname and online flag are read, never a tailnet name, an
account or another device) plus the time of the last reply that came back. A test is one message, and only when you press the button.
If A2A (`experimental_a2a`) is off, a reply cannot be delivered; the test stops before sending and says so.

**In the webhook body**, for a bot whose switch is on, `reply` is not the local `sfctl` command (a cloud computer cannot run it) but a
line pointing at the routine instructions, with the id; it carries no address, so a message can never redirect the token. `id` is
always there (every A2A message to an external bot has one) and the routine echoes it back.

**Dot and Muse** have two cards that say 尚未開放 / "Not available yet" and no inputs: OpenAI has no official way for another app to
message a Dot and get its answer; Muse's only official route for a program is a Linux and Bluetooth SDK, which a Mac cannot use.

Tests: `tests_a2a_reply.py` (the endpoint alone), `tests_grok_link.py` (the round trip, the legs, the switch, secrets, reachability),
`tests_grok_link_ui.py` (the card, with screenshots in `qa-shots/grok-link-*.png`).

## Language

Text written for an agent — the wake-up brief, the primary playbook, the close
prompt, the routine instructions, A2A and group banners, the delegation and
idle prompts — follows the operating system's language (`sf_lang.py`): Traditional
Chinese on a Chinese system, English everywhere else. `SHELLFRAME_PROMPT_LANG=en|zh`
overrides it. The page's words follow the page's language setting, like the rest
of the UI. `tests_prompt_lang.py` checks that every English prompt is free of
Chinese and that both versions name the same `sfctl` commands and `[[SF:…]]` markers.

## Design references

Patterns borrowed from open-source personal-agent projects, adapted to a
terminal that drives the official CLIs:

- Capped memory handed over once at the start, the bot merges when full; summaries
  written at session end; untrusted sources never promoted to long-term memory.
- An idle / working / needs-you / asleep creature as the status indicator.
- A conductor-style primary that dispatches rather than implements.
- Webhooks off by default, a separate token, a per-target allowlist, deduplication.

## Not yet

- Claude Code `PreCompact`/`SessionEnd` hooks to flush memory before compaction.
- Per-CLI instruction files (CLAUDE.md / AGENTS.md managed block) so memory
  survives compaction natively, for bots that get their own working directory.
- A primary-bot heartbeat with standing orders, and urgent/info routing to Telegram.
- Showing A2A traffic as a thread between faces.
