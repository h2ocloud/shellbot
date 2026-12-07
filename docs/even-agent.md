# Even Realities glasses endpoint

> 中文摘要：可選功能（`experimental_even_agent`，預設關閉）。讓 Even Realities 眼鏡的手機 App 經 Tailscale 對這台電腦上
> **你開放的 bot** 說話：眼鏡上的話以「（眼鏡）」開頭打進那個 bot **自己正在跑的分頁**，回覆縮短後顯示在眼鏡上，所以可以用語音
> 交辦工作、切換 bot 和同一個 bot 的不同分頁。做不完的事先回「已交給 X」，之後問「有什麼新消息」。開關底下的面板可以直接複製
> 要填的網址（Tailscale 位址／名稱、區網位址／名稱），新增、複製、重新產生、刪除 token，並編輯每條連線可以叫哪些 bot；
> 想在同一個 Wi-Fi 上直接連，打開面板裡的「也在區網上接收」（區網是不加密的 HTTP，只在信任的網路上開）。`sfctl even` 是同樣事情的終端機版。
> `--mode readonly` 則是只讀的 headless Claude（寄不了信、改不了檔）。電腦睡眠時手機連不到。

The Even Realities app can talk to a "Custom Agent": an HTTP endpoint that speaks the OpenAI chat format. ShellBot
can run that endpoint on this computer. What you say through the glasses is typed into one of your bots' own tabs,
and the answer is shown on the glasses.

It is off by default. It listens on this computer's Tailscale address, and also on its private LAN addresses only when you
turn the LAN switch on (see Networking).

## Two modes, and what protects you

| | `live` (default) | `readonly` |
|---|---|---|
| Where the words go | the allowed bot's running tab, as your own typing | a new headless Claude per request |
| Can it act (send mail, edit files, run commands, hand work to another bot)? | **yes**, as much as that tab can: if your bots' tabs run with permissions bypassed (common), the glasses can make them act as freely as you can | no: only Read, Grep, Glob, WebSearch in an empty folder |
| Protected by | the token, the bind (Tailscale, plus the LAN only when you turn that on), the connection's allow list, the 「（眼鏡）」 mark | the same, plus the flags below |

Live mode is for handing out work by voice, so treat the token like a key to every bot on the allow list. There is no
confirmation step. What the endpoint does enforce: only the bots (or `tab:<sid>` entries) on the connection's allow
list are reachable; every line starts with 「（眼鏡）」 so glasses text can never run as a CLI slash command; control
characters (including ESC, so a pasted end-of-paste sequence cannot escape) are removed; replies are cut to about 300
characters; the endpoint only ever sends the app three commands built in code (open tabs, type into one allowed tab,
read that tab's conversation) and wakes a sleeping bot with the phone's wake command.

## What you need

- Tailscale on this computer **and** on the phone that runs the Even app, signed in to the same tailnet, with the
  phone's VPN switched on (the phone reaches this computer from mobile data too). Tailscale is required even when you also
  use the LAN switch: the endpoint listens only while this computer has a Tailscale address.
- ShellBot running on this computer, with Bots on (`experimental_bots`) for waking a sleeping bot.
- For `readonly` connections: Claude Code signed in on this computer.
- The computer awake: when it sleeps, the phone cannot reach it and the glasses get no answer.

## Set it up

1. Settings → Advanced → turn on **Even Realities glasses endpoint**. The app now keeps `even_agent.py serve`
   running (restarted if it dies, stopped when you turn the switch off or quit). A panel opens under the switch.
2. In the panel:
   - **Status**: "running, listening on Tailscale (and the local network)" or "not running" with the reason (switch off,
     no Tailscale address, cannot bind the port), and the port.
   - **URLs for the glasses app**: one row per address the glasses' app can use, each with the full URL, a Copy button and a
     chip (Ready / Local network receiving is off / Endpoint not running): this computer's Tailscale address and its
     MagicDNS name (when Tailscale has one), every private LAN address on an interface that is up (10.x, 172.16-31.x,
     192.168.x; never a public, CGNAT, loopback or link-local address), and `<LocalHostName>.local` on a Mac. Tailscale URLs need the Tailscale
     app on the iPhone, signed in to the same tailnet with its VPN on; LAN URLs need the same Wi-Fi; the computer must not be asleep.
   - **Also listen on the local network**: off by default (see Networking and its warning).
   - **Connections**: one row each (name, live or read-only, the bots it may call, last used) with **Copy token**
     (straight to the clipboard; the page never sees it), **Regenerate token** (asks first: the old token stops working and
     the glasses need the new one pasted), **Bots it may call** (checkboxes of this computer's own bots, at least one) and
     **Delete** (asks first; also removes the Keychain item). **Add a connection**: a name, live (default) or
     read-only (one bot), the bots; the token is copied when it is made. If the computer has no clipboard tool, the panel says
     so and does nothing else; a token is never shown in the page. A running endpoint accepts a new or regenerated token and
     rejects a deleted or replaced one at once, with no restart.
   - **How to fill in the glasses app** (collapsed): the three fields below.
3. The same, in a terminal on this computer (`sfctl even` needs a real terminal for `token`):

   ```
   sfctl even add --name "Office Mac" --allow "Bot A,Bot B"     # the first bot is where the glasses start
   sfctl even token "Office Mac"                                  # copies the token to the clipboard
   sfctl even status                                              # shows the URL the endpoint listens on
   sfctl even allow "Office Mac" "Bot A,Bot C"                    # change the list later
   ```

   An allow entry is a local bot's name or label (case does not matter), or `tab:<sid>` for one open tab (a tab entry
   made in a terminal is kept when the panel edits the bots). A name cannot be one the Even app reserves (Even Agent,
   Even AI, Muse, Grok Bot, Hark Pro, Dot) or one already used. For a read-only connection:
   `sfctl even add --name N --target BOT --mode readonly`.
4. In the Even app add a Custom Agent with:
   - **Name:** the name you chose
   - **URL:** one of the URLs from the panel, `http://<host>:18790/v1/chat/completions` (no trailing slash)
   - **Token:** paste from the clipboard

   Saving makes the app call `GET /v1/models` on the same address; both routes need the token.

Each connection has its own token, allow list and current bot. `sfctl even list` shows them (never a token);
`remove` deletes the connection, its token and its working folder; `token [--show]` works only in a real terminal (it
refuses when its input or output is a pipe), so an AI running a command for you cannot get it from `sfctl`.

## Talking to it (live mode)

Anything that is not a command below goes to the current bot's tab, marked 「（眼鏡）」, with a short instruction to end
with a plain conclusion of about 200 characters (`even_agent.live_prompt` replaces that text).

| Say | What happens |
|---|---|
| 切到 X / 切換到 X (also 找 X, 叫 X) | X becomes the current bot (a name is matched by prefix or part of it; two matches: 「你是說 A 還是 B？」; not on the list: 「眼鏡不能叫 X。」) |
| 有哪些 bot / bot 列表 | the allowed bots, numbered, awake / busy / asleep |
| 現在是誰 | the current bot (and pinned tab) |
| 有哪些分頁 | the current bot's open tabs with their position and title |
| 切到第 N 個分頁 / 切到分頁 N | pin that tab (N is its position in ShellBot's tab bar; it must belong to an allowed bot) |
| 回到 X 的主分頁 | clear the pin |
| 有什麼新消息 / 進度 / X 好了嗎 | the results of work handed over earlier |
| 新對話 | explained only: the glasses do not clear a bot's conversation |

A bot with several tabs gets its line in the tab ShellBot itself calls the bot's own (its binding, else the tab titled with its name); say
「有哪些分頁」 and 「切到第 N 個分頁」 to talk to another one, 「回到 X 的主分頁」 to go back.

A sleeping bot is woken with the phone's wake command, and the reply is 「已叫醒 X，等它開好（大約半分鐘）再說一次」: nothing is
typed into a tab that has only just opened (a starting CLI would take the line as the answer to its startup dialog), so say it
again after about half a minute. If the tab turns out to have been awake, the line goes in as usual.

If the tab finishes within `even_agent.live_wait_s` (20 s) the answer comes back at once. Otherwise the reply is
「已交給 X，正在做」 and the item is kept (in `connections.json`, up to 20, surviving restarts) until 「有什麼新消息」
fetches it. The answer is read from the tab's transcript (the newest 400 turns): the part from our tagged line up to the next
line anyone typed, ending with plain text and not with a tool call (text before a tool call is a progress note, not the
answer). If the next glasses line joined the same turn, both get the same final text, marked 「（和下一句一起回）」; a line
typed at the computer or sent from Telegram after ours is never taken for our answer. A line that never shows up in the
transcript is reported 「做完了，內容太長或太久，請在電腦上看」 and dropped, except while the tab is still working: a working tab
takes the line when its turn reaches it, so the item shows 「還在做」 and is kept, past the first 5 minutes too, so a later
「有什麼新消息」 still follows it. It is kept for at most 2 hours; after that it too is reported 「做完了，內容太長或太久，請在電腦上看」
and dropped.

A line the app queues instead of typing in (the app says why) is answered with the reason: an unsent draft in the input box,
a decision waiting on you, a Telegram message in flight, or 「現在不能接」. 「有什麼新消息」 shows 「還在排隊（原因）」; the app
gives a queued send up after 30 minutes, so after 31 the item becomes 「等太久沒送進去，請再說一次」 and is dropped. A tab that is
only busy working does not queue the line: it is typed in as your own typing would be.

## Read-only mode

Each request starts one new headless Claude with this exact command line:

```
claude -p --restricted --strict-mcp-config --tools Read,Grep,Glob,WebSearch --disable-slash-commands \
       --permission-mode default --model <model> --output-format stream-json --verbose \
       --append-system-prompt <style and read-only rules and the bot's name and job> [--resume <session>]
```

- `--restricted` ignores every settings file (your hooks and bypass defaults do not apply), removes the tools that
  run commands and fetch pages, and keeps file tools inside the connection's own empty working folder.
- The first event of the stream is checked before anything else is accepted: the tool list must be a subset of the
  four, there must be no MCP server, and the permission mode must be `default`. Otherwise the process is killed and the
  glasses show a refusal.
- The process gets only a small environment and the prompt arrives on stdin. It reads nothing of the bot's folder or
  memory; only its name and job line are the persona. The conversation survives restarts (`--resume`);
  「新對話」 starts a fresh one.

The model defaults to Sonnet (`even_agent.model` in `config.json`; any name containing `opus` is ignored), the timeout
is 90 s (`even_agent.timeout_s`), the port 18790 (`even_agent.port`), the reply style can be replaced with
`even_agent.style_prompt`. Every failure still answers with a short Chinese line so the glasses show something.

## Where things are

`~/.config/shellframe/even_agent/` (override with `--state-dir` or `SHELLFRAME_EVEN_STATE_DIR`):

| File | What |
|---|---|
| `connections.json` | id, name, mode, allow list, current bot, pending results, the token's **sha256** (mode 0600); never the token. A readonly connection also keeps its target and Claude session id |
| `conns/<id>/workspace/` | the working folder of a readonly connection's Claude |
| `even_agent.log` | time, connection id, route, status, latency, text lengths; never a header, a token or any text. Rotated at 1 MB |
| `even_agent.pid`, `even_agent.addr` | the running process and its address |

On macOS the token itself is in the Keychain (service `ShellFrame Even Agent`, account = connection id), written
through `security -i` so it never appears in a process list. Elsewhere it is `tokens/<id>` (0600; Windows: your user
only). `SHELLFRAME_EVEN_TOKEN_BACKEND=file` forces the file backend.

## Tailscale first

The glasses' app reaches this computer through Tailscale, so the panel starts with a guide for it (the top of the panel,
under the switch). It reads `tailscale status --json` (3 s timeout; only the state and whether MagicDNS is on are kept, never
the tailnet name, account or peers) and shows one of: not installed, installed but not connected, needs sign-in, running.

- **Not running:** a three-step checklist, the current step highlighted. 1. Install Tailscale on this computer (Open the
  download page). 2. Sign in and connect (Open Tailscale; sign in with the account you will also use on the iPhone).
  3. Install Tailscale on the iPhone from the App Store, sign in to the same account and turn its VPN on (Open the App Store
  page; a QR code of the link is drawn with the QR library the app page already loads for pairing, and left out if that is
  missing). **Check again** re-reads the state at once.
- **Running:** the guide folds into one line (「Tailscale 已連上 ✓」) with the iPhone reminder; click it to open the steps again.
  The Tailscale IP row appears. The Tailscale-name row needs MagicDNS: when it is off, a hint says so and its button opens the
  admin DNS page (`https://login.tailscale.com/admin/dns`).

The buttons call `even_panel_open(id)` with one of `download`, `ios`, `admin_dns`, `app`. The URLs and the launch action
(`open -a Tailscale` on macOS; the installed app on Windows, untested) are fixed in `even_panel.py`; a page cannot pass a URL.
Like the other panel methods it is not reachable from `sfctl`, the command-file RPC, the local HTTP API, Frame Link or any
phone or office list. If the CLI does not answer (the Mac App Store build has none) but a Tailscale address is up, the state
is taken as running.

## Networking

By default the endpoint binds only the Tailscale IPv4 address (`tailscale ip -4`, else the interface list,
100.64.0.0/10), never the all-interfaces address, a LAN address or loopback. If Tailscale is not up yet (right after boot)
it retries every 10 s. From the LAN address of the same computer the port is refused.

**The LAN switch** (`even_agent.lan` in `config.json`, off by default; the panel's 「也在區網上接收」) adds a listener on each
private LAN IPv4 address of this computer (10/8, 172.16/12, 192.168/16) on an interface that is up, each bound to that
specific address (never `0.0.0.0` or `::`; never a public, link-local or CGNAT address other than Tailscale's own). Turning it on asks first, because the local network is **plain HTTP: anyone on the same Wi-Fi can see what
you say and your token**; turn it on only on a network you trust. It takes effect within about five seconds, with no restart:
the endpoint reads its settings every five seconds, and re-checks the addresses every minute (so a Wi-Fi that changes network
is followed) or at once when the switch changes. Tailscale stays required: with no Tailscale address nothing is listened on.
A LAN address is listened on only while the Tailscale address is: if the Tailscale bind fails, or Tailscale goes away, the LAN
listeners close too and everything is retried. A LAN address that cannot be bound is skipped and retried; it does not take the
other listeners down. The address file (`even_agent.addr`) always lists the Tailscale address first, then the LAN ones, and
`sfctl even status` shows that first address.

The panel's own methods are `js_api` methods of the app's window only: they are not in `sfctl`, the command-file RPC, the
local HTTP API, Frame Link or any phone or office allow list, and their log lines carry a connection id and an outcome only
(no token, URL or address). The clipboard step uses `pbcopy` (macOS), `wl-copy` / `xclip` (Linux) or `clip` (Windows); the
Windows path is untested.

A computer that is not the one with the bots (a second Mac, say) runs its own endpoint with its own connections and
tokens; the two never talk to each other, and this one reaches only this computer's bots.
