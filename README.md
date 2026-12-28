# ShellBot

[日本語](README.ja.md)

A home for your AI bots. Every CLI agent you already pay for (Claude Code, Codex, Grok Build, OpenCode, …) runs in its own tab; turn a tab into a **bot** and it gets a face, a job, its own memory that survives the tab, and colleagues it can hand work to — with a primary bot on top that takes stock and dispatches.

> ShellBot is the new name of **ShellFrame**. Only the name you see changed: the command (`sfctl`) and the config folder (`~/.config/shellframe`) keep the old name, so existing setups and paired machines keep working; the repo and the install URL are now named `shellbot`.

## Why

Terminal-based AI assistants can't receive screenshots from your clipboard. ShellBot (then ShellFrame) started as a native GUI window that intercepts `Cmd+V`, saves the image, and injects the file path — screenshot-to-AI in one paste. Over time it grew into a full multi-agent control panel, and now into a team of bots. See [docs/bots.md](docs/bots.md).

## Features

| Feature | Description |
|---|---|
| **Operate this computer: the AI sees, clicks and types (experimental)** | An AI tab can ask to operate apps on this Mac or Windows PC. Each session needs your Allow and there is a stop key. Off by default. On Windows it is new: no permissions to give, the stop key is Ctrl+Alt+Esc, and voice mode is not there yet. The work and the gatekeeping are done by a separate helper app, ShellBot Computer; the AI can only ask. For now you build the helper from source, and Settings → Advanced walks you through it and the two macOS permissions. Each permission lasts 15 minutes; Ctrl+Option+Esc, the banner’s Stop or locking the screen ends it. In browsers, mail, chat, money and file apps, terminals and AI apps every step asks you; System Settings, password apps, remote desktop, VPN, finance apps and ShellBot itself are refused. What is on the screen goes to the AI in that tab, and so to its provider. It can also work only in the background, through a named app’s own buttons and fields: no pointer, no keys, nothing brought to the front and no picture of the screen. |
| **Fewer questions: don’t ask each step, hand it all over, or hand a job over** | When you trust a job, tick “Don’t ask each step” and the AI carries on; go further with “Hand it all over to the AI” or a time-limited “Hand it over”. The window says what the limits are. “Don’t ask each step”: steps that send, delete, pay, close, publish, share, grant access, make a key or type a password still ask. Reading a page’s button names was tested on a real Mac only in Chrome; other browsers and web-based apps ask at every step. “Hand it all over to the AI” (experimental, unticked unless you tick it): deleting, closing, publishing, granting access, keys and passwords show a window and go on after 10 seconds without an answer; a step that can be seen to pay waits, and after 10 seconds it is skipped and your phone is told. The apps listed no longer limit it, terminal commands run (deletes included), sending is not asked, and a button that does not show it pays (a plain “Confirm”) may be pressed. “Hand it over”: with named apps you can pick 1, 2, 4 or 8 hours; the same tab gets those apps again without the window, and the kinds you tick (send, delete, publish; none ticked to start) run unasked, in a browser only on the listed sites. Paying, granting access, keys and passwords, terminals and AI apps are never handed over. |
| **Talk to it: voice control and voice mode (experimental)** | Press a shortcut and speak; after you confirm, the words go into the primary bot’s tab. Voice mode lets the AI operate the computer as you speak. Speech is recognised on this Mac only. Off by default, macOS only. Mixed Chinese and English has not been tried with a real voice yet. Voice control: Ctrl+Option+V starts and stops, the words appear in a box; Enter types them into the tab, Esc sends nothing. Voice mode (macOS 26 or later, with “Operate this computer” on): Ctrl+Option+M, then speak; each sentence goes straight into a tab with no confirm box, and it hears your speakers too. Say stop or press Esc to end. Neither mode can press Allow for you. While you record with the microphone the words appear as you speak, and you can edit them before sending. |
| **Team skill library (experimental)** | If your team runs its own skill library, connect it in Settings → Connect: AI tabs can look skills up, and installed ones with a newer version are listed with an Update button. Off by default. Update shows which files would change before it writes, and keeps a backup of each skill it replaces. A usage report to the library (which skills, how often, which AI program, model and bot; never the conversation) stays off until its own button is pressed. The office lobby has a skill machine. The list itself is not there yet; for now it only says whether a library is connected. |
| **Clones of a bot: one bot, more hands (experimental)** | When one bot has too much to do, clone it: the same job and a copy of its memory, in a tab of its own, at most two per bot. Off by default. A clone starts a new conversation with the same command as its original, so it is allowed no more. Merge on its row lists what it learned; the lines you tick go to the original as a separate file, never straight into its memory, and Undo puts the memory back. |
| **Board: open cards yourself, clear old questions in one go** | “＋ New card” on the board hands work to a bot directly. Old questions waiting for you can be marked Not needed in one go, and a #number in a reply shows its card when you point at it. Only “what needs doing” is required; you can also pick the bot, a due time, urgency and what counts as done. A token budget is recorded and shown; it never stops a bot. On the table’s Waiting for you sheet each question has Not needed; the bar above fills it for questions 3, 7 or 14 days old or all of them, and nothing closes until you press Send. Urgent ones are never filled. In the terminal and the chat view, clicking a #number opens that card on the whiteboard. |
| **External bots: link Grok Bot, read the whole conversation** | Link Grok Bot in Settings → Connect and its answers come back to ShellBot over Tailscale. Clicking an external bot opens the whole conversation in the chat view. The reply endpoint starts only when you turn it on, listens only on the Tailscale address and only takes replies to messages sent to that bot. What an external bot says is always marked as its words, not yours. There is also a local Dot mailbox: an assistant you run yourself picks up and answers on this Mac (macOS and Linux). |
| **Talk to your bots through Even Realities glasses** | Over Tailscale, what you say on the glasses is typed into a bot tab you allow, and the reply shows on the glasses. Off by default. Turn it on in Settings → Advanced; the panel copies the URLs, makes and removes tokens and picks which bots can be called. There is a read-only mode. It cannot be reached while the computer sleeps. A separate switch also listens on the local network; that is plain HTTP, so it asks before turning on. |
| **A notice when it is done** | When a turn you started on this Mac finishes or waits for you, a desktop notice appears and the Dock icon bounces. The notification webhook now sends only stuck, question and error events by default; Settings → General can send every update. |
| **Maybe deliverables, judged in one click** | When the candidate files pile up, one button clears duplicates and missing files, then asks the primary bot to suggest keep or ignore; nothing moves until you apply. |
| **A little office in the terminal’s corner** | With the office on, the terminal’s corner shows the current tab’s bot; click it to open the office, or drag it out of the way. |
| **Chat view** | A tab can show a conversation instead of a terminal: replies line up one by one, tool calls collapse into a single line, and what needs your decision becomes buttons. Drop images and files into the input box. What you write here or on a phone goes into the tab at once, even while it is working; so do messages from other bots and computers. The Chat / Terminal switch (`Cmd+Shift+M`) changes every tab at once, and tabs opened later follow it (Settings → Advanced brings back switching one tab at a time); Settings → Interface style sets the default. |
| **Pictures in chat** | The pictures in your messages show as thumbnails above your words; a click opens a viewer (the arrows or ← → step through every picture in the conversation, Esc closes). Pictures pasted into the message box are square tiles you can open or remove. The thumbnails are read from the conversation's own record, so they still show after the temporary file is gone. A Codex tab's chat view shows what you typed and the pictures you sent again (Codex CLI 0.147 and later), and not Codex's own instructions. |
| **Signing in again** | When a Claude Code tab's sign-in expires, the chat view shows a card that takes you through signing in again, with buttons only: it types `/login`, offers the subscription or the API account, opens the sign-in page on the computer you are at, takes the code if the page gives one, and then offers to send your last message again. |
| **Bots** | Every AI tab starts as a temporary bot; press **Keep** and it becomes a bot with a name, a face, a job, skills and a memory folder it writes before it closes. Switch its CLI or model later and the name, face and memory stay. A bot knows who it is from its first word: where the program takes added standing instructions (Claude Code, pi and launchers named after them), its name, what it looks after and where its memory is go in there on every start (a relaunch, Telegram's /relaunch, a restore after the computer restarted), so neither compaction nor /new loses them; other programs get them as the first message. A pi tab started again goes on with the conversation it was in, on the model that conversation was switched to. [docs/bots.md](docs/bots.md) |
| **Faces** | Shape and colour are who a bot is (12 shapes, 14 colours); the expression is what it is doing: working, waiting on you (`?`), stuck, done, writing memory, resting. |
| **Primary bot** | The card at the top of the sidebar (up to two, side by side): it takes stock of who is busy, stuck or waiting on you, and hands the work to the right bot. Dispatching needs bot-to-bot messaging (A2A), an experimental switch that is off by default. While a bot is primary it appears only on its card, not again in the list. |
| **Two primary bots** | Drag a second bot beside the first: both get the primary bot's playbook, may send to your phone with `sfctl tg-send`, are starred, and sit at the secretary's desk and the one beside it. What only one bot can receive (Telegram's default when no tab is picked, `/home`, the board's Tidy) stays with the first, the left card; drag one card onto the other to swap. |
| **Job review** | Once a day, the first memory save also asks a bot to compare its job with the work it has really been given: one with no job writes its first, one whose job has drifted rewrites it, and a procedure it keeps doing becomes one of its own skills (`sfctl bots-self --job`; every change is kept in `role-history.md`, so you can put one back). A switch in Settings → Bots, on by default. |
| **`#name` in a message** | A message that names a tab or bot with `#` (or `#computer/name` for one on a paired computer) tells a Claude Code tab which tab that is, whether it is awake and the command to look at it or hand it work; Codex, the other AIs and every bot get the same rule in the instructions ShellBot already gives them. |
| **"Needs your decision"** | A bot's question and its numbered options reach your phone or Telegram; one tap answers that bot. |
| **Tasks** | A bot keeps what it is doing as tasks (`sfctl task add`, `update`, `note`, `done`, `drop`): owner, next step, due date, what it waits for, and a line of history for every change. `sfctl task mine` shows a bot its open tasks and what other bots wait on it; `--decision` puts a question only you can answer on your own list (`sfctl task list --decisions`); `sfctl task stuck` lists what nothing has happened to for too long. A hand-off can belong to a task (`--for-task N`) and its answer comes back onto it. Everything is one database file on your computer, backed up daily (seven kept), with keys and tokens masked before they are written. |
| **Office** | Experimental; on by default for a new install (an existing install keeps its setting), with its switch in Settings → Office. The Office button in the row at the top of the sidebar opens an office floor over the window: bots are the staff at their own desks (the primary bot at the lobby desk), AI tabs that are not bots are interns at a long table, and the subagents a Claude Code tab launches are part-timers standing beside whoever sent them until they finish, so a stuck one is easy to see. A Zoning select at the top arranges the staff by AI (the default: a walled room per CLI), in custom groups, or in one room. A lit screen, a red "!", a yellow sign and a coffee cup mean busy, waiting on you, stuck and idle, the same as the tab lights; click a person to follow them (the panel has a Conversation page, short like the chat view, with a box to give them an instruction and buttons to answer a question they ask; a bot with no open tab and a part-timer get no box; a paired computer's bot or intern that has a tab gets the same page, and what you write is sent to that computer), drag a bot to swap seats. An intern's Details page says what it is doing and has Ask to leave (a second press within 4 seconds closes its tab, on a paired computer too); a picture pasted into the box is sent with the words. The lobby’s whiteboard is the task board: sticky notes in four lanes by urgency (urgent, important, in progress, not urgent), and a note’s card has buttons to mark a task done or leave a note, so you can update a task yourself; the same whiteboard also opens without the office (see Task board). The calendar on the wall shows the loops and schedules by day, week or month, each with the agent that owns it: only the agent changes a schedule; you can switch it on or off or ask its owner to change how often it runs. Each paired computer’s room seats that computer’s primary bot and has its own read-only whiteboard of that computer’s tasks (on a two-way pairing both computers see each other’s; on a one-way pairing only the main computer sees its member’s); a computer on an older build shows “version is older” until it is updated, and both computers need v0.57.0 or later. The office’s words follow Settings’ Interface size. With the switch off nothing runs. Most of its own text follows the interface language, English, Chinese or Japanese; a paired computer's part-timers are not shown, and hand-offs are not drawn as flying paper yet (the key already lists them). |
| **Task board** | A board button in the row at the top of the sidebar, in the terminal view and in the chat view, whether or not the office is on, with a red count of the decisions waiting for you. It (or Cmd/Ctrl+Shift+B) opens the whiteboard of sticky notes in four lanes by urgency (urgent, important, in progress, not urgent), without the office floor; with paired computers, a This computer / Next door switch at the top shows their boards, read only. A decision card’s main button is Reply: the answer is required, it closes the card and, ticked by default, passes the line on to the bot that asked; the other cards keep their done and note buttons. Every bot’s system prompt now says to put anything it asks you to decide or confirm on the board as a decision card (one per question, no duplicates) and to close it once you have answered. The count is read about every 20 seconds, only while the window is visible. When someone should hear of an answer but cannot be told, the answer box says “Can’t tell X” and why. “Don’t share tasks with paired computers” (Settings → Office, off by default) keeps this computer’s whiteboard from paired computers; their board then says this one is not open to them. The wall calendar is currently in the office only. |
| **Board table** | In the board's top right, switch Sticky notes to **Table**: every question waiting on you is one row, in full, grouped by the bot that asked, with its background and the related questions. Options written in a question (①②, 1. 2., A/B) become buttons that fill in the answer; fill in what you can and press **Shift+Enter** (or Send N): each answer reaches whoever asked, and the first primary bot gets one summary of the round. Next to Waiting for you are sheets for Urgent, Important, In progress and To do, like the tabs of a workbook; Shift+Enter sends the current sheet. A picture pasted into an answer or note is saved and typed in as a path; a long question is shown whole. |
| **Tidy** | The board's header has **Tidy**: after asking (you choose how long a task must have been quiet: All, 1 hour, 12 hours, 1 day, 3 days or 7 days; 3 days at first, then the last choice is remembered), it sends the primary bot one message listing every open task quiet for that long; the bot checks each one, closes what is done with the reason on the card, and reports once. With none quiet for 3 days and no earlier choice, it starts on All. `sfctl task tidy` does the same (`--days 0.5` is 12 hours; `--dry-run` shows the message). A paired computer's board and the phone app have no Tidy. |
| **Waiting on you** | What waits on you stays in reach on the right: tabs waiting on a menu or a question (the options are buttons you can answer from the list) and decision cards (overdue first, then due soon, then longest waiting), each of which opens in place to be answered (the bot that asked is told), jumped to, or seen on the board; one line per paired computer. In the chat view it is a docked column when the window is wide and otherwise a thin strip that opens a drawer; in the terminal view it is a capsule that opens the same drawer. The terminal is never resized, open or folded is remembered across restarts, and nothing is read while the window is hidden. Deliverables sit below the decisions (see **Deliverables**). |
| **Bookshelf and personnel cabinet** | The lobby's bookshelf (the one by the sofa) and a personnel cabinet behind the secretary open from the office or from Bookshelf and Personnel in its tool bar, in one shared popup: a list you can search and filter, a preview, and actions. The bookshelf holds each bot's memory, its skills (SKILL.md and the Markdown files it links to) and its session summaries, with a red number for the bots whose memory is over 80% full. The personnel cabinet holds each bot's file: duty, CLI and model, awake or resting, open tasks and the schedules it owns; external bots and bots on a local model are labelled. Both are read-only (Open in editor, Ask the bot to update, Edit duty), and anything that looks like a secret is masked before it reaches the page. Plugins can add their own office objects the same way. |
| **Memory tidy** | Settings → Bots → Tidy memory when it is nearly full (on by default): while MEMORY.md is over 80% of its 6,000 characters, the save that already happens also asks the bot to bring it down to 60%, moving the details into topic files under its `memory/` folder (moved, not deleted). The bookshelf lists them as Memory detail. |
| **Deliverables** | The files and links a bot hands over land on its owner's desk in the office as a pile of papers, with a small object per file type. Open one, then keep it on the desk, take it away (kept in history) or ask the bot to change it. Bots register what they hand over with `sfctl deliver add <path or link> --title …`, and every bot's system prompt says so; when a bot forgets, the files its reply mentions are offered as “maybe a deliverable” at the end of the turn and go on the desk only if you accept them. Keys, credentials, config files and code are never picked up, and previews mask anything that looks like a secret. Deliverables are also listed under Waiting on you, with a paperclip and count on the owner's avatar in the sidebar, and behind Deliverables in the office's tool bar. |
| **Ops board** | Experimental, off by default; Settings → Office turns it on. A TV on the lobby wall shows this computer's CPU, memory, network and disk, and turns yellow for a warning and red, with a banner saying why, when something stays wrong; the computer then shows one system notification and the sidebar's Office button gets a red dot, so it is seen with the office closed. The TV, or Ops in the office's tool bar, opens the detail window: every core, memory split into apps, wired, compressed and cache, memory pressure for the last 30 minutes and 24 hours, swap, network speed, the free disk, the top 5 programs (sorted Auto, CPU or Memory) and the rules, each of which can be switched off or given another number. With the window closed it reads every 5 minutes (about 11 ms of CPU per reading, measured on macOS) and with it open every 2 seconds; it installs nothing, reads no file contents and sends nothing anywhere. macOS is measured, Linux has been tried on recorded output only, and Windows is read too (v0.62.0) but has not been measured on a real Windows computer. Each paired computer's room has a small TV of its own with a read-only detail window (both computers need v0.62.0 or later; a grey TV says why when it cannot show one). It also shows CPU and GPU temperatures where they can be read (the CPU on Linux, NVIDIA cards on Linux and Windows; macOS and the Windows CPU cannot be read without administrator rights and say so), with two alert rules (CPU above 90 °C, GPU above 85 °C for 5 minutes). Read on a real Linux computer with an NVIDIA card; the GPU temperature on Windows has not been measured on a real machine yet. |
| **Arrange rooms** | Arrange, at the bottom right of the office, steps the view back and draws dashed slots around this computer's building. Drag a paired computer's room by its handle onto a slot (it snaps); Done keeps the arrangement, Cancel or Esc leaves it as it was, Restore default goes back to the row; Tab, the arrow keys and Enter do the same from the keyboard. This computer's building stays in the middle. The arrangement is kept on this computer and is the same in the 3D and flat views. |
| **Office styles** | Settings → Office → Office style, or the Style button on the office's tool bar: Night blue (the default), Warm wood or Nordic light. In the last two the windows show the sky at this computer's place: the sun, the moon's phase, and with Weather outside the windows (on) clouds, fog, rain, snow and thunder (from MET Norway, at most every 30 minutes, sending only an approximate place). A style changes only the look. |
| **Festival decorations** | The office decorates itself by date: for Christmas (12/1–12/26) a lit tree, presents, wreaths and Santa hats; for New Year (12/31–1/1) party hats, confetti and a banner. Settings → Office → Festival decorations turns them off or previews one. The accessory library adds Taiwanese touches (bubble tea, an electric rice cooker, a Taipei 101 model…) and a batch grouped by place. |
| **Office on the phone** | An iPhone or iPad paired with this computer can open the office, read only (it needs the phone app version that has the office, and the app can still only be installed by a developer): the rooms, who is busy, waiting on you or stuck, the lobby board, calendar and ops board, and the paired computers' rooms. The board there has only the sticky-note view; the table is on the computer. Tapping a person opens their conversation. |
| **Sidebar** | Bots, the office and the board are three buttons in a row at the top of the sidebar (under “+ New conversation” in the chat view), whether or not the features are on; a feature that is off is dashed and opens an intro card with “Turn on” and “Not now”. After an update a three-step tour points at the row. The foot is one row: Settings, the guide, the AI’s manual and About, with their words when there is room and icons when narrow. Esc on a window that covers the terminal (the guide list, the office, the intro cards, the dialogs) closes that window and never reaches the CLI underneath. Every emoji and symbol used as an icon is now one set of thin-line icons. |
| **Settings** | A wide, two-column window that grows with the window up to 1200 px: General, Bots, Office, Loops, Launch presets, Connect, Telegram, LINE and Advanced on the left (a row on top at 900 px), each row with its name and hint on the left and its control on the right. Launch presets are a table where the whole command is shown and wraps, and presets can be edited, added, deleted and dragged. The office switch is under Office and the role-groups switch under Bots. |
| **Remote tabs** | A tab opened from the sidebar's other-ShellBot section follows this computer's mode: in chat style it opens as a conversation read from that computer, otherwise you get its terminal. Its name carries "Remote · machine name" and the message box names the machine; your messages, answers, "send now" and signing in again go to that computer. Both computers need v0.46.1 or later; an older one shows its terminal with a line saying to update. Computers come first in that section; paired phones and tablets fold into one “Mobile devices” row (how many, how many are on; closed by default; one line each with its light, its name and ✕ to unpair, and no Message or File since they cannot run an AI CLI). After the other computer restarts ShellBot, its tabs on your side fill the pane again by themselves; only the computer you are looking at needs the update, the other one does not need to be touched. A paired computer's New session dialog lists the agents installed on that computer, so one set up over there no longer has to be typed in. |
| **iPhone / iPad app** | Pairs with your computer through Frame Link (Tailscale when you are off your network): bot list, chat view, one-tap answers. Not on the App Store; developer install only. [docs/mobile-link.md](docs/mobile-link.md) |
| **Supported CLIs** | Claude Code, Codex, Grok Build, OpenCode, Pi, Cursor and Antigravity are built in; any other terminal command opens as a tab too. Usage display for most of them. |
| **Connect** | Settings → Connect is a catalog of apps: a search box, categories, what needs your attention at the top and a row of recommended ones (Gmail, Google Calendar, Google Drive, Notion). Google Drive, Google Calendar, Notion and Slack link through the Claude account's connectors (Claude tabs): press Connect, ShellBot opens that service's own page on claude.ai, and when you come back it tests the connection by itself. Gmail is different: the Gmail server on this computer is recommended (any AI; the permission stays on this computer and reads mail only by default; it is added to, and tested in, the CLI the primary bot runs on, Claude Code or Codex), and the claude.ai connector comes second, for Claude tabs only. Connections that already work on this computer are recognized too, and the row says which way each goes (the Claude account’s connector, or a local MCP server you set up yourself); a server you added yourself is never removed when you disconnect. Right now it only labels them: you cannot pick the way on this page. The Google Cloud steps say which audience to pick: Internal (a company Google Workspace address) does not expire; External stays in testing and asks you to sign in again every 7 days. “N connected” counts only what works; what needs fixing is counted apart. On a Mac, Reminders and Calendar have a beta route (a local server that asks before every change) that has not been tried on a real Mac yet, so macOS may not ask for access; Messages and Notes are listed as not available yet. A new service is one description file. ShellBot itself neither reads nor stores any mail. Plaud: sign in in the browser and every bot can read your recordings (Plaud’s own server on this computer, read-only, four steps; reading tried with a real account; it never sends a recording for transcription). A bot can also walk a connection through in the conversation with `sfctl connect step`. [docs/connectors.md](docs/connectors.md) GitHub: a fine-grained token kept in the system key store and one MCP gateway added to the AI programs you tick (read-only unless you allow changes; not supported on Linux yet). Figma: its server added to Claude Code, Codex and Cursor, and you sign in once. Neither has been tried with a real account yet. |
| **Guide** | A first launch gets a short tour of the features (Next, Back, Skip). The sidebar's Guide button lists every feature with what it does and where it is; "show me" opens the Settings tab it lives on and points at it, and what is new since you last looked is counted on the button. During the tour the rest of the screen is dimmed and the place it points at gets a bright ring. A computer that already ran ShellBot gets no popup. [docs/guide.md](docs/guide.md) |
| **Find a tab** | The sidebar's search takes a name, a job or the latest line. Chips under it filter by Bot or by tab (temporary ones and terminals), and by idle, quiet for over 30 minutes, or newest reply first; the choice is remembered. |
| **Image/file paste** | `Cmd+V` screenshots, Finder files, or drag & drop. Preview bar + auto-attach on Enter. |
| **Multi-tab** | Multiple CLI sessions side by side. Named tabs, drag reorder. |
| **tmux persistence** | Sessions run inside tmux. Close ShellBot → reopen → all tabs and scrollback survive. (Windows restores the tab list; Claude Code and Codex reattach to their conversation, scrollback is not kept.) |
| **Telegram bridge** | One TG bot routes across all sessions. `/list`, `/1 /2` to switch, voice messages (STT), file/photo forwarding. **Reply** to a message and it goes to whoever sent it, not to the tab you have selected: a tab's own message goes back to that tab, a scheduled script's push to the bot that looks after that schedule (`owners` in `schedules.json`; a script registers its push with `sfctl tg-push`), and when nobody is known you pick from buttons. The selected tab does not change. From v0.76.2 it reconnects by itself after the network drops or stalls, and messages sent meanwhile arrive once (tested with a simulated Telegram server; not yet against the real one). [docs/ai-skill.md](docs/ai-skill.md) |
| **Status lights** | Each AI tab shows whether it is working, waiting on you, stuck or done, read from the CLI's own conversation log and the screen. |
| **Session rename** | Double-click tab or sidebar to name sessions. Syncs to TG `/list`. |
| **Ctrl+Click file paths** | Click local file paths in terminal output to open in default app. |
| **Right-click copy/paste** | Select → right-click = copy. Nothing selected → right-click opens a small menu, and Paste pastes only when you pick it (a right-click never pastes by itself). |
| **Presets** | Saved commands with emoji icons. Drag to reorder. |
| **Settings tabs** | General (font, UI scale S/M/L, language), Bots, Telegram Bridge (connection, STT providers), LINE, Connect, and Advanced (auto /compact, the model badge, the local HTTP API, idle-tab clean-up and the Telegram and LINE wrappers; experiments nobody used are gone). |
| **Two-tier reload** | UI changes → hot reload. Python changes → full restart with session preservation notice. |
| **Cross-platform** | macOS (WKWebView), Windows (Edge WebView2), Linux (GTK WebView). |
| **Auto-update** | Startup check + one-click update. TG `/update` and `/update_now` for remote management. |
| **i18n** | English, 繁體中文 and 日本語; choose in Settings → General → Language. The main window (settings, sidebar, pairing and remote maintenance, usage, accounts) and most of the office follow it; text sent to bots and Telegram is unchanged. With Japanese, text sent to bots and Telegram, and what sfctl gets back, stays in English or Chinese, as before. A new install follows the system: Traditional Chinese on a Chinese system, Japanese on a Japanese one, English elsewhere. |

<details>
<summary>繁體中文</summary>

| 功能 | 說明 |
|---|---|
| **操作這台電腦：讓 AI 看畫面、點、打字（實驗性）** | AI 分頁可以請你讓它操作這台 Mac 或 Windows 電腦上的 App。每次都要你按允許，有停止鍵；預設關閉。Windows 版剛做好：不用給權限，停止鍵是 Ctrl+Alt+Esc，還沒有聲控模式。實際動手和把關的是另一支輔助程式 ShellBot Computer，AI 只能提出要求。目前輔助程式要自己從原始碼建置，設定 →「進階」會一步步帶你做，包括兩個 macOS 權限。每次允許有效 15 分鐘；按 Ctrl+Option+Esc、橫幅的「停止」或鎖螢幕就結束。瀏覽器、郵件、聊天、金錢、檔案、終端機和 AI 類 App 裡每一步都會問你；系統設定、密碼 App、遠端桌面、VPN、金融 App 和 ShellBot 自己一律拒絕。畫面內容會送給那個分頁的 AI，也就會送到它的供應商。也可以只在背景操作指名 App 的按鈕和欄位：不動指標、不按鍵、不把視窗叫到前面、也不拍畫面。 |
| **少問幾次：不逐步問、全權交給 AI、交辦幾小時** | 信得過這件事時，可以勾「不逐步問」讓 AI 一路做完；要再放手，有「全權交給 AI」和限時的「交辦」。都不會預設幫你開到底，視窗會寫清楚限度。「不逐步問」：送出、刪除、付款、關閉、發布、分享、授權、產生金鑰、打密碼這類步驟照樣會問。按鈕名稱只有 Chrome 在真的 Mac 上實測過，其他瀏覽器和網頁包成的 App 每一步都問。「全權交給 AI」（實驗性，不勾就不會開）：刪除、關閉、發布、授權、金鑰、密碼這類步驟會跳視窗，10 秒沒回應就照做；看得出是付款或轉帳的步驟等你，10 秒沒回應就跳過並通知手機。這時範圍不再只限視窗裡列的 App，終端機指令會直接做（包括刪除），送出不再問，名稱看不出是付款的按鈕（例如只寫「確認」）可能直接按。「交辦」：指名 App 時可以選 1、2、4 或 8 小時，同一個分頁再要求這些 App 不再跳視窗，你勾的類別（送出、刪除、對外發布，預設都不勾）不問就做；瀏覽器裡只限列出的網站。付款、授權、金鑰和密碼、終端機和 AI 類 App 不能交辦。 |
| **用講的：語音控制和聲控模式（實驗性）** | 按快捷鍵講一句，確認後打進主要 bot 的分頁。聲控模式讓 AI 照你講的操作電腦。語音只在這台 Mac 上辨識；預設關閉，只有 macOS。中英混講還沒用真人聲音試過。語音控制：Ctrl+Option+V 開始和結束，文字出現在確認框；Enter 打進分頁，Esc 什麼都不送。聲控模式（macOS 26 以上，要先打開「操作這台電腦」）：Ctrl+Option+M 開口說話，每句直接送進分頁，中間沒有確認框，喇叭播出的聲音也會被聽到。說停或按 Esc 就停止。兩個模式都不能替你按「允許」。麥克風錄音時文字會邊說邊出現，停止後可以改了再送。 |
| **團隊 skill 庫（實驗性）** | 團隊有自己的 skill 庫的話，在「設定 → 連結」接上，AI 分頁就能查裡面的 skill，有新版會列出來讓你按「更新」。預設關閉。「更新」會先列出要改哪些檔，你確定了才寫入，換掉的每個 skill 都留備份。回報使用情形（哪些 skill、幾次、哪個 AI 程式、模型和 bot，不含對話內容）要另外按它自己的按鈕才會開。辦公室大廳多了一台「技能機」。清單要等之後的版本才有，現在它只會照實說有沒有接上。 |
| **Bot 分身：同一個 bot 分頭做事（實驗性）** | 某個 bot 事情太多時，開一個分身：同樣的執掌、帶著一份記憶，在自己的分頁做事，每個 bot 最多兩個。預設關閉。分身用和本尊一樣的指令開新對話，權限不會更多。按分身那列的「合併」會列出它多記了什麼，你勾選的行另存成一個檔交給本尊，不會直接改本尊的記憶；「復原」可以放回去。 |
| **看板：自己開卡，舊題目一次清掉** | 看板的「＋ 開卡」可以直接把工作交給 bot。「等你決定」的舊題目能一次填「不用管」，回覆裡的 #編號滑過去就看得到內容。開卡只有「要做什麼」必填，也可以指定 bot、期限、急不急和完成標準；Token 預算只記錄和顯示，不會停掉 bot。表格的「等你決定」每題都有「不用管」，上方可以把問了 3、7、14 天以上或全部的題目一次填好，按「送出」才會關掉。緊急的題目不會被填到。終端機和對話畫面裡點 #編號，直接在白板上打開那張便利貼。 |
| **外部 bot：接 Grok Bot，對話看得完整** | 在「設定 → 連結」接上 Grok Bot，回覆經 Tailscale 回到 ShellBot。點外部 bot 會在對話畫面打開完整對話。回覆入口要你打開才啟動，只聽 Tailscale 位址，只能回覆送給它的訊息。外部 bot 的話一律標明是外部 bot 說的，不是你說的。另外有「Dot 本機收件匣」：讓你自己的助理在這台 Mac 上取件、回覆（macOS 和 Linux）。 |
| **用 Even Realities 眼鏡跟 bot 說話** | 經 Tailscale，在眼鏡上說的話打進你開放的 bot 分頁，回覆顯示在眼鏡上。預設關閉。設定 →「進階」打開，面板可以複製網址、產生和刪除 token、挑可以叫的 bot。也有「唯讀」模式。電腦睡眠時連不到。另有「也在區網上接收」的開關；區網是不加密的 HTTP，打開前會先問你。 |
| **做完會跳通知** | 在這台 Mac 上送出的回合完成或等你回應時，跳桌面通知、Dock 圖示跳一下。通知 webhook 預設只送卡住、提問和錯誤；要全部都送可以在設定 →「一般」改。 |
| **可能是交付物，一鍵判讀** | 候選檔案太多時按「一鍵判讀」：先清掉重複和不見的，再請主要 bot 建議收下或忽略，按了才套用。 |
| **終端機角落的小辦公室** | 辦公室開著時，終端機右下角看得到目前分頁的 bot；點一下打開辦公室，擋到字可以拖開。 |
| **對話畫面** | 分頁可以改看對話而不是終端機：AI 的回覆一則一則排好，工具呼叫收成一行，要你決定的事變成按鈕。圖片和檔案可以直接拖進輸入框。你在這裡或手機上寫的訊息，分頁正在跑也會直接送進去，其他 bot 和電腦送來的訊息也一樣。「對話／終端機」切換鈕（`Cmd+Shift+M`）一次切全部分頁，之後新開的分頁也照這個（設定 →「進階」可以改回每個分頁各自切換）；設定 → 介面風格決定預設。 |
| **對話畫面的圖片** | 你訊息裡的圖片顯示成縮圖，放在文字上方；點一下打開看圖視窗（箭頭或 ← → 在這段對話所有的圖之間切換，Esc 關閉）。輸入框裡貼上的圖片是可以點開或移除的方形縮圖。縮圖從對話本身的紀錄讀，暫存檔被清掉之後也看得到。Codex 分頁的對話畫面會再次顯示你打的字和傳的圖（Codex CLI 0.147 起），不再出現 Codex 自己的系統說明。 |
| **重新登入** | Claude Code 分頁的登入過期時，對話畫面會出現一張卡片帶你重新登入，只要按按鈕：它替你送出 `/login`，讓你選訂閱帳號或 API 帳號，在你眼前這台電腦打開登入頁，登入頁給了代碼就收下，最後問你要不要把剛才那則訊息再送一次。 |
| **Bots** | 每個 AI 分頁一開就是臨時 bot；按「記住」就變成有名字、有臉、有執掌和 skill、有自己記憶資料夾的 bot，關閉前會自己寫記憶。之後換 CLI 或模型，名字、臉和記憶都留著。bot 從第一句話起就知道自己是誰：程式有提供額外常駐指示的地方（Claude Code、pi，以及用它們名字命名的啟動器），名字、負責什麼、記憶放在哪裡，每次啟動（重啟 CLI、Telegram 的 /relaunch、電腦重開後接回）都放在那裡，長對話被壓縮、按 /new 都不會弄丟；其他程式則當第一則訊息交給它。pi 分頁重新啟動時，會接著原本的對話，用對話裡切換過的模型。[docs/bots.md](docs/bots.md) |
| **臉** | 形狀和顏色是 bot 的身分（12 種形狀、14 種顏色），表情是它在做什麼：做事、等你決定（`?`）、卡住、做完、寫記憶、休息。 |
| **主要 bot** | 側欄最上面的卡片（最多兩位，並排兩張）：先盤點誰在忙、誰卡住、誰在等你，再把工作派給對的 bot。派工要用到「bot 之間傳話（A2A）」，這是預設關閉的實驗開關。當主要 bot 的時候，它只出現在它的卡片上，清單裡不再重複。 |
| **兩位主要 bot** | 把第二個 bot 拖到第一張旁邊：兩位都拿主要 bot 的派工說明、都能用 `sfctl tg-send` 通知你的手機、都有星號，辦公室裡坐秘書長桌和旁邊那張。只能交給一位的事（Telegram 沒選分頁時的預設對象、`/home`、看板的「整理」）仍交給第一位，也就是左邊那張；把一張卡拖到另一張上可以對調。 |
| **執掌檢查** | 每天第一次存記憶時，會順便請 bot 對照實際交給它的工作看自己的執掌：還沒寫的寫第一版，跟實際有落差的改寫，常做的固定流程寫成它自己的 skill（用 `sfctl bots-self --job` 寫入；每次修改都記在 `role-history.md`，可以改回去）。設定 → Bots 有開關，預設打開。 |
| **訊息裡的 `#名稱`** | 訊息裡用 `#` 點名某個分頁或 bot（配對電腦的用 `#電腦/名稱`），Claude Code 分頁收到時會另外附上一行：它是哪個分頁、醒著沒、用什麼指令看它或交辦給它；Codex 等其他 AI 和每個 bot 則在 ShellBot 原本給它們的說明裡多了這條規則。 |
| **「要你決定」** | bot 的提問連同編號選項送到手機或 Telegram，一按就回答那個 bot。 |
| **任務** | bot 把正在做的事記成任務（`sfctl task add`、`update`、`note`、`done`、`drop`）：誰負責、下一步、到期日、在等什麼，每次變動留一行紀錄。`sfctl task mine` 讓 bot 看到自己手上的任務和別的 bot 在等它的事；加上 `--decision`，只有你能回答的問題會放到你自己的清單（`sfctl task list --decisions`）；`sfctl task stuck` 列出太久沒動靜的任務。交辦可以掛在任務底下（`--for-task N`），回覆會寫回同一件任務。全部存在你這台電腦的一個資料庫檔案裡，每天備份（留七份），金鑰和 token 寫進去之前先遮掉。 |
| **辦公室** | 實驗性；新安裝預設打開，已經裝好的電腦維持原本的設定，開關在設定 →「辦公室」。側欄最上面一排的「辦公室」鈕打開一層辦公室：bot 是正職，坐在各自的桌子前（主要 bot 坐大廳的辦公桌），不是 bot 的 AI 分頁是實習生，坐長桌；Claude Code 分頁派出去的 subagent 是工讀生，站在派他的人旁邊，做完就走，卡住看得出來。上方的「分區」選單可以依 AI（預設：每種 CLI 一間有牆的房間）、自訂分組或不分區來排正職。螢幕亮、紅色「!」、黃色警示、咖啡杯，跟分頁燈號一樣，分別是在忙、等你決定、卡住、閒置；點一個人可以跟拍（面板有「對話」頁：精簡的對話，下面有傳話框可以下指令，他問的問題也能按選項回答；沒開分頁的 bot 和工讀生沒有傳話框；配對電腦上有分頁的 bot 和實習生一樣有，訊息送到那台電腦），拖曳 bot 可以換位子。實習生的「資料」頁寫著他在做什麼，並有「請他離開」（4 秒內按兩次才關他的分頁，配對電腦上的也行）；貼進傳話框的圖片會跟著文字一起送出。大廳的白板是任務看板：便利貼依輕重緩急分四欄（緊急、重要、進行中、不急），卡片上有「我做好了」和「留言」，可以自己更新任務；同一塊白板不開辦公室也能開（見「任務看板」）；牆上的行事曆用日、週、月看 loop 和排程，每一項標出負責的 agent：排程只能由 agent 調整，人只能開關，或請負責人改頻率。每台配對電腦的房間也坐著它的主要 bot，並有自己的唯讀白板，顯示那台的任務（雙向配對兩台互相看得到；單向配對只有主控那台看得到成員那台的）；舊版的電腦會顯示「版本較舊」，更新之後就有，兩台都要 v0.57.0 以上。辦公室的字跟著設定的「介面大小」走。開關關著時什麼都不跑。辦公室裡大部分的字跟著介面語言走，中文或英文；配對電腦的工讀生看不到，交辦還不會畫成飛紙（圖例先列著）。 |
| **任務看板** | 終端機模式和對話模式的側欄最上面一排都有看板鈕，辦公室有沒有打開都在，紅色數字是等你決定的件數。按它（或 Cmd/Ctrl+Shift+B）會打開便利貼依輕重緩急分四欄（緊急、重要、進行中、不急）的白板，不用開辦公室；有配對電腦時，上方可以切「這台／隔壁」，隔壁的白板唯讀。「等你決定」卡片的主要按鈕是「回覆」：答案必填，送出後卡片結案，並在預設打勾時把這一行傳給問你的 bot；其他卡片的「我做好了」「留言」照舊。每個 bot 的系統提示也加了一條：要你決定或確認的事，一題寫一張「等你決定」卡片（不重複），你回答後就結掉。數字只在視窗看得到時大約每 20 秒讀一次。回覆時該通知的人通不到，回覆框會寫「沒辦法通知 X」和原因。設定 →「辦公室」有「不分享任務給隔壁電腦」（預設關），打開後配對的電腦看不到這台的白板，對方的看板會顯示這台沒有開放。行事曆目前只在辦公室裡。 |
| **看板的表格** | 看板右上角把「便利貼」切到**表格**：每個等你決定的題目是一列、全文顯示，依提問的 bot 分組，附背景和相關題目。題目裡寫的選項（①②、1. 2.、A/B）會變成按鈕，一按就填進回答；能填的填一填，按 **Shift+Enter**（或「送出 N 題」）：每一題都送到問的人那裡，第一位主要 bot 另外收到一份這一輪的總表。「等你決定」旁邊還有「緊急」「重要」「進行中」「不急」各一頁，像試算表的分頁；Shift+Enter 送出目前這一頁。在回答或留言裡貼圖片會存成檔案、把路徑打進去；長題目顯示全文。 |
| **整理** | 看板標題列的**整理**：先問一次（可選多久以上沒動的：全部、1 小時、半天、1 天、3 天、7 天，預設 3 天，記住上次的選擇），再把那段時間沒動的開著的任務列成一則訊息交給主要 bot；它逐件查證，做完的關掉、理由寫在卡片上，最後回報一次。第一次用、而且沒有 3 天以上沒動的任務時，會先選「全部」，請它把開著的任務全部檢查一次。`sfctl task tidy` 做同一件事（`--days 0.5` 就是 12 小時，`--dry-run` 只顯示訊息）。隔壁電腦的看板和手機 App 沒有「整理」。 |
| **待你決定** | 在等你的事一直放在右邊：卡在選單或問題的分頁（選項就是按鈕，可以直接在清單裡回答），和「等你決定」卡片（過期的在前、其次快到期、再來等最久的），每張都在原地展開，可以回答（問的 bot 會被告知）、跳到它的分頁或在看板上看；每台配對電腦一行。對話模式視窗夠寬時是釘在右側的一欄，不夠寬時是一條細條，點開成抽屜；終端機模式是一顆膠囊，點開是同一個抽屜。終端機的大小不會被改，開著或收起重開也會記住，視窗沒在畫面上時不讀任何資料。「交付物」區塊接在決定下面（見「交付物」）。 |
| **書櫃和人事檔案櫃** | 大廳沙發旁的書櫃和秘書長背後的人事檔案櫃，可以直接點，也可以從辦公室工具列的「書櫃」「人事」打開，共用一個彈出視窗：可以搜尋、篩選的清單，旁邊是預覽，下面是動作鈕。書櫃收著每個 bot 的記憶、技能（SKILL.md 和它連到的 Markdown）和對話摘要，紅色數字是記憶超過 80%的 bot 數。人事檔案櫃是每個 bot 一份檔案：執掌、CLI 和模型、醒著或休息、手上任務、負責的排程；外部的和跑地端模型的 bot 會標出來。兩者都只看不改（用編輯器打開、請 X 更新、編輯執掌），看起來像金鑰的字在送到畫面前就遮掉。外掛可以用同一套方式加自己的辦公室物件。 |
| **記憶自動整理** | 設定 → Bots 的「記憶快滿時自動整理」（預設開）：MEMORY.md 超過 6,000 字的 80% 時，存記憶那一輪會順便請 bot 整理到 60% 以內，細節搬到它資料夾 `memory/` 底下的主題檔（只搬不刪）。書櫃把它們列成「記憶細節」。 |
| **交付物** | bot 交出來的檔案和連結，會登記到它主人在辦公室的桌上，像一疊公文，不同檔案有不同的小物件。打開看過之後可以先放著（留在桌上）、拿走（清掉，留在紀錄裡）或請他改（傳一行給 bot）。bot 用 `sfctl deliver add <路徑或網址> --title …` 登記，每個 bot 的系統提示也加了這一句；bot 忘了登記時，每輪回覆結束後，回覆裡提到的檔案會放進「可能是交付物」，你收下才上桌。金鑰、帳密、設定檔和程式碼一律不撿，預覽也會遮掉像秘密的字。交付物也列在「待你決定」下面，側欄頭像角落有迴紋針和件數，辦公室工具列有「交付物」鈕看全部。 |
| **維運戰情** | 實驗性，預設關；設定 →「辦公室」打開。大廳牆上多一台電視，顯示這台電腦的 CPU、記憶體、網路和磁碟，有注意事項變黃，持續異常時變紅，橫幅寫原因；異常開始時送一則系統通知，側欄的「辦公室」鈕也會出現紅點，辦公室沒開也看得到。點電視或辦公室工具列的「維運」鈕打開詳細畫面：每顆核心、記憶體分成 App／固定／壓縮／快取、最近 30 分鐘和 24 小時的記憶體壓力、交換區、網路速度、磁碟剩餘、吃資源前 5 名的程式（可以切「自動｜CPU｜記憶體」）和規則，每條規則都能關掉或改數字。詳細畫面沒開時每 5 分鐘量一次（macOS 實測每次約 11 毫秒 CPU），開著時每 2 秒一次；不裝新套件、不讀檔案內容、不送出任何東西。macOS 有實測，Linux 只用錄下來的輸出測過，Windows 從 v0.62.0 起也讀，還沒用真的 Windows 電腦量過。每台配對電腦的房間也有自己的小電視，點開是唯讀的詳細畫面（兩台都要 v0.62.0 以上；顯示不出來時電視是灰的並寫出原因）。 讀得到的地方也顯示 CPU 和 GPU 溫度（Linux 的 CPU、Linux 和 Windows 上的 NVIDIA 顯示卡；macOS 和 Windows 的 CPU 不用管理員權限讀不到，會直接寫出來），另有兩條異常規則（CPU 超過 90°C、GPU 超過 85°C，連續 5 分鐘）。Linux＋NVIDIA 已在真的電腦上讀到；Windows 的 GPU 溫度還沒在真機上量過。 |
| **整理位置** | 辦公室右下角的「整理位置」讓畫面退後一圈，這台電腦的大樓四周出現虛線格；抓配對電腦房間頂上的把手拖到格子上（會吸附），「完成」存起來，「取消」或 Esc 不改，「還原預設」回到原本的直排；也可以用 Tab、方向鍵和 Enter 操作。這台電腦的大樓固定在中間。排法存在這台電腦，立體和平面共用。 |
| **辦公室風格** | 設定 → 辦公室 → 辦公室風格，或辦公室工具列的「風格」：夜藍（預設）、暖木、北歐淺色。後兩種的窗外是這台電腦所在地的天空：太陽、月亮的盈虧，「窗外天氣」（預設開）還會畫雲、霧、雨、雪和打雷（資料來自 MET Norway，最多每 30 分鐘問一次，只送大約的位置）。風格只換外觀。 |
| **節慶裝飾** | 辦公室依日期自己換裝：聖誕節（12/1–12/26）有點燈的聖誕樹、禮物、花圈和聖誕帽，跨年（12/31–1/1）換成派對帽、彩帶和橫幅。設定 → 辦公室 → 節慶裝飾可以關掉或預覽。配件庫多了台灣小物（珍珠奶茶、電鍋、台北 101 模型…）和一批依位置分組的新配件。 |
| **手機上的辦公室** | 跟這台電腦配對的 iPhone、iPad 可以在 App 裡打開辦公室，只能看（需要有辦公室的 App 版本，App 目前只能由開發者安裝）：房間、誰在忙、等你或卡住、大廳的看板、日曆和維運戰情，還有配對電腦的房間。看板只有便利貼看法，表格只在電腦上。點一個人會打開他的對話。 |
| **側欄** | Bots、辦公室、看板三顆按鈕排在側欄最上面（對話模式在「＋ 新對話」下面），功能有沒有打開都在；沒打開的畫成虛線，按下去是介紹卡，有「打開」和「先不要」。更新之後會有三步導覽指出這一排。底部是一列：設定、導覽、給 AI、關於，寬度夠時帶字，窄了退成圖示。導覽清單、辦公室、介紹卡、對話框這些蓋在終端機上的視窗，開著時按 Esc 只會關掉它自己，不會打斷下面的 CLI。視窗裡當圖示用的 emoji 和符號都換成同一套細線條圖示。 |
| **設定** | 寬版、左右兩欄，跟著視窗變寬，最寬 1200 px：左邊分類是一般、Bots、辦公室、Loops・排程、預設指令、連結、Telegram 橋接、LINE、進階（視窗窄到 900 px 時改成上方一排），每一列左邊是名稱和說明、右邊是控制項。預設指令是表格，整行指令都看得到、會換行，可以編輯、新增、刪除和拖曳排序。辦公室開關在「辦公室」，角色群組開關在「Bots」。 |
| **遠端分頁** | 從側欄「其他 ShellBot」那一區打開別台電腦的分頁，會照這台電腦的模式顯示：對話模式就當對話打開（內容從那台電腦讀來），否則顯示終端機。名稱帶著「遠端 · 機器名稱」，輸入框寫明是傳給哪一台；你的訊息、回答、「立刻送出」和重新登入都送到那台電腦。兩台都要更新到 v0.46.1 以上；舊版那一台會顯示終端機並提醒你更新。這一區電腦排前面；配對的手機和平板收成一列「行動裝置」（幾台、幾台在線，預設收起；展開後每台一行：燈號、名稱和斷開配對的 ✕，因為不能跑 AI CLI，所以沒有訊息和檔案按鈕）。另一台電腦重啟 ShellBot 後，你這邊看到的它的分頁會自動回到撐滿畫面；只要你看畫面的這台更新就好，那台不用動。 配對電腦的「新增 session」會列出那台電腦裝的 agent，不用再手打自訂指令。 |
| **iPhone／iPad App** | 透過 Frame Link 和你的電腦配對（不在同一個網路時用 Tailscale）：bot 清單、對話畫面、一按就回答。還沒上 App Store，目前只能由開發者安裝。[docs/mobile-link.md](docs/mobile-link.md) |
| **支援的 CLI** | 內建 Claude Code、Codex、Grok Build、OpenCode、Pi、Cursor、Antigravity；其他終端機指令也能開成分頁。大部分有額度顯示。 |
| **連結** | 設定 →「連結」是應用程式目錄：有搜尋框、分類，最上面是需要你處理的，接著是推薦（Gmail、Google 日曆、Google Drive、Notion）。Google Drive、Google 日曆、Notion、Slack 都透過 Claude 帳號的連接器（Claude 分頁可用）：按「連結」，ShellBot 直接打開 claude.ai 上那個服務的頁面，回到 ShellBot 時自動測試。Gmail 不一樣：推薦用這台電腦上的 Gmail 伺服器（每種 AI 都能用，授權存在這台電腦，預設只讀信；加進主 bot 用的 CLI，Claude Code 或 Codex，並在同一種 CLI 的分頁測試），claude.ai 的連接器排第二，只給 Claude 分頁用。這台電腦上本來就能用的連線也會認出來，那一列會寫走哪一條路（Claude 帳號的連接器，或你自己設的本機 MCP 伺服器）；斷開連結不會刪掉你自己加的伺服器。目前只標出來，不能在這一頁挑走哪一種。Google Cloud 的步驟會說明選哪一種對象：公司 Google Workspace 信箱選 Internal，不會過期；選 External 會停在測試中，Google 每 7 天要重新登入一次。「已連結 N 個」只算真的通的，要處理的另外算。Mac 的提醒事項和行事曆有測試版路線（本機伺服器，每次修改前都會先問），還沒在真的 Mac 上試過，macOS 可能不會跳出授權；訊息和備忘錄標成「還不能連結」。新增一個服務只要一份描述檔。ShellBot 本身不讀、不存任何信件。Plaud：在瀏覽器登入，每個 bot 就能讀你的錄音（用 Plaud 官方的本機伺服器，只讀，共四步；讀取已用真帳號試過，不會送轉寫）。bot 也能在對話裡用 `sfctl connect step` 把連線一步步做完。[docs/connectors.md](docs/connectors.md) GitHub：細粒度 token 存進系統鑰匙圈，一個 MCP 閘道加進你勾的 AI 程式（預設唯讀，勾「也允許修改」才能寫；Linux 先不支援）。Figma：把它的伺服器加進 Claude Code、Codex 和 Cursor，你再登入一次。兩者都還沒用真的帳號試過。 |
| **導覽** | 第一次開 ShellBot 會走一段功能導覽（下一步、上一步、略過）。側欄的「導覽」按鈕列出每個功能做什麼、在哪裡，「指給我看」會打開它所在的設定分頁並指出位置，上次看過之後的新功能會在按鈕上顯示數量。導覽時其餘畫面會壓暗，指到的地方有一圈亮框。已經在用 ShellBot 的電腦不會跳出導覽。[docs/guide.md](docs/guide.md) |
| **找分頁** | 側欄的搜尋用名稱、執掌或最新一句來找。下面的泡泡可以只看 Bot 或只看分頁（臨時的和終端機），也可以只看閒置、超過 30 分鐘沒動靜、最近回應排在上面；選的狀態會記住。 |
| **圖片／檔案貼上** | `Cmd+V` 貼截圖、Finder 檔案，或拖放。預覽列顯示，按 Enter 時自動附上。 |
| **多分頁** | 多個 CLI 工作階段並排。分頁可命名、拖曳排序。 |
| **tmux 持久化** | 工作階段跑在 tmux 裡。關掉 ShellBot 再打開，所有分頁和捲動紀錄都還在。（Windows 保留分頁清單，Claude Code、Codex 會接回對話，捲動紀錄不會留。） |
| **Telegram 橋接** | 一個 Telegram bot 串起所有工作階段：`/list`、`/1 /2` 切換、語音訊息（STT）、檔案和照片轉傳。對訊息按「回覆」，會送給發那則訊息的人，不是你目前選的分頁：分頁自己的訊息回到那個分頁，排程腳本的推播交給負責那個排程的 bot（`schedules.json` 的 `owners`；腳本用 `sfctl tg-push` 登記它的推播），都不認得時用按鈕選。你選的分頁不會變。v0.76.2 起，網路斷掉或卡住後會自己接回，期間傳來的訊息接回後會收到、不會重複（用本機模擬的 Telegram 伺服器實測，還沒對真的 Telegram 伺服器試過）。[docs/ai-skill.md](docs/ai-skill.md) |
| **狀態燈** | 每個 AI 分頁顯示它是在做事、等你、卡住還是做完，從 CLI 自己的對話紀錄和畫面判斷。 |
| **工作階段改名** | 雙擊分頁或側欄命名，同步到 TG `/list`。 |
| **Ctrl+點擊檔案路徑** | 點終端機輸出裡的本機檔案路徑，用預設程式打開。 |
| **右鍵複製／貼上** | 選取後右鍵 = 複製。沒有選取時右鍵會開一個小選單，要選「貼上」才會貼（右鍵本身不會貼）。 |
| **預設指令** | 帶 emoji 圖示的常用指令，可拖曳排序。 |
| **設定分頁** | 一般（字型、介面大小 S/M/L、語言）、Bots、Telegram 橋接（連線、STT 供應商）、LINE、連結，和進階（自動 /compact、模型標籤、本機 HTTP API、閒置分頁清理、Telegram 和 LINE 的包裝設定；沒人用的實驗已拿掉）。 |
| **兩段式重載** | 改介面 → 熱重載；改 Python → 完整重啟並提示分頁已保留。 |
| **跨平台** | macOS（WKWebView）、Windows（Edge WebView2）、Linux（GTK WebView）。 |
| **自動更新** | 啟動時檢查，一鍵更新。Telegram 用 `/update`、`/update_now` 遠端管理。 |
| **多語系** | 英文、繁體中文和日文，在設定 →「一般」→「語言」切換。主視窗（設定、側欄、配對與遠端維護、用量、帳號）和大部分辦公室都跟著走；送給 bot 和 Telegram 的字不變。 選日文時，送給 bot、Telegram 的字和 sfctl 拿回去的字照舊是英文或中文。新安裝時跟著系統：中文系統用繁體中文，日文系統用日文，其他用英文。 |

</details>

## Install

**One URL, any device** — open **https://h2ocloud.github.io/shellbot/#install** (the product page, in English, 繁體中文 and 日本語). It detects your OS and shows the right command with a copy button. Re-running the same command later updates ShellBot in place.

Prefer to copy directly:

### macOS / Linux

```bash
curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash
```

Some Linux desktops (Ubuntu's among them) come without `curl`; there, use `wget -qO- https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash`.

Paste it into a terminal on a brand-new computer and it gets to ShellBot open: whatever is missing it installs, whatever is there it leaves alone. Each step says what it installs and why.

| Missing piece | macOS | Linux (apt / dnf / pacman) |
|---|---|---|
| Package manager | Homebrew | the system's own |
| git, a C compiler | Apple's Command Line Tools (Homebrew brings them) | `git` |
| Python 3.10+ with venv | Python 3.12 from Homebrew (not Apple's: its privacy permissions would not stick) | `python3`, `python3-venv` |
| tmux | `tmux` | `tmux` |
| The window | built in (WebKit) | GTK 3, WebKit2GTK, PyGObject (`python3-gi`, `gir1.2-webkit2-4.1`, …) |

Linux was tried from scratch on Ubuntu 22.04 and 24.04, Debian 12 and Fedora 45; Arch (pacman) is supported but not yet tried.

Then ShellBot itself in `~/.local/apps/shellframe`, its Python packages, the `shellframe` and `sfctl` commands, and ShellBot.app (macOS) or an app-menu entry (Linux). A first install opens ShellBot when it is done.

**What may need you** (each is announced before it happens):

- **macOS without Homebrew:** press **Enter** when Homebrew asks, then type your **login password** (nothing shows while you type). Your account must be an administrator.
- **macOS, if the Command Line Tools still are not there:** a macOS window asks to install them: click **Install**, then **Agree**. The installer waits and continues by itself.
- **Linux:** `sudo` asks for your password once, for the system packages.
- **At the end, optional:** "Also install Claude Code? / Codex?" (`y` or Enter to skip). If you say yes, the next step is logging in the first time you open that tab.

**How long:** Linux about 1½–4 minutes from a bare system (most of it the GTK/WebKit packages; a desktop already has many of them). Estimates, not yet timed on a clean machine: a Mac that already has Homebrew 1–3 minutes; a brand-new Mac about 10–20 minutes, most of it Apple's Command Line Tools download. Running the line again updates ShellBot and skips what is already there. `curl … | SHELLFRAME_DRY_RUN=1 bash` only prints what it would install.

### Windows

```powershell
irm https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.ps1 | iex
```

Run in **PowerShell**. When missing, it installs Git, Python 3.12 (for your account only) and the WebView2 runtime, with `winget`; where winget is not available (Windows Sandbox, LTSC, Server) it downloads the same official installers directly. Then ShellBot, its Python packages, the `shellframe` / `sfctl` commands and a **ShellBot** desktop shortcut, and it opens ShellBot.

**What may need you:** Windows may ask *"Do you want to allow this app to make changes to your device?"* while Git or WebView2 installs: click **Yes**. At the end, optional: Claude Code / Codex. About 3–8 minutes on a new PC (an estimate, not yet timed).

### Requirements

The installers above take care of these:

- **Python 3.10+** (3.12 is what the installers install and test against)
- **tmux** — for session persistence (macOS / Linux; Windows uses soft persistence)
- **pywebview** + **pyte** — auto-installed via `requirements.txt`; on Linux pywebview draws with the distribution's GTK + WebKit2GTK
- **pywinpty** (Windows only) — auto-installed, provides ConPTY for TUI apps
- AI CLIs (Claude Code, Codex, …) are optional and installed separately; the installer offers Claude Code and Codex, and ShellBot's AI accounts panel offers the rest

## Usage

### Launch

```bash
shellframe            # GUI with session picker
# Or on Mac — Spotlight/Launchpad search "ShellFrame"
```

### Keyboard shortcuts

| Action | macOS | Windows |
|---|---|---|
| New tab | `Cmd+T` | `Ctrl+T` / `Ctrl+Shift+T` |
| Close tab (asks to confirm) | `Cmd+W` | `Ctrl+W` / `Ctrl+Shift+W` |
| Next / prev tab | `Ctrl+Tab` / `Ctrl+Shift+Tab`, `Cmd+]` / `Cmd+[` | `Ctrl+Tab` / `Ctrl+Shift+Tab`, `Ctrl+PgDn` / `Ctrl+PgUp` |
| Paste image/file | `Cmd+V` | `Ctrl+V` |
| Settings | `Cmd+,` | `Ctrl+,` |
| Copy selection | `Cmd+C` | `Ctrl+C` (only with a selection — otherwise it interrupts, as in any terminal) |
| Open file path in default app | `Cmd+Click` / `Ctrl+Click` | `Ctrl+Click` |
| Copy / paste | Right-click: copies a selection; with none, a menu whose Paste you pick | Same |
| Clear input line (plain terminal) | `Esc` | `Esc` |
| Rename session | Double-click tab | Double-click tab |

Bare `Ctrl` chords that terminals rely on are not hijacked: on macOS app shortcuts live exclusively on `Cmd` (`Ctrl+W` stays delete-word, `Ctrl+T` transpose), and `Ctrl+C` is never an app shortcut — on Windows it copies only when text is selected. Closing a tab from the keyboard always shows a confirmation, so a mistyped chord can't kill a running session.

### Idle Tab Cleanup

Open Settings → Advanced → Idle tab cleanup to control ShellFrame's automatic
AI tab cleanup.

- **Idle after** controls how long an AI tab can sit without user input before
  ShellFrame asks it for a short summary.
- **Summary wait** controls how long ShellFrame waits after asking for that
  summary before closing the tab.

The same values live in `~/.config/shellframe/config.json`:

```json
"idle_reaper": {
  "enabled": true,
  "idle_sec": 1800,
  "summary_grace_sec": 120
}
```

For example, change `idle_sec` from `1800` to `10800` for 3 hours.

### Master / Worker Delegation

ShellFrame can keep one user-facing primary-bot tab and delegate real work to
configured worker roles without hard-routing incoming messages.

```bash
sfctl roster
sfctl delegate 信件 "草擬明天的會議通知"
sfctl delegate 寫程式 "修設定畫面的排版"
sfctl delegate 研究 "整理這週的待辦"
sfctl peek s6 --lines 80
```

Roles live in `~/.config/shellframe/config.json` under `agent_roster`. The
delegate command creates or reuses the role's labeled tab, sends a wrapper
prompt with that role's responsibility, and returns the sid for polling.

Finished worker tabs are kept by default so the master can follow up in the
same context. Do not close a worker just because its task is done; let idle tab
cleanup summarize and remove unused workers later, unless the user explicitly
asks to close it or the tab is broken/noisy.

Workers should return user-ready drafts, reports, lookup results, or operation
conclusions immediately in a ready-to-forward form. The master can pass those
results back to the user while other delegated work continues.

Workers should search from known project paths. Avoid broad scans of `/Users`,
`~/Library`, `~/Library/Mobile Documents`, Mail, Messages, Photos, or other
macOS protected data folders because they can trigger privacy prompts for the
ShellFrame Python process.

### Telegram Bridge

1. Open Settings → Telegram Bridge
2. Paste your bot token, set allowed user IDs
3. Click Connect

TG commands:
| Command | Action |
|---|---|
| `/list` | List all sessions with last response preview |
| `/1` `/2` `/3`... | Switch to session N |
| `/new` | Create new session (shows preset picker) |
| `/close` | Close current session |
| `/pause` / `/resume` | Pause/resume bridge |
| `/reload` | Hot-reload bridge code |
| `/restart` | Full app restart (sessions preserved) |
| `/update` | Check for updates |
| `/update_now` | Pull + restart if needed |
| `/status` | Show bridge status |

Voice messages are transcribed via configurable STT providers (Settings → Telegram Bridge → STT).

### STT (Voice Transcription)

Supports a pluggable provider chain:
- **Local**: whisper.cpp via `whisper-cli` (install from Settings)
- **Remote**: any whisper-compatible HTTP server (configure in Settings)
- **Plugin**: custom Python at `~/.config/shellframe/stt_plugin.py`

Backend modes: `auto` (plugin → local → remote) / `local` / `remote` / `plugin` / `off`.

## Architecture

```
shellframe/
├── main.py                 # Python: multi-session PTY + pywebview + tmux + bridge API
├── bridge_telegram.py      # TG bot: multi-session routing, STT, menu prompts
├── bridge_base.py          # Base class for bridges
├── web/index.html          # Frontend: xterm.js + tabs + sidebar + modals + i18n
├── sfctl.py                # CLI remote control (file-based IPC)
├── filters.json            # Dynamic output filter rules for TG bridge
├── ShellFrame.app/         # macOS .app bundle template (installed as ShellBot.app)
├── install.sh              # macOS/Linux installer
├── install.ps1             # Windows installer
├── requirements.txt        # Python: pywebview, pyte, pywinpty (Windows)
├── version.json            # Version tracking for auto-update
├── CHANGELOG.md            # Release history (bilingual)
├── WINDOWS.md              # Windows-specific docs
└── .github/
    └── REVIEW_WORKFLOW.md  # PR/issue triage playbook
```

### Tech stack

| Component | Technology |
|---|---|
| GUI window | pywebview (native OS WebView — not Electron) |
| Terminal | xterm.js 5.5 + fit/web-links/unicode11 addons |
| PTY | `pty.fork()` + tmux (Unix) / pywinpty ConPTY (Windows) |
| TG bridge | urllib (stdlib, zero external deps) + pyte virtual terminal |
| STT | whisper.cpp (local) / HTTP providers (remote) / plugin file |
| Config | JSON (`~/.config/shellframe/config.json`) |
| IPC | File-based (`sfctl`) for in-session remote control |

### Versioning

Format: `MAJOR.MINOR.PATCH` (e.g. `0.13.0`)

| Bump | When | Example |
|---|---|---|
| **MINOR** (`0.X.0`) | New feature, new Settings UI section, new bridge capability, architectural change | 0.12 → 0.13 |
| **PATCH** (`0.0.X`) | Bug fix, copy/style tweak, existing feature refinement | 0.13.0 → 0.13.1 |

- Always bump `version.json` **and** add a CHANGELOG entry (bilingual EN + ZH-TW).
- Multiple patches within one session can share a single version bump.
- MAJOR stays at `0` until a stable public release.

### Session persistence

**macOS/Linux**: Every PTY runs inside a tmux session (`sf_s1`, `sf_s2`...). Close ShellFrame → tmux sessions survive. Next launch → automatic reattach with full scrollback.

**Windows**: No tmux. ShellFrame uses "soft persistence" — saves the session list to config, recreates fresh PTYs on next launch. Same tabs and labels, but scrollback is lost. See [WINDOWS.md](WINDOWS.md).

## File locations

| Purpose | macOS/Linux | Windows |
|---|---|---|
| Source + venv | `~/.local/apps/shellframe` | `%USERPROFILE%\.local\apps\shellframe` |
| Config | `~/.config/shellframe/config.json` | `%USERPROFILE%\.config\shellframe\config.json` |
| STT plugin | `~/.config/shellframe/stt_plugin.py` | same |
| Whisper model | `~/.local/share/shellframe/whisper-models/` | same |
| Temp (logs, IPC) | `/tmp/shellframe_*.log` | `%TEMP%\shellframe_*.log` |
| TG offset | `~/.config/shellframe/tg_offset.json` | same |

## Update

ShellFrame checks for updates on startup. Manual:

```bash
cd ~/.local/apps/shellframe && git pull
```

Or from Telegram: `/update_now`

## Contributing

See [.github/REVIEW_WORKFLOW.md](.github/REVIEW_WORKFLOW.md) for the PR/issue review process.

## Author

**Howard Wu** ([@h2ocloud](https://github.com/h2ocloud))

## License

[MIT](LICENSE)
