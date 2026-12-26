# ShellBot architecture

> 中文摘要：ShellBot（程式碼與設定檔裡仍叫 ShellFrame）是「pywebview 前端 + Python 後端 + 每個分頁一個 PTY/tmux」的桌面終端，
> 專門跑 AI CLI（Claude Code、Codex、opencode、pi、Grok Build、Cursor Agent）。後端唯一對前端的介面是 `Api`
> 物件；它由 `main.py` 的核心加上 `api_*.py` 的領域 mixin 組成。新增功能時，先在
> 下面的模組地圖找到所屬領域，放進對應的 mixin 或模組；`tests_architecture.py`
> 會擋住 `main.py` 再次膨脹、mixin 反向 import main、同名方法互蓋。
> 依賴方向與循環見 §8；三個超大檔（`web/index.html`、`bridge_telegram.py`、`main.py`）與 `web/office.html`
> 只准變小，下一步往哪裡拆見 §9。

This page is the map. Read it before adding code, and keep it current when a
boundary moves. Gotchas and release mechanics live in
[`DEVELOPMENT.md`](../DEVELOPMENT.md); how to set up, test and send a change is in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).

How to read a row: **Owns** is what the module is the one place for; **Entry points** are the names you will
grep for; **Tests** are the files that fail first when you break it. Longer rules live in the linked `docs/*.md`,
not here.

## 1. Shape of the system

```
 web/index.html + web/*.js (xterm.js; strings in web/i18n.js)      external ingress
        │  pywebview js_api (one thread per call)                   ├─ Telegram / LINE bridges
        ▼                                                           ├─ sfctl CLI (command files)
 ┌───────────────────── Api ──────────────────┐                     ├─ local HTTP API (api_server)
 │ main.py core: sessions, input, readiness,  │◄────────────────────┤─ Frame Link peers (frame_link)
 │ delegation, restore, config persistence    │                     ├─ agent hooks (sf_agent_hook)
 │ + api_*.py domain mixins (accounts, link,  │                     └─ phone app (link_office, sf_push)
 │   bridges, remote, status, update, …)      │
 └──────────────┬─────────────────────────────┘
                ▼
 domain modules: agent_status, usage_probe, account_manager, frame_link,
                 bridge_telegram, bridge_line, state_store, bots, connectors/, agent_*
                ▼
 OS adapters:    tmux (macOS/Linux) · pty · winpty/ConPTY (Windows) · pasteboard
```

`main.py` is the composition root: it owns module-level state (config file
paths, `ACCOUNT_MANAGER`, platform flags, the `Session` class) and builds one
`Api` instance that pywebview exposes to the page. The page is `web/index.html` (markup, CSS and one large inline
script) plus about 35 `<script src>` modules loaded before that inline script; a few of them (`office_core.js`,
`chat_rules.js`, `bots_kit.js`) are pure leaves that the phone app's office page reuses.

## 2. Module map

Tables are grouped by domain. `*` after a test name means "and its `_ui` sibling"; the UI tests drive a real browser
(Playwright) and read the page through a stand-in or real Python side.

### 2.1 Core (composition root and the `Api` mixins)

| Module | Owns | Entry points / tests |
|---|---|---|
| `main.py` | The composition root: `Session` (one PTY/tmux pane), the `Api` core (session lifecycle, input and paste, startup-dialog and readiness gating, delegation, restore after restart, config load/save, `hot_reload_bridge`), single-instance, app start. Sized by `tests_architecture.py` | `load_config` / `save_config` / `update_config`, `Api.write_input`, `_execute_sfctl` (in `api_remote`); `tests_architecture.py`, `tests_restore_resilience.py` |
| `api_host.py` | The late-bound `main` handle the mixins use for main.py globals (§5 rule 2) | `bind(globals())`, `main.<name>`; `tests_architecture.py` caps the references per mixin |
| `api_accounts.py` | Claude/Codex account profiles, switching (carries the transcript, resumes the conversation), login capture, provider install, usage | `tests_accounts.py`, `tests_account_usage_i18n.py` |
| `api_bridges.py` | Start/stop the Telegram and LINE bridges, register tabs, keep bridge slots in sync | `tests_bridge_autostart.py`, `tests_bridge_start_race.py` |
| `api_desktop.py` | Open files/URLs, clipboard text/images/files, drag-and-drop pasteboard | `tests_clipboard_copy.py`, `tests_drop_paths.py` |
| `api_extensions.py` | Plugin loading and events (a plugin enabled in `config.plugins`; no marketplace), AI-skill install | `tests_ai_skill.py` |
| `api_history.py` | Scroll-back history overlay (transcript, then pyte, then tmux capture) | `tests_history_*.py`, `tests_alt_screen_history.py` |
| `api_link.py` | Frame Link panel: pairing, remote tabs, remote input/stream/files; `link_peer_bots` and `link_peer_tasks` (the paired machines' bots and task lists, kept by `link_bots`) | `tests_frame_link.py`, `tests_link_*.py` |
| `api_remote.py` | The sfctl command-file watcher, the `_execute_sfctl` dispatcher (one 1,165-line `_execute_sfctl_cmd`, see §6), the local HTTP API server start | `tests_hardening.py`, `tests_connectors_api.py` |
| `api_schedules.py` | The Loops panel's schedule list (user LaunchAgents): the plist folder, `launchctl list`, toggle a job, the edit prompt. Which labels are the user's own comes from `schedules.json` in the config folder, never from code | `tests_sched_api.py`, `tests_sched_panel_ui.py` |
| `api_status.py` | Agent status: hook events, status-hook install, the status monitor thread (the status monitor reads a tab's conversation here; the readers of `agent_detail` only read the result) | `tests_status_*.py`, `tests_state_hook_overlay.py` |
| `api_update.py` | Version, changelog, self-update, app restart | `tests_update_*.py`, `tests_restart_wait.py` |
| `api_voice.py` | Speech-to-text settings and the in-app microphone: it records raw 16 kHz PCM (a `.wav` when it stops), `mic_partial` gives the words so far from the local engine only while it records, and the floating microphone opens a review box (`mic_send_text`) instead of typing straight into the tab | `tests_voice_gate.py`, `tests_mic_stt.py`, `tests_stt_local.py`, `tests_mic_review.py` |
| `api_voice_control.py`, `voice_control.py`, `voice_hotkey.py` | Voice control (`settings.voice_control.enabled`, experimental, off by default): the Ctrl+Option+V hotkey (Carbon, registered only while the setting is on), a press that starts the chat microphone's recorder (the page shows the words so far) and a second that transcribes with the on-device engine only, brings ShellBot forward and opens a review box; Enter there calls `voice_control_send`, which types the words into the chosen tab. `voice_control` is the pure part (settings, which tab, the local engine run that always deletes the recording); `voice_hotkey` is the Carbon registration (one `Hotkey` per key: V here, M for voice mode), a leaf | [`voice-control.md`](voice-control.md); `tests_voice_control.py`, `tests_voice_review.py` |
| `api_voice_mode.py`, `voice_mode.py`, `voice_tab_switch.py`, `web/voice_mode.js` | Voice mode (`settings.voice_mode`, experimental, off by default, macOS 26+; in Settings → Advanced right after "Operate this computer", and only with both of its switches on, since it is that feature driven by voice): Ctrl+Option+M or the tab bar's button, and the default microphone goes through a pipe (never a file) into sf-speech (`--stdin --gap 0.8 --bar`, `apple_speech.py`); the audio passes through a pump that keeps its last minute in memory (`voice_mode.PcmRing`, never a file) and, unless the person chose all Apple, whisper rewrites each sentence from its own audio in a worker thread (`stt_server.text_within`, 2 s at most, else Apple's words), so the stop check on Apple's words never waits; each sentence after a pause is typed, with no review box, into the operation tab (`target`: the tab on screen or a chosen one, no fallback; an AI tab only); how to work (one live session the person approves, mac_watch, `sfctl voice off`) goes once each time it turns on, as a message of its own (`voice_mode.intro`), never again after a stop. A sentence of fillers only (「嗯」) is not sent, and whisper's made-up words on silence (「(字幕製作:…)」, a bracketed note: `stt_server.made_up`) give way to Apple's. 「停」 (on its own, or at the end after a pause: sf-speech reports each line's last burst of speech) or Esc in the window drops the sentence being spoken and any still with whisper, ends every session through the helper's `voice` tool (which can only end, read counts and the last end's reason, and put the red banner's fixed "the AI has stopped and is waiting for you · N min left" phrase up or down: `waiting`, with N from the helper's own session expiry; the banner is `LiveBanner` in `Live.swift`; `switched` notes that the person moved ShellBot to another of its tabs by voice, which only changes the words of the helper's refusal on ShellBot's own app, never whether it is refused) and presses `voice_mode.halt_keys` in the tab: for Claude Code ↑, Esc and the input box emptied (it puts a message stopped right after sending back in its input box, and sends what was queued as soon as it stops), one Esc for any other program. 「關閉聲控」 and the like (`voice_mode.is_off`, on Apple's or whisper's words) and `sfctl voice off` (an RPC that can only turn it off; `sfctl voice status` reads it) turn the microphone off, as do the stop key, the red bar's Stop (`banner_stop`), a lock, a session that ran out, sf-speech ending, 15 idle minutes, the switch or quitting turn the microphone off. While it is on, once a second it reads the target tab's state from the status snapshot: after 2 s of the AI not working (done, or a question of its own) it asks the helper's voice tool for `waiting` on, once (the red banner's fixed phrase with the helper's own minutes), repeats the helper's phrase on the bar's second row with the minutes counted down, and asks for it off when the AI works again (the helper also clears it at the next step or the session's end). Turning it off (except when the helper itself ended, or on quitting) also ends every computer session through the helper's `voice` tool, whoever started it, and the notice says so. 「切到研究分頁」 (a switching verb and a tab's name, compared by sound: `voice_tab_switch`) is ShellBot's, never the AI's: it brings its window to the front and selects that tab through the page's own `switchTab`, types nothing, keeps the voice target, says on the bar what is on screen and where speech still goes, and tells the helper's `voice` tool (`switched`: its audit line with the sid and score, and the reason a step aimed at ShellBot is refused with until the person speaks to the AI again); unsure, it asks once on the bar and reads the next sentence as the answer (「不是」 hands the first to the AI); an app's name, a position (「第二個分頁」) or nothing like a tab stays the AI's. `voice_mode` is the pure part (settings, target, stop and off words, fillers, the keys a stop presses, the text sent), `voice_tab_switch` that of the tab switch | `tests_voice_mode.py`, `tests_voice_mode_ui.py`, `tests_voice_tab_switch.py` |
| `api_stt_models.py` | Settings for the microphone's speech models: which pinned models are installed, a download that runs in a background thread (one at a time, only when the person presses Download), and saving the live model, the optional second-pass model and the language (`bridge.stt_live_model`, `stt_final_model`, `stt_language`) through `update_config`, then `_stt_configure` when the Api has it | js_api `stt_models`, `stt_model_download`, `stt_model_progress`, `stt_models_save`; `tests_stt_models.py` |
| `stt_server.py` | The resident local speech engine for the microphone: a whisper-server kept running while the person records, so the model is not reloaded on every call. Listens on 127.0.0.1 only, on a random port, every route under a random request path; stops after 30 minutes idle, when ShellBot quits, or (a small shell watchdog) within 5 s of ShellBot dying; a leftover one is ended only when its command line holds whisper-server and the pidfile's token. Pins each model's size and sha256 (`MODELS`); `download()` keeps nothing that does not match and never runs on its own. The live model is the first installed of `LIVE_CHOICES` (medium-q5_0, small-q5_1, base); a model marked `short_ctx` (medium) is sent whisper.cpp's `audio_ctx` for a short recording (`audio_ctx()`: at least twice the audio plus 2 s, one of 512/768/1024; longer audio gets the full 30 s), which measured about 3x faster with the same words. Returns None when it cannot run, and the caller uses whisper-cli. `text_within` (audio from a file or in memory as .wav bytes) gives the text that is sent when Apple showed the live words: whisper's within `TEXT_BUDGET_S` (2 s), else None and the caller sends Apple's words; `stt_live_model` '' (the default) means Apple's live words and whisper's text, 'apple' all Apple. `language_for` also puts a short list of app names into whisper's prompt (`app_hint`), so "Chrome" inside a Chinese sentence is written as the name, and while voice mode is on the open tabs' names before them (`set_tabs`, at most 6); with the model's path it drops app names, then tab names, from the end until whisper.cpp makes at most `PROMPT_TOKENS` (200) tokens of the prompt (`whisper_tokens`), since past 224 it drops the prompt's beginning. whisper's text gives way to Apple's when it is made up (`made_up`: subtitle credits, video lines and sign-offs such as 「請在下方留言中按個讚」, a bracketed note, one clause three times or more) or its prompt written back (`echoes_prompt`) | `engine`, `resident`, `text_within`, `model_path`, `download`; `tests_stt_server.py` |
| `whisper_tokens.py` | How many tokens whisper.cpp makes of a text, with the vocabulary inside the ggml model file (read once per model, about 0.5 MB at the file's start) and whisper.cpp's own split and longest-match rule. Counting only, standard library, a leaf: `stt_server.language_for` uses it to keep the prompt under the limit | `count`, `vocabulary`, `prompt_limit`; `tests_whisper_tokens.py` |
| `apple_speech.py` | Live words from Apple's on-device speech recognition (macOS 26+) through `sf-speech` (`macos/speech/sf-speech.swift`, built by `scripts/build_speech_helper.sh` into `~/.local/share/shellframe/speech/` under a name that carries the source's hash; built in the background when missing and only with the developer tools there, signed ad-hoc: it needs no permission). sf-speech reads the recorder's PCM as it is written (or stdin, with `--gap` cutting sentences at pauses) and prints JSON lines; `Stream` keeps them. Never downloads a language model or asks for a permission: when it cannot run the microphone uses whisper (`stt_server.py`) as before. When the recording stops Apple's whole text is kept: it is the text with "all Apple", otherwise whisper rewrites it within 2 s from the same audio and Apple's words go only when whisper fails or is late; the second whisper pass or another speech backend, when chosen, go their own way. `context_args()` gives `--context-file <names>` (the app names from `app_names`, in a 0600 file) for the microphone's stream: sf-speech hands them to the analyzer as `AnalysisContext` contextual strings (accepted by macOS 26's SpeechTranscriber, but measured 12/17 to change nothing for zh-TW: kept as a hint for when it starts to count) | `Stream`, `binary`, `build_in_background`, `context_args`; `tests_apple_speech.py` |
| `app_names.py` | The names of the apps on this Mac (`.app` bundles in /Applications, /System/Applications and its Utilities, ~/Applications, one subfolder level deep) after a fixed list of words people say when they operate it (Chrome, Safari, Finder, Notes, Downloads, …), kept for the process. Names only, standard library only, no network: it feeds speech recognition's "words to expect" (`apple_speech.context_args`, and the short `常用 App：…` list that `stt_server.language_for` adds to whisper's prompt, at most 24 names and 150 characters). A leaf | `names`, `forget`; `tests_app_names.py` |
| `api_push.py` | Push to the paired phones: the `/link/push/*` routes and the cues (red question, dialog, finished turn, a2a result, `sfctl notify`) the status monitor turns into pushes | `tests_push.py`, `tests_push_app.py` |
| `api_tmux.py` | Tab and tmux bookkeeping around restore: sid resolution, background reattach, `sfctl orphans`, repaint after display wake | `tests_reboot_resume.py`, `tests_tab_id_reuse.py` |
| `api_chat.py`, `chat_images.py` | The desktop's chat view (`settings.ui_style`): a tab's turns and question as the phone gets them, messages and answers the phone's way; another computer's tab through `link_chat`. `chat_images` is a leaf: the pictures a user turn carries (`images`/`ref`) and `chat_image`'s lookup in the transcript | [`chat-shell.md`](chat-shell.md); `tests_chat_*.py`, `tests_link_chat.py` |
| `api_tab_model.py`, `tab_model.py`, `web/tabmodel.js` | The model chip on a running AI tab. `tab_model` is pure (what each CLI's switch menu looks like, `drive()` the keys to press, the answer read back from the screen); `api_tab_model` runs a switch as a job through `tab_delivery` with the tab held | [`tab-model.md`](tab-model.md); `tests_tab_model*.py` |
| `api_guide.py`, `guide.py`, `guide.json`, `web/guide.js` | The guide: one entry per user-visible feature (where it is on screen by `data-guide`, the switch it needs, {en, zh} words, `since`), who gets the first-run tour, what is new since a version | [`guide.md`](guide.md); `tests_guide.py` binds it to the page and to `DEFAULT_CONFIG` |
| `api_mentions.py`, `mention_names.py` | The `#name` hint for agents: the roster, tab labels and paired machines' bots written atomically to `mention_names.json` every 5 s from the status monitor; `sf_agent_hook.py --mention-context` reads it | `tests_mention_context.py` |

### 2.2 Bots, tasks, board and deliverables

| Module | Owns | Entry points / tests |
|---|---|---|
| `bots.py`, `api_bots.py` | Bots (`experimental_bots`): identity, per-bot memory folder, persona put in the CLI's system prompt at launch (`with_persona`), wake-up brief, close-time summary, the phone's bot view (`/link/bots`) | [`bots.md`](bots.md); `tests_bots*.py`, `tests_bot_persona.py` |
| `api_bots_external.py` | The bots that live outside ShellBot, split out of `api_bots.py`: `bots_external_info` / `_chat` / `_send` for the panel, and `_bots_external_target` / `_label` / `_deliver` (the webhook POST, or the local Dot mailbox) that A2A calls | [`bots.md`](bots.md); `tests_bots.py`, `tests_ext_turns.py`, `tests_ext_chat_ui.py`, `tests_grok_link.py`, `tests_dot_local.py` |
| `api_bot_memory.py`, `bot_memory.py` | A bot's persona on every start; its own skills; the thread that asks an open bot to save memory after real work and a quiet spell (sent through `tab_delivery.deliver(queue=False)`) | `tests_bot_memory.py`, `tests_bot_skills.py` |
| `bot_skills.py`, `bot_names.py` | A bot's own skills folder (create, copy, delete; paths kept inside it); the one way to find a bot or tab by name, alias or unique prefix | `tests_bot_skills.py`, `tests_bot_names.py` |
| `bots_primary.py`, `api_bots_primary.py` | Which bots are primary (up to two, first and second): pure place/remove/swap rules, plus the mixin that exposes them | `tests_two_primary*.py`, `tests_plan_a_*.py` |
| `bot_clones.py`, `api_bot_clones.py`, `caller_tab.py`, `web/bot_clones.js` | Clones of a bot (`experimental_bot_clones`): the copy of the memory folder, the comparison, what is held back, the merge's file, the backup and undo (pure); who may make one, how many, the order of steps (mixin); which tab a waiting `sfctl` runs in, read from the processes (`caller_tab`); the two windows and the marks in the sidebar (page) | [`bots.md`](bots.md); `tests_bot_clones.py`, `tests_bot_clones_ui.py` |
| `api_tasks.py`, `state_store.py` | Tasks: `sfctl task`, hand-offs tied to a task, a waking bot's open tasks, `tasks_overview` / `task_detail`, the board's table calls, the budget watcher. `state_store` is the one SQLite file (`state.db`, WAL) for tasks, dependencies and an append-only event log; schema in `user_version`, older file backed up before migration, a newer or unreadable one makes it `Unavailable` and nothing else breaks. Nothing else opens the file | `tests_api_tasks.py`, `tests_state_store.py`, `tests_tasks_a2a.py` |
| `board_table.py`, `board_card.py` | The words and shapes of the board's table view and of the cards the person opens (`parse_form` checks the form server-side), no I/O | `tests_board_table.py`, `tests_board_card.py` |
| `deliverables.py`, `deliv_judge.py`, `office_deliverables.py`, `api_deliverables.py` | What a bot or tab hands the person (a file or a link), kept as references only in `state.db`. `deliverables` is the store and the security rules for auto-pickup (`secret_reason`, masking); `deliv_judge` the 「一鍵判讀」 rules; `office_deliverables` the third built-in office object; `api_deliverables` the `sfctl deliver` verbs, the list's buttons and auto-pickup at the end of a turn. Nothing is sent to a paired computer | `tests_deliverables*.py`, `tests_office_deliverables.py` |
| `agent_group.py`, `agent_link.py`, `agent_model.py`, `pi_sync.py`, `agent_prompts.py`, `sf_lang.py` | Role groups; agent-to-agent message rules (and how a message reads as one line, `agent_link.preview_of`, the same rule as `web/chat.js` `preview`); model pins (pi's are `(provider, id)` pairs, kept in step with pi's own settings by `pi_sync`; the pin a tab started again takes, `agent_model.roster_pin`, and a model saved as its display name read back as its id, `model_for_name`); the delegation and idle-summary prompts; the language every agent-facing text uses | `tests_agent_*.py`, `tests_prompt_lang.py` |

### 2.3 Chat bridges, delivery and phone

| Module | Owns | Entry points / tests |
|---|---|---|
| `bridge_telegram.py` | The Telegram bridge: polling, routing by tab, injection into the tab after the readiness gate, reply-marker extraction, turn state (`_begin_turn`, `turn_epoch`), commands and menus. Hot-reloaded by `sfctl reload`. Oversized: may only shrink (§9) | `tests_tg_*.py`, `tests_bridge_*.py` |
| `bridge_base.py`, `bridge_line.py` | Shared bridge config/helpers; the LINE bridge (`get_line_prompt`) | `tests_bridge_*.py` |
| `bridge_home.py` | The primary bot on Telegram: default target, `/home`, a bot's `[[SF:RED]]` pushed as buttons, `sfctl tg-send`, quiet hours, pairing a phone with a one-time code, the line under each tab on `/list` | `tests_bridge_home.py`, `tests_tg_home_ui.py` |
| `bridge_queue.py`, `bridge_menu.py`, `bridge_delivery.py` | A message for a busy tab waits up to 30 min with a cut-in button; Telegram's command menu is rebuilt off the thread that changed the tabs; pure helpers that decide whether an injection reached the agent (`residue_in_composer`) and whether text after a reply is a new reply | `tests_bridge_queue.py`, `tests_bridge_menu.py`, `tests_bridge_delivery.py` |
| `tg_origins.py`, `tg_push.py`, `tg_reply_route.py` | Who a Telegram message came from (`tg_origins.json`, 14 days / 5,000 entries); `sfctl tg-push` (through the app, else a direct Bot API send; the token is never printed or stored); a reply to a push goes to whoever made it. `tg_origins` and `tg_push` are leaves (stdlib and `sf_config`), so sfctl can import them; `tg_reply_route` reaches into `bridge_home` and `bridge_telegram` inside functions (V2) | `tests_tg_origins.py`, `tests_tg_push.py`, `tests_tg_reply_route.py` |
| `term_text.py` | Text typed into a tab as words, never keys: `paste_safe` (no ESC, C1 or other control; a CR inside becomes a newline) at the one exit `Api._send_text_to_session` and the Telegram bridge's own paste; `strip_controls`, stricter, for an outside bot's words (via `agent_link.defang`; it also drops the Unicode tag block and the bidi controls, `_HIDDEN`); `strip_hidden`, only `_HIDDEN`, for an outside bot's words shown on a page. Leaf, stdlib only. |
| `tab_delivery.py` | Hands text to a tab without cutting into a turn, a decision menu or the user's draft: a per-tab queue (30 min, `--now` skips it) kept on disk; what is on screen now (`visible_text`); how a numbered question is answered (`answer_choice`); `HOLD` for a tab whose menu `tab_model` drives | `tests_tab_delivery.py`, `tests_delivery_restart.py` |
| `relaunch_guard.py` | What a Claude Code tab still runs in the background (shells and monitors from its footer, subagents through `office_helpers.scan`), for `sfctl relaunch --if-idle`: a tab that still runs them is not free; `--force` skips this check only | `tests_relaunch_if_idle.py` |
| `launch_cmd.py`, `win_shell.py` | What a tab's launch command runs (prefix kept verbatim, `--resume` rewrite for a relaunch, `launches_claude`); which program a first word starts on Windows (Git Bash, not the WSL launcher) | `tests_relaunch_*.py`, `tests_launch_cwd.py` |
| `frame_link.py`, `link_records.py`, `link_relay.py`, `relay_server.py`, `host_lookup.py` | Cross-machine pairing, signed peer requests, what a link keeps (inbox, outbox, request log), NAT relay, this machine's LAN addresses without waiting on a hanging resolver. `frame_link` only lists paths; routes live in the `link_*` modules | [`frame-link.md`](frame-link.md); `tests_frame_link.py`, `tests_relay.py` |
| `link_bots.py`, `link_ops.py`, `link_usage.py`, `link_presets.py`, `link_office.py` | What a paired computer may read or open here, each a `serve` plus an ask-the-peer half: other machines' bots and tasks (`PeerBots`, `PeerTasks`); the ops board; what a phone's usage page shows; the new-session presets; the office for the phone app (three signed routes, `METHODS` a fixed table, `ASSETS` the files served to the phone's WKWebView: a new file split out of `office.html` must be added there) | `tests_link_*.py`, `tests_office_phone_ui.py` |
| `sf_push.py` | Push through APNs (leaf: stdlib plus the system's `openssl` and `curl`): registrations, payloads, ES256 token, HTTP/2 send, throttling | [`mobile-link.md`](mobile-link.md); `tests_push.py` |
| `dot_local.py` | The opt-in local mailbox for an external role at `shellbot://dot-local`: a private inbox file and a private command folder, `sfctl dot-inbox` / `dot-reply`, replies back through A2A as an outside bot's words | [`dot-local-mailbox.md`](dot-local-mailbox.md); `tests_dot_local.py` |
| `ext_turns.py` | The panel's conversation with an external bot: one private file per role (`ext-chat/`), the owner's messages and the bot's replies to them, waiting / answered / failed / expired, a sha1 rev. Written by `bots_external_send` and by `agent_link._inject_result` (origin `ui`); never holds a tab's A2A traffic. Stdlib and `sf_config` only | [`bots.md`](bots.md); `tests_ext_turns.py`, `tests_bots.py` |
| `a2a_host.py`, `a2a_reply.py`, `a2a_ssh.py`, `agent_route.py` | sfctl A2A verbs over Frame Link; the narrow reply endpoint for external bots (`POST /v1/a2a/reply` and `GET /v1/health` only, off until the owner's switch, hashed tokens); an SSH executor for a headless cursor-agent; a quota hint for delegate/handoff that suggests but does not retarget | [`bots.md`](bots.md); `tests_a2a_*.py` |
| `tab_login.py`, `connect_tabs.py` | Signing a tab in again step by step (read from the screen); a temporary AI tab for a connector's connection test | `tests_tab_login.py` |

### 2.4 Agents and status

| Module | Owns | Entry points / tests |
|---|---|---|
| `agent_status.py` | Screen-based agent state detection per tab; hook events override it | [`auto-agent-status-detection.md`](auto-agent-status-detection.md); `tests_agent_status.py` |
| `agent_detail.py` | What a card says of a tab's conversation (`detail`) and when the agent last spoke (`spoke_at`). Made in the status monitor; readers only read it. Leaf: `agent_link` only | `tests_msg_preview*.py`, `tests_spoke_at.py` |
| `agent_grok.py`, `agent_cursor.py`, `agent_pi.py` | One CLI's session files each: which session a tab owns, turn status, transcript, model, usage (pi also `keep_model`) | [`adding-a-provider.md`](adding-a-provider.md); `tests_grok_*.py`, `tests_cursor_provider.py`, `tests_pi_*.py` |
| `pi_tabs.py` | Which pi session file belongs to which tab: the `--session-id` a tab is pinned to, the `<ISO>_<id>.jsonl` it names, and the live-tab registry that keeps two pi tabs in one cwd from reading each other's conversation | `tests_pi_tabs.py` |
| `usage_probe.py`, `usage_labels.py`, `account_manager.py` | Per-tab usage and quota probes and the provider registry (`PROVIDER_SPECS`); plan names and the one-line account label; profile directories and credential seeding | `tests_usage_*.py`, `tests_accounts.py` |
| `cli_install.py` | The install command for an AI CLI on this platform (on Windows the CLI's own PowerShell installer, not a `curl | bash`) | `tests_cli_install.py` |
| `sf_agent_hook.py` | Claude Code hook entry: status events, the `--mention-context` hook, the stop check | `tests_status_hooks_profiles.py` |

### 2.5 Office, ops and glasses (experimental, each behind a switch)

| Module | Owns | Entry points / tests |
|---|---|---|
| `api_office.py`, `office_helpers.py`, `office_sky.py`, `office_places.py` | The office (`experimental_office`): saved prefs in `office.json` (seats, zoning, view mode: pywebview's private mode clears localStorage on every start), the open Claude Code tabs' running subagents, the sky (this computer's place and MET Norway weather; never blocks the caller; `office_places` is generated by `scripts/gen_office_places.py`, do not edit) | `tests_office_helpers.py`, `tests_office_sky.py`, `tests_office_prefs.py` |
| `office_objects.py`, `office_bookshelf.py`, `office_personnel.py`, `api_office_objects.py` | The office object extension point and its built-ins: declaration, the four hooks, `Registry` (built-ins plus enabled plugins), the one place a hook is called (3 s limit, masked, capped); bookshelf and personnel files. How to write one: §7 | `tests_office_objects.py`, `tests_office_shelf.py`, `tests_office_objects_ui.py` |
| `api_ops.py`, `office_ops.py`, `ops_sampler.py`, `ops_rules.py`, `desktop_notify.py` | The ops TV (`experimental_ops`): this computer's readings (pure leaf, every subprocess with a timeout), the rules state machine, the collector thread, the system notification | `tests_ops_*.py`, `tests_office_ops_ui.py` |
| `even_agent.py`, `even_live.py`, `even_store.py`, `even_supervisor.py`, `even_cli.py`, `even_panel.py`, `api_even.py` | The Even Realities glasses endpoint, a process of its own that never runs inside the app and reaches it only through sfctl's command-file RPC. Plus the settings panel (`even_panel`, `api_even`: app window only, not in any dispatcher or phone list) | [`even-agent.md`](even-agent.md); `tests_even_*.py` |
| `api_grok.py`, `grok_link.py`, `link_secrets.py` | The Grok Bot card in Settings → Connect: save the webhook as an external bot, the one switch, connection test; secrets in the system key store | `tests_grok_link*.py` |
| `sched_view.py` | What a LaunchAgent looks like on the Loops panel: pure functions over a plist and a clock | `tests_sched_*.py` |

### 2.6 Connectors and MCP

| Module | Owns | Entry points / tests |
|---|---|---|
| `connectors/` | The connector core: a service is a JSON description plus one small adapter, and the core knows no service by name. `registry`, `engine` (steps, state in `connectors.json`, resumable), `health`, `clis` (MCP add/remove/check, only `shellbot-*` entries), `cli_files` (OpenCode and Pi config files), `remote_mcp` (a remote MCP address added to each AI program; never replaces a person's own entry), `secrets` (system key store and the one `mask()` door), `adapter`, `problems`, `detect` | [`connectors.md`](connectors.md); `tests_connectors_*.py` |
| `connectors/services/` | One `<id>.json` per service (plus `<id>.py` when it needs code). Shared bases start with an underscore (`_claude_connector`, `_apple_events`, `_local_mcp`, `_tab_test`) | `tests_connector_*.py`, `tests_connectors_hygiene.py` |
| `api_connect.py` | js_api `connect_*`, `sfctl connect`, the phone's `connections`, a bot's `[[SF:RED:connect:<service>]]`, the hourly health check, `team_skills_updates` (the team skill library's update check, on its own one-shot thread), `team_skills_usage` (the usage report's buttons; its pass follows the update check; a tab's hook event notes which bot a conversation is while it is on; `main.Api.save_settings` turns it off at once when the library is switched off) | `tests_connect_*.py` |
| `shellbot_mcp.py` | ShellBot's MCP gateway: one stdio MCP server every AI program starts by absolute path; a Streamable-HTTP client of GitHub's remote MCP server with a token read from the key store; read-only by default. `RemoteUpstream` is the part any remote service shares | `tests_shellbot_mcp*.py` |
| `teamskills_upstream.py` | A team's own skill library behind the gateway (`settings.experimental_team_skills`, off by default). `TeamSkillsUpstream`: three reading tools, by an allowlist of names (`AI_TOOLS`) and in ShellBot's own words (`ai_tools`), asked again at every call, the key store every 30 seconds; `Library`: ShellBot's own door, never an AI's (the connection test, the update check). The address is in the key store beside the key: an AI can edit config.json, and a changed address would send the key elsewhere | `tests_teamskills.py`, `tests_connect_teamskills_ui.py` |
| `team_skills.py` | Which installed skills came from the team skill library and whether it has something newer (read only): the `.skillhub.json` files read as untrusted, `check` through `Library.check_updates` (id, hash, version only; 200 at a time), `judge` (what is offered, what is an older version kept on purpose), the state file, `due` (6 hours; 10 minutes with the Connect page open). Leaf; `api_connect` runs it on a one-shot thread | `tests_team_skills_updates.py`, `tests_connect_teamskills_ui.py` |
| `team_skills_usage.py` | The team skill library's usage report, off by default: on is an entry in the key store (never config.json), a random code; counts from what is new in Claude Code's records (the AI's Skill tool and `SKILL.md` reads, never the person's lines; skills from the library only; once a conversation a day whatever the model; the bot as noted from its tab while on); a line it cannot take is passed over; `payload` is everything sent; off, switched off, disconnected or another library removes it all. Leaf; `api_connect` runs it after the update check | `tests_team_skills_usage.py`, `tests_connect_teamskills_ui.py` |
| `plaud_upstream.py` | `sfctl call plaud <tool>`: Plaud's recordings for a scheduled script outside the tabs (refused where `SF_SID` is set; the server gets only the environment names in `KEEP`). Only `shellbot_mcp.script_gateway` adds it, never the tabs' gateway (a tab has the official server itself). Follows the connection's state; five reading tools and their arguments by an allowlist (`TOOLS`); starts the pinned official server for one tool and takes it down (`_local_mcp.call_tool`); never opens the login file; takes links that open a recording out (`LINKS`); a failure is a code of its own (`FAILURES`); one call at a time over all processes (`one_at_a_time`) | `tests_plaud_call.py` |

### 2.7 Ingress, platform and shared leaves

| Module | Owns | Entry points / tests |
|---|---|---|
| `sfctl.py`, `api_server.py`, `sf_agent_hook.py` | The CLI (command files), the local HTTP API and its event bus (stdlib only, imports nothing from main), the Claude Code hook | [`local-http-api.md`](local-http-api.md); `tests_sfctl_version_flags.py` |
| `plugin_sdk.py`, `ai_skill.py` | The plugin base class and manifest; the skill ShellBot writes into the AI programs | [`ai-skill.md`](ai-skill.md) |
| `delay_queue.py`, `cmd_poll.py`, `sfctl_repeat.py` | The delayed prompts (`/delay`, `delays.json`): one lock around every read-modify-write, 0600 temp file and `os.replace`, a prompt leaves the list only after its send; when the sfctl command-file watcher lists its folder (one stat per tick, a listing only when it changed or every 2 s); the watcher stops running a command that changes something once the same tab (a call carrying its `from_sid`) has had it fail 3 times in a row with the same arguments, for 10 minutes after the last failure that ran (refused calls do not extend it), says when it will run again, and tells the person once | `tests_delay_queue.py`, `tests_cmd_poll.py`, `tests_pi_sync.py`, `tests_a2a_loop_guard.py` |
| `output_pump.py`, `js_guard.py` | A tab's output to the page, the bridges and Frame Link in three loops that cannot stop one another, plus a watchdog; `evaluate_js` from a background thread with a time limit | `tests_output_pump.py`, `tests_js_guard.py` |
| `sf_log.py`, `sf_trail.py`, `sf_config.py`, `sf_notify.py` | `_dlog` / `_swallow` (one rotating 0600 debug log, 1 MB); the trail for when the app goes (start line, faulthandler, js_api in/out); the one config.json lock and `config_dir()`; the optional outbound webhook ([`notify-webhook.md`](notify-webhook.md)) | `tests_config_*.py`, `tests_sf_trail.py` |
| `desk_turns.py`, `desktop_notify.py` | The desktop notice for a turn the person started from this keyboard (done, or waiting for them): which turns, once per Enter, not for the tab they are looking at, one per turn with the Telegram bridge's banner; the system banner and the Dock bounce | `tests_desk_turns.py`, `tests_ops_object.py` |
| `tmux_sessions.py`, `wake_watch.py`, `mac_keyboard.py`, `tcc_check.py` | sf_* tmux sessions as data; display sleep/wake callbacks; who holds the window's keyboard on macOS; whether tab programs can read the Documents/Desktop/Downloads folders and why not | `tests_tmux_*.py`, `tests_mac_keyboard.py`, `tests_tcc_check.py` |
| `tmux_watch.py` | Tabs that lost their tmux session while the app runs: one `list-sessions` per check (no server / names / unknown), two or more sessions going at once is an incident (one CLI exiting alone is not), two missed checks mark a tab disconnected, one notice each time tabs are marked; a tab that ends within `FRESH_SEEN_S` (33 s) of being opened is never taken for a normal end: it stays as a disconnected row and is reported once (a CLI that failed to start, a `--resume` that found nothing); called from the status monitor (`api_status._tmux_watch_tick`); a disconnected tab stays in the manifest until the person closes it | `tests_tmux_disconnected.py`, `tests_tmux_disconnected_ui.py` |
| `tmux_guard.py` | Tests never reach the tmux server holding the tabs (leaf, stdlib only; loaded by `sf_config`, `sf_log`, `sfctl` and the other modules that run tmux): in test mode it drops `TMUX`/`TMUX_PANE`, gives the process a private `TMUX_TMPDIR`, and refuses a server-changing tmux command aimed at a server the test did not start; a no-op for the app | `tests_tmux_guard.py`; `tests_tmux_safety.py` scans for tmux without `-L`/`-S` |
| `update_guard.py` | The in-app update never silently replaces a development build: commits here that main lacks stop it before anything changes; only the app window confirms | `tests_update_dev_guard.py` |
| `app_bundle.py`, `restart_wait.py`, `win_instance.py` | The macOS bundle name (`ShellBot.app`, template `ShellFrame.app` untouched) and the Dock pin; a restart that cannot leave zero instances; one instance per Windows session | `tests_app_bundle.py`, `tests_restart_wait.py`, `tests_win_restart*.py` |
| `scripts/`, `install.sh`, `install.ps1`, `run_tests.sh`, `bin/sf-codex` | Version bump, release, the CJK scan, user-file guard; one-line installers; the test runner; the Codex launcher (runs the newest Codex install it finds) | `tests_install_scripts.py`, `tests_runner_self.py`, `tests_sf_codex_launcher.py` |
| `macos/computer_helper/`, `scripts/build_computer_helper.sh`, `scripts/sign_computer_helper.sh`, `scripts/make_local_signing_identity.sh` | The native Swift helper "ShellBot Computer" (built with `swiftc`, hardened runtime; signed with the local self-signed identity "ShellBot Local Signing" when the account has one, so macOS keeps its permissions across rebuilds, ad-hoc otherwise and for test builds; never an Apple developer identity): identifies the caller itself, owns the tiers, rate limits, sessions, approval panel and the hash-chained audit log; stage 1 serves `status`, `session_request`, `wait`, `apps`, `stop` and `ask_human` (L0, "please take over": the same panel with one hand-back button, gated like Allow; while it is open every action of that session is frozen) on a 0600 socket. The helper ends with ShellBot (`Lifetime.swift`): at start-up it finds the trusted launchers by the tab check's own rule (`TrustedClients.isLauncher`), watches each with a kqueue exit source, and when the last one exits ends every session, approval and hand-over as cancelled (no cooldown), logs `helper_exit:shellbot_gone` and exits; with none at start-up it exits at once (`helper_exit:no_shellbot`).  It never starts a program found through the caller's process tree: the tab check reads the tmux image from the running ShellBot tab clients (`Tab.swift`, spawned suspended and disclaimed, checked, then resumed). This raises the cost of impersonating a ShellBot tab; it does not make it impossible. The tmux the person last approved is kept in `tmux-trust` (same account can write it: a visible prompt and an audit trail, not a boundary). The approval panel is watched as a whole at 25 Hz and refuses a press unless it was uncovered for a second before the press, during it and at its end. Two gaps stay until the app is signed with a Team ID: an ad-hoc app with the same identifier, and an edited install `main.py` (the launcher rule that ends the helper has the same gap). The local identity adds one more: a program running as the same account can have `codesign` sign an edited helper with it and keep the permissions. Every live action's reply carries the screen after it (`BrokerLive.attachScreenAfter`: the same picture and `seq` a look gives, registered as the pane's look; it waits until the screen has settled, `Settle` in `LiveAfter.swift`: the first new frame, then 0.25 s without change, at most 1.0 s), `watch` compares against the frame at the end of the pane's last action when that is newer than its last look, and the voice-mode listening bar (the separate sf-speech program, found by its executable path with `proc_pidpath`, never by a name) is left out of the capture like the helper's own windows. A live session can also be "don't ask each step" (experimental; `Session.freeRun`): only with the live box, a verified AI and a length the person picks in the same panel (15/30/60/120 minutes, each a gated control); then a step that asked only because of the app's kind runs (`auto:` in the audit log), the irreversible ones still ask (`LiveRules.stillAsksWhenFree`: send/delete/pay/close titles, committing keys, cmd+w, Enter in a chat, Enter or Space on a focused button with such a title, every step in terminals, script tools and AI apps, a window's close button (AX subrole `AXCloseButton`), a drop on the Trash) and finance apps are refused; names in a web page decide only in the browser read on a real Mac (`LiveRules.measuredBrowsers`, Chrome), so in any other browser every step asks; the stop key, a screen lock and the chosen time end it. `Fx.swift` draws purely visual effects so the person can tell whose pointer it is: the AI's cursor (before a click, drag, scroll, press or set_text `RealLiveBackend.approach` in `Live.swift` glides the real pointer to the target with `CGWarpMouseCursorPosition` in 60 Hz steps over 0.2 to 0.35 s, ease-out, handing the mouse back after every warp and posting no mouse event along the path; it stops with `person_active` if the person's own input is newer than the glide's start, and after arriving hit-tests the target again and returns `screen_changed` unless role, title and app are what the request side checked, a `StepContext` that both `BrokerLive` call sites pass; the overlay is a soft blue silhouette of `NSCursor.arrow` about 1.4x behind the real arrow plus a small "AI" tag, with a press and a ripple per click, fading about 1.5 s after the last action; its window starts 2 pt down-right of the arrow's tip so it never covers the tip, one pending fade, no repeating timer), a rounded outline of the field that typing or a key goes to (gone in 0.8 s) and, while a live session exists (the banner's lifetime), a thin translucent frame along the edges of each screen, drawn as four small band panels per screen (no helper window covers the middle of a screen). Every effect window sits one level below the approval panel's (`.floating`); the field outline is taken down before each AX hit test and the cursor overlay needs no take-down, so the helper's own window is never what a lookup finds. Borderless, non-activating, mouse-transparent, never key, all spaces; no pulse or breathing under reduce motion; the AI's screen pictures exclude them (the helper's own windows) and the cover check skips them (own pid). The rules (flags, when to show, fade, geometry) are `FxRules` and self-tested; nothing in `Fx.swift` reads a session, tier or approval. Their two switches (`settings.computer_use.fx_cursor` / `fx_screen`, on unless `false`) reach the helper as a top-level `fx` object beside `args` on every request that `computer_upstream.MacUpstream._ask` and `computer_panel.ask` send (the helper reads no config; `Broker.handle` reads `fx` in one place, no tool reads it). The script builds it, or a test variant with `--test-base` | `tests_computer_helper.py`, `tests_computer_signing.py` |
| `computer_upstream.py` | The `mac_*` tools of the MCP gateway (`MacUpstream`, one table of tools including `mac_ask_human`; macOS only, off until the person turns it on: on only while both `settings.experimental_computer_use` and `settings.computer_use.enabled` are true in config.json, so turning the experimental switch off turns it off; the switch is a convenience, not a boundary: an AI can edit config.json, every real decision is in the helper and needs the person's click): connects from the calling process to the helper's socket (the helper identifies the caller by its process ancestry, so never through the app), turns the helper's answers into one sentence for the AI plus its JSON, starts the helper once if it is installed but not running, and holds `AI_GUIDE` (and `LIVE_GUIDE`, added while the live switch is on), the text that teaches an AI to use it (`sfctl computer help`). Never forwards a `mode`. A third switch, `settings.computer_use.live` (default off), adds the live tools (`LIVE_TOOLS`: `mac_look`, `mac_watch`, `mac_click` ... see the doc); `mac_look` / `mac_watch` answer as MCP image content plus one text part, and `sfctl computer look` writes the picture through `computer_shots.py` | [`computer-use-for-ai.md`](computer-use-for-ai.md); `tests_computer_upstream.py` |
| `computer_shots.py` | The files `sfctl computer look` / `watch` write for programs that cannot take an image part (a local model in a pi tab): `<config_dir>/computer-shots/look-<seq>-<time>.jpg`, folder 0700, files 0600 created new with no link followed, pruned on every `sfctl computer` call (older than 10 minutes, more than 20, no live session, feature off). Stdlib leaf | [`computer-use-for-ai.md`](computer-use-for-ai.md); `tests_computer_live.py` |
| `computer_permissions.py` | The two buttons "Grant permissions" and "Recheck" (one click of the person's each, through `api_computer`): `tccutil reset Accessibility|ScreenCapture <helper bundle id>` (the id is always there, an id-less reset would clear every app), start the helper the usual way, ask it over the socket to show the macOS prompts (`permissions` / `request`); "Recheck" asks it to restart (`relaunch`; refused while a session is live) so macOS applies the new permission, starts it again and reads its `status`. Refuses unless both switches are on; its default runner, opener and socket refuse while tests run. Stdlib leaf | `tests_computer_permissions.py` |
| `computer_panel.py`, `api_computer.py` | The state and the two buttons of Settings → Advanced → "Operate this computer" (`settings.experimental_computer_use`, off by default). `computer_panel` is a stdlib-only leaf (apart from a lazy `computer_upstream` import for the effect switches it sends as `fx` with every request): `snapshot` asks the native helper's L0 `status` once over its socket, with a 2 s limit, on a worker thread (installed? running? Accessibility and Screen Recording as the helper itself reports them), and `open_pane` opens one of two System Settings panes by a fixed id (`accessibility`, `screen_recording`; the page never passes a URL). It never starts the helper (no opener, no `open -a`), does not connect when the app is not installed, never uses the default socket while tests run, and asks macOS for no permission. `api_computer.ComputerApiMixin` is a thin door with four js_api methods, `computer_panel_state` and `computer_panel_open` (the panel's own) and `computer_permissions_grant` and `computer_permissions_relaunch` (the two buttons, see `computer_permissions.py`); they are not in `_execute_sfctl`, the local HTTP API, Frame Link or any phone or office list. The switch (`settings.computer_use.enabled`, read by the MCP gateway) is a convenience, not a boundary: an AI in a tab can edit config.json, and every real decision is made in the helper and needs the person's click | `tests_computer_panel.py` |
| `_testsrc.py`, `_*_fake.py`, `_paste_shapes.py` | Test support only: read source across `main.py` and the mixins; fake upstreams and homes | |

### 2.8 Page (`web/`)

`index.html` loads, in order: `storage_shim.js` (a `localStorage` where private mode has none), the CDN scripts (xterm.js,
its add-ons, the QR generator), then the modules below, then its own inline script. Each module is a global `SFxxx`
namespace and draws one feature; most reach the backend only through the host calls they are given (a few, such as `quiet.js` and `termkeys.js`, still
call `pywebview.api` directly).
A `<name>.css` beside a `<name>.js` is that module's style sheet and has the same owner, so the rows name only the
`.js`; `settings.css` is the one style sheet without a script.

| File | Owns | Tests |
|---|---|---|
| `index.html` | Tab bar, terminal wiring, sidebar, Settings, history overlay, IME and key handling, the polling that feeds the modules. 10,175 lines; size-budgeted in `tests_architecture.py` | `tests_*.js` extract functions from it; `tests_ime_seq.py` |
| `i18n.js`, `i18n_ja.js`, `ja_lookup.js` | The `t(en, zh)` table, the Japanese catalog and the whole-string lookup with `{}` templates | `tests_i18n*.js`, `tests_*ja_scan.py` |
| `storage_shim.js`, `termkeys.js`, `sync_gate.js`, `quiet.js`, `layout.js` | A `localStorage` stand-in; keys typed while the terminal is on screen go to it (`SFTermKeys.covered`); whole frames for synchronized output (DEC 2026) which xterm 5.5 ignores; the still page (`SFQuiet`: stops animations and thins pollers when hidden); sidebar width cap | `tests_sync_gate*`, `tests_idle_power.py`, `tests_storage_shim.js` |
| `ctxmenu.js`, `dialog.js`, `icons.js` (+ `.css`) | The pointer menu; the app's own confirm/alert (a native one shows the page's address in WebView2); the one thin-line SVG icon set | `tests_no_native_dialogs.py`, `tests_icons.py` |
| `settings.css` | Settings modal layout (`#modal-settings`) | `tests_settings_layout_ui.py` |
| `connect.js`, `guide.js`, `entry.js`, `tablogin.js`, `tabmodel.js`, `remote_presets.js` | Settings → Connect and its catalog; the guide and first-run tour; the sidebar's entry row (Bots, office, board); the sign-in card; the model chip; the new-session buttons for a paired computer | `tests_connect_*_ui.py`, `tests_guide_ui.py`, `tests_entry_row_ui.py`, `tests_tab_login_ui.py`, `tests_remote_presets.js` |
| `chat.js`, `chat_rules.js`, `chat_images.js` | The desktop chat view; its pure rules (language, tool summaries, preview, safe Markdown, shared with the phone); thumbnails and lightbox | [`chat-shell.md`](chat-shell.md); `tests_chat_*.py` |
| `chat_ext.js` | The external-bot source of the chat view: the conversation `ext:<role>` (no tab) through the same `call(sid, …)` seam a paired computer's tab uses, its turns for `buildTimeline`, and the collapsible Connection section | [`bots.md`](bots.md); `tests_ext_chat_ui.py` |
| `bots.js`, `bots_kit.js` (+ `bots.css`) | The bot faces, the bot editor and sidebar; the pure shapes and palette (`bots.py` holds the same table) | `tests_bots_ui.py` |
| `card_links.js` | "#520" in a conversation: which numbers are cards (`find`), the tip and the click that opens the card on the board, for the terminal (a link provider per local tab) and the chat view (`decorate`). A paired computer's tab gets none. A card on none of the board's lists (closed) is fetched by itself: `office.js` `board.card`, `office.html` `openFar` | `tests_card_links.js`, `tests_card_links_ui.py` |
| `schedules.js`, `board.js`, `board_table.js`, `board_new.js`, `pending.js`, `deliv_draw.js`, `deliverables.js` | The Loops panel rows; the board's button and decision count; the table view, the 開卡 form, the 待你決定 rail; the deliverables' pictures and list. `board_table`, `board_new` are loaded by `office.html`, not by the phone app | `tests_board_*`, `tests_pending_rail_ui.py`, `tests_deliverables_ui.py` |
| `even_panel.js`, `grok_link.js`, `ops_state.js` | The glasses panel and Grok card (each polls every 5 s only while visible, keeps no token); the ops level flag and the red dot | `tests_even_panel_ui.py`, `tests_grok_link_ui.py` |
| `office.js` + `office.css`, `office.html` | The office overlay (a full-window iframe of `office.html`, removed on close) and the board on its own; `office.html` is the Canvas2D floor (no network; standalone it runs a demo). Snapshot pushed every 3 s while open | `tests_office_ui.py`, `tests_office_snapshot.js` |
| `computer_use.js` + `computer_use.css` | Settings → Advanced → "Operate this computer" (macOS only): a row with `settings.experimental_computer_use` (`data-guide="computer-use"`) and, while it is on, the section `#sfcu-panel`: the `settings.computer_use.enabled` switch (saved whole through `save_settings`, other keys kept; a convenience, not a boundary), plain warnings (screen content goes to the tab's AI and its provider; important actions always ask; the per-AI limit is a hard check only for Claude Code, Codex, Grok and Antigravity; two known gaps until ShellBot is signed with a Team ID; the tab check stops mistakes and casual misuse, not a deliberate program on the same account, and an AI misled into following attack steps counts as one; the last line is the person's own click in the helper's window), two purely visual switches under the live one, `settings.computer_use.fx_cursor` (glow around the pointer) and `fx_screen` (frame around the screen), on unless saved as false, each its own `save_settings`, then one state read so a running helper learns it (the section is described by the guide entry `computer-use`), and three steps with live status lines (helper installed, with the developer build command shown as text and never run by the page; permissions for "ShellBot Computer" with two buttons that call `computer_panel_open` only; try it with `mac_status`). It asks `computer_panel_state` once per trigger (section shown, 重新檢查, window focus at most once a second): no timer, nothing while hidden, and it never starts the helper | `tests_computer_use_settings_ui.py` |
| `office_mini.js` + `office_mini.css` | The little office in the terminal's bottom-right corner (`settings.office_mini`, on by default, shown only while `experimental_office` is on; Settings → 辦公室 「終端機右下角的小辦公室」, `data-guide="office-mini"`): the active tab's bot or AI tab (the office's rule: a bot or an intern has a desk, a plain terminal and a paired computer's tab have none, so nothing shows; with the bots feature off the sidebar draws no face, so neither does the corner, although the office still seats such a tab as an intern) at a small desk, drawn in CSS with the sidebar's face (`SFBots.face`) and the office style's colours (`SFOffice.themeId`, the `sf-office-theme` event); its state from `SFOffice.tabState` of the tab's light (working, waiting on you, stuck, done, idle; idle and quiet for 10 minutes: asleep). A `<button>` in `#terminal-wrap` above the microphone button (`--omini-right` / `--omini-bottom`), absolute, so the terminal is never resized; terminal view only (hidden under `body.sf-chat-shown`). No timer and no js_api of its own: `index.html` calls `SFOfficeMini.sync()` when a tab's light changes, on a tab switch and after the sidebar is drawn; `office.js` when its switch changes. Motion is CSS only and stops when the window is hidden, under `body.sf-still` and "reduce motion". A click, Enter or Space (`termkeys.js` lets them through) calls `SFOffice.open({focus: 'b:<role>' | `tests_office_mini_ui.py` |
| `office_core.js`, `office_arrange.js`, `office_objects.js`, `office_ops.js`, `office_holidays.js`, `office_holiday_draw.js` | Pure snapshot mapping; "Arrange positions" for paired rooms; the shared popup for every office object (knows no object by name); the ops TV and detail window; festival dates and drawings | `tests_office_*`, `tests_link_office.py` |
| `office_app_host.js` | The office inside the phone app's WKWebView: builds `SFOfficeHost` from the desktop's `POST /link/office/api` answers; read-only | `tests_office_app_host.js` |

Files the phone app is served are listed in `link_office.ASSETS`; check it whenever you add a file `office.html` loads.

## 3. Data flows

- **Keystroke → PTY.** xterm `onData` → IME dedup → `pywebview.api.write_input` →
  `Api.write_input` (backend dedup) → `Session.write`.
  pywebview runs each js_api call on its own thread, so input has no ordering
  guarantee across calls.
- **PTY → UI.** Per-session reader thread fills `Session.buffer` → `output_pump.py`:
  the collect loop decodes and hands output to the bridge queue and Frame Link and keeps
  the page's share; the push loop calls `evaluate_js('_pushOutput(...)')`, throttling
  background tabs; the feed loop calls each bridge's `feed_output`. A slow page or bridge
  holds up only its own loop. A startup trust prompt is read on a thread of its own. A
  watchdog replaces a loop silent for 30 s and logs where it was stuck (debug log, and
  every thread in the fault log).
- **Forking a tab.** `pty.fork()` children call `close_inherited_fds()` before `execve`:
  macOS has no pipe2, and a `tmux attach` that inherited subprocess's exec-error pipe once
  held a `Popen` (and the whole output path) for 21 hours.
- **External injection.** sfctl and agent hooks drop command files that the watcher
  (`api_remote`) executes one at a time; the HTTP API and Frame Link call
  `_execute_sfctl` directly; the Telegram bridge types into the tab
  (Ctrl-U, bracketed paste, Enter) after the readiness gate.
- **Agent status.** Hook events (exact) override the screen-scraping monitor
  (`api_status`, every 0.6 s, idle-gated); the UI is pushed only on change plus a
  heartbeat. The same pass feeds the optional
  webhook auto-notify (`sf_notify`), which only reacts to real state transitions, and the desktop notice
  (`desk_turns`): one banner and a Dock bounce when a turn the person started from this keyboard is done or
  waits for them, unless they are looking at that tab.

## 4. Threads and shared state

Background threads: one reader per session, the output loops (collect, push, bridge feed)
and their watchdog, the status
monitor, the sfctl watcher, the delay scheduler, the idle reaper, per-tab
startup-trust watchers, and the bridges' poll/dispatch/flush threads. Rules:

- Never hold a lock across `evaluate_js`, a bridge call or a subprocess.
- Iterate a snapshot (`list(d)`) of any dict another thread mutates.
- Hand out ids under a lock (`Api._next_sid`).
- Config: every load → modify → save holds the one shared lock
  (`sf_config.CONFIG_LOCK`; `main._CONFIG_LOCK` is the same object), or goes
  through `update_config`. Writes are atomic; reads take no lock.
  `load_config` falls back to the last good copy if the file cannot be parsed.
  `tests_config_rmw.py` rejects an unlocked read-modify-write.
- Telegram turns: arm a turn only through `TelegramBridge._begin_turn` (one locked
  step, bumps `turn_epoch`); flush-loop clean-up must check the epoch it extracted
  under. Unanswered reply markers stay in `slot.reply_markers`.

## 5. Rules for changes

1. **New js_api method** → the matching `api_<domain>.py` mixin. A new domain gets a
   new mixin added to `Api`'s bases in `main.py`.
2. **Nothing imports `main`, mixins included.** main.py runs as `__main__`; importing it again
   would execute it twice (and `bridge_telegram.py` still does, see §6). Reach main.py globals through
   `from api_host import main` → `main.load_config()`. This is a transitional seam:
   prefer moving a helper into its own module and importing it directly.
   `tests_architecture.py` caps the number of `main.` references per mixin.
3. **Size budgets** (`tests_architecture.py`): `main.py`, the `Api` class and every
   module have a fixed ceiling (the numbers are in the test; it covers the root `*.py` files and `web/index.html`).
   When code moves out, lower the ceiling in the same change.
4. **Test behaviour, not text.** If a test has to look at source, use
   `_testsrc.app_source()` so it keeps working when a method moves between files.
5. **One method, one definition.** A name defined in two mixins is resolved silently
   by the MRO; the fitness test forbids it.

## 6. Known hazards (open)

First listed in the 0.38 architecture review; rechecked against v0.74.0 on 2026-12-08. Each needs its own change
and tests. (Fixed in 0.38.1: the two Telegram lost-reply races and unlocked config writes.)

- **`bridge_telegram.py` imports `main` at run time** (`_stt_providers_from_config`, `_load_presets`:
  `from main import load_config`). The app runs as `python main.py`, so the module is `__main__`; `import main` runs
  main.py a second time under another name, and its top-level `api_host.bind(globals())` points the mixins' `main.<name>`
  handle at the second copy's namespace. Not reproduced yet; the fix is cheap and needs no reproduction: give
  `load_config` a home in `sf_config` (§8.2 V1) and import it there.
- The Telegram bridge calls the host through a single command/result file pair (`_sfctl_call`: one
  `shellframe_cmd.json` and one `shellframe_result.json` in the temp folder, polled every 0.2 s); concurrent calls can
  overwrite each other.
- `_execute_sfctl_cmd` (`api_remote.py`) is a 1,165-line `if/elif` chain; a table of handlers would let sfctl help, the
  HTTP API and the allow lists come from one place.
- `web/index.html` is 10,175 lines: markup, CSS and one inline script of about 8,600 lines (from line 1551), with
  ad-hoc RPC calls and polling.
- xterm.js, its add-ons and the QR generator are loaded from a CDN (pinned versions, no integrity hash, no local
  copy), so the window cannot draw a terminal offline.
- The late-bound `main.<name>` seam (`api_host`) is still imported by 28 modules besides `main.py`, which binds it; 3 of them are not Api mixins
  (`a2a_host`, `bridge_home`, `connect_tabs`), so `tests_architecture.py`'s seam cap does not see them.

## 7. Adding an office object

An office object is a piece of furniture in the lobby that opens the shared popup (`web/office_objects.js`). Nothing in the office page changes for a new one: write the object, give it a kind of furniture (or `place: "button"`: no furniture, only the toolbar button, as the deliverables desk, whose piles the office page draws on each person's desk from `summary`'s `by_owner`).

1. **Declare it** (`DECLARATION` in a built-in module, or `office_objects` in a plugin's `manifest.json`): `id` (`[a-z0-9_-]`, 1–40), `title` and `subtitle` as `{en, zh}` (and `short`, the toolbar button's word when the title is long: 人事 for 人事檔案櫃), `furniture` (`bookshelf`, `cabinet`, `noticeboard`, `mailbox` or `generic`: an extension picks a built-in kind, it cannot draw), `place` (`lobby:wall`; `zone:<id>` stands where it does for now), `button` (a toolbar button that opens the same popup), `badge_hint`, `search_hint`, `empty`, `readonly_note`, `filters` (`{id, label, options?}`: a filter with no `options` takes the list's groups), `sorts` (`[id, label]`), `actions` (`{id, label, needs_tab?, primary?}`; `{owner}` in a label is the entry's owner; `needs_tab` disables the button while the entry's owner has no open tab).
2. **Answer the hooks** (a built-in subclasses `office_objects.OfficeObject` and gets `ctx`; a plugin's `Plugin` defines `office_summary` / `office_list` / `office_item` / `office_action`, no `ctx`):
   - `summary(obj_id)` → `{"badge": int}`: the red number (and, for an object that has one per person, `by_owner` {key: {label, count, new, types, closed}} and `by_task`). A few stats, no file contents; the page asks at most every 30 s while the office is open.
   - `list(obj_id, query, filters, sort, offset, limit)` → `{"groups": [{id, title, tag?}], "items": [{id, group, title, subtitle, type, owner, owner_key, mtime, size, limit, tone, tags: [{id, label, tone}]}], "total"}`; `size`/`limit` draw a meter. `owner_key` is the office's key for the bot to talk to (`b:<role>`).
   - `item(obj_id, item_id)` → `{"title", "subtitle", "markdown", "meta": [[label, value]], "chips": [{text, tone}], "links": [...], "actions": [declared action ids], "action_labels", "image" (a raster `data:` URL the object read for this entry; never masked, never HTML), "refresh" (opening it changed the list), "owner", "owner_key"}`. A link leads to another object (`{object, filters, query, item}`), a wall view (`{view: "board" | "cal", task?}`); a link with `section` is drawn where the markdown has a line `{{links:<section>}}` (under its own heading), the others at the end or a bot's tab (`{follow}`).
   - `action(obj_id, item_id, action_id, args)` → `{"ok", "message"?, "open"?: path, "reveal"?: path, "url"?: link, "refresh"?: true, "confirm"?: {text, label, args}, "tell"?: {"to": "b:<role>", "text": one line, "after"?: {action, args}}, "go"?: {...}}`. An action declared with `input` asks the person for one line first (`args.text`); `confirm` makes the popup ask yes/no and call the action again with `args`; `refresh` makes it read the list again; `tell.after` is called once the line went in. `open` / `reveal` (file manager) / `url` (browser) are done by the app's own openers and never reach the page; `tell` is sent by the page into that bot's tab through the chat view's send (one line, the person's unsent draft untouched); `go` is a link, or `{"settings": role}` for the bot editor.
   - A built-in object (not a plugin's) may also answer `visible()` (False while its own switch is off: it is then not in the registry at all) and `view(ctx)` → `{refresh_ms, title, banner: {level, text, since, rule}, sections: [{id, title, widgets}]}`: a detail screen the office draws from widgets, no front end of its own. The widget kinds are fixed: `gauge bars stack spark strip table stat rules` (`office_objects.WIDGET_KINDS`; the page skips an unknown one), every text and number goes through `office_objects.clean_view`. Only the ops TV has one in this version; a plugin's `office_view` and collector are not offered yet (`api_ops.py`, `office_ops.py`).
3. **Rules the host enforces, and the object keeps**: `item_id` is page input: look it up in your own listing, never join it into a path; read a file only in `item`, not in `summary`; never list files you do not mean to show (a skill's scripts); every text is masked and capped by the host, but not reading a secret is the first defence; a hook that raises or takes more than 3 s makes only its own call fail ("this object is not available right now").
4. **Register it**: a built-in goes in `api_office_objects.builtin_objects()`; a plugin only needs its manifest and an enabled `config.plugins` entry (its hooks are called only while it is enabled and the office is open). A new kind of furniture is one more entry in `KINDS` and one draw branch in `office_objects.js`. Where `lobby:wall` furniture stands is the office page's: the free stretches of back wall (`OBJ_SLOTS`), and the pieces the room already draws (`OBJ_FIXTURES`: the lobby's bookshelf is the 書櫃, so a `bookshelf` object takes it instead of standing a second one beside it). `tests_office_furniture_ui.py` checks that no two lobby pieces share floor.
5. **Test it**: unit-test the hooks with `office_objects.Ctx(lang, roster=lambda: …)` over a temp folder (`tests_office_shelf.py`), and the popup against the real backend as `tests_office_objects_ui.py` does (`expose_function` into the mixin).

## 8. Layers and imports

Computed from the AST by [`import_graph.py`](import_graph.py) (run `python3 docs/import_graph.py` from the repository
root; 153 modules at v0.74.0). Arrows point to what a layer may import. Nothing may import upward.

```
  other processes / entry points       sfctl.py  sf_agent_hook.py  even_*.py (child process)  relay_server.py
  ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  5  composition root    main.py ............ imports every mixin, the bridges, frame_link (57 direct imports)
                                │
  4  Api mixins          api_*.py ........... reach main.py only through api_host (a late-bound handle)
                                │
  3  link and bridges    frame_link  link_*  a2a_host  bridge_telegram / bridge_line / bridge_home  api_server
                                │
  2  domain              agent_*  pi_tabs  bots  state_store  board_*  deliverables  office_*  tab_delivery  connectors/  usage_probe
                                │
  1  leaves              sf_config  sf_log  sf_lang  launch_cmd  tg_origins  bridge_delivery  ops_rules
                                │
  0  platform            stdlib · pywebview · pyte · tmux · pty / winpty · the system key store
```

### 8.1 What the graph says

- **Top-level imports form a DAG: no import cycle.** The longest chain is 11 modules deep (`main` at the top;
  `api_office_objects → api_office → … → sf_config` below it).
- **No Api mixin imports `main`** (`tests_architecture.py` enforces it). Nothing else imports it either, with one exception (V1 below).
- **Cycles exist only through imports inside functions.** There are 3 groups: the agent trio, the Even trio plus `sfctl`,
  and one large group of about 30 modules that all lead through `bridge_telegram` ↔ `main`. Each is a deliberate
  "import in the function to avoid the cycle" and each hides a missing leaf module (see V2 to V4).
- **Most imported:** `sf_lang` (52 importers), `sf_config` (35), `sf_log` (32), `api_host` (28), `agent_status` (24), `agent_link` (14),
  `bots` (14), `connectors` (13), `tab_delivery` (11), `office_objects` (10), `usage_probe` (10).
- **Widest fan-out:** `main` (57), `api_remote` (19), `api_bots` (16), `api_connect` (13), `bridge_telegram` (13), `api_tasks` (12).

### 8.2 Violations and near-violations

| # | Where | What | Fix |
|---|---|---|---|
| V1 | `bridge_telegram.py` lines ~4562, ~4998 | `from main import load_config` inside two methods. Under `python main.py` this executes main.py again as `main`, and its `api_host.bind(globals())` re-points the mixins' handle at the copy. **Real bug risk**; the two calls sit behind `try/except Exception`, so a failure is also silent | Move `load_config` into `sf_config`, import it from there |
| V2 | `bridge_home`, `tg_reply_route`, `bridge_queue`, `tab_delivery`, `deliverables`, `api_bots` → `bridge_telegram` (function-level) | Lower modules reach up into the bridge for `menu_block`, `tg_api`, `_TURN_BUSY_RE`, `TelegramBridge` | Extract those into a leaf (for example `tg_wire.py` for the Bot API calls, `tg_screen.py` for the screen patterns) |
| V3 | `agent_cursor`, `agent_grok` → `agent_status` (function-level) | Provider modules need status helpers while status imports them | Extract the shared helpers into `agent_screen.py` (leaf) |
| V4 | `even_agent` ↔ `even_live`; `sfctl` → `even_cli` → `even_live` → `sfctl` | The glasses endpoint calls into the sfctl client and back | Move the shared command-file RPC client into one leaf the Even modules and `sfctl` both import |
| V5 | `state_store` → `deliverables` (function-level) | The store calls the deliverables table's pruning, and `deliverables` imports the store | `state_store.maintain()` takes the prune as a registered hook instead of importing it |
| N1 | `a2a_host`, `bridge_home`, `connect_tabs` use `from api_host import main` | The late-bound seam is used by three non-mixin modules, which `tests_architecture.py`'s `SEAM_MAX` does not see | Extend the seam count to every module, or move the few names they use out of `main.py` |
| N2 | `api_bots` → `api_bots_primary`, `api_tasks` → `api_bots`, `api_office_objects` → `api_office` | Mixins import other mixins | Acceptable for shared pure helpers; do not add more |
| N3 | `frame_link`, `bridge_telegram` → `api_server` (function-level) | The event bus lives in the HTTP server module | Move `EVENT_BUS` to its own leaf (`event_bus.py`) |
| N4 | `main.py` (57 imports), `api_remote` (19), `api_bots` (16) | The widest fan-outs are also the files that grow | Split along the seams in §9 |

Rule of thumb for a new module: if it imports `bridge_telegram`, `agent_status`, `frame_link` or any `api_*` it belongs
in layer 3 or above; a layer-1 leaf imports only the standard library, `sf_config`, `sf_log` and `sf_lang`.

## 9. Where the next splits go

`main.py`, `bridge_telegram.py`, `web/index.html` and `web/office.html` are the oversized files. The size ceilings in
`tests_architecture.py` are fixed numbers, not enforced ratchets: lower them in the same change that moves code out. The seams that are already
visible:

- `main.py`: `load_config` / `save_config` / `update_config` into `sf_config` (fixes V1); then `Session` and the
  restore path into their own modules, leaving `main.py` the composition root.
- `bridge_telegram.py`: the Bot API wire calls and the screen patterns other modules borrow (`menu_block`, `tg_api`,
  `_TURN_BUSY_RE`) into leaves (fixes V2); then marker extraction and the command handlers.
- `web/index.html`: each feature of the inline script into its own `web/<name>.js`, the way `entry.js`, `tabmodel.js`
  and `guide.js` already left; a file `office.html` loads goes into `link_office.ASSETS` too.
- `api_remote._execute_sfctl_cmd`: one handler per verb in a table (§6).

A change that touches one of these files is easier to review when it lands in the new module instead.

Other design notes in this folder: [`design-delivery-and-harness.md`](design-delivery-and-harness.md) and
[`extending-and-harness-plan.md`](extending-and-harness-plan.md) (how text reaches a tab and how the harness grows),
[`perf-baseline-2026-08-17.md`](perf-baseline-2026-08-17.md), [`perf-optimization-2026-07-05.md`](perf-optimization-2026-07-05.md) and
[`perf-results-2026-07-05.md`](perf-results-2026-07-05.md) (measured costs), [`qa-report-2026-08-17.md`](qa-report-2026-08-17.md),
[`ja-glossary.md`](ja-glossary.md) (Japanese UI terms).
