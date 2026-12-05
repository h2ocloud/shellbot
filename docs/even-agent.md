# Even Realities glasses endpoint

> 中文摘要：可選功能（`experimental_even_agent`，預設關閉）。讓 Even Realities 眼鏡的手機 App 經 Tailscale
> 對這台電腦上的某個 bot 提問，回覆顯示在眼鏡上。每個請求只跑一個**唯讀**的 headless Claude（只有
> Read/Grep/Glob/WebSearch，沒有指令、沒有 MCP、沒有 hook），所以眼鏡通道寄不了信、改不了檔、也派不了工。
> 連線與 token 用 `sfctl even` 在你自己的終端機管理；電腦睡眠時手機連不到。

The Even Realities app can talk to a "Custom Agent": an HTTP endpoint that speaks the OpenAI chat format.
ShellBot can run that endpoint on this computer. What you say through the glasses is answered by a Claude that
carries one of your bots' names and jobs, and the answer is shown on the glasses.

It is off by default, listens only on this computer's Tailscale address, and is read-only by construction.

## What you need

- Tailscale on this computer **and** on the phone that runs the Even app, signed in to the same tailnet, with the
  phone's VPN switched on (the phone reaches this computer from mobile data too).
- Claude Code signed in on this computer (the endpoint uses the same login).
- The computer awake: when it sleeps, the phone cannot reach it and the glasses get no answer.

## Set it up

1. Settings → Advanced → turn on **Even Realities glasses endpoint**. The app now keeps `even_agent.py serve`
   running (restarted if it dies, stopped when you turn the switch off or quit).
2. In a terminal on this computer, make a connection for a bot:

   ```
   sfctl even add --name "Office Mac" --target <bot name>
   sfctl even token "Office Mac"          # copies the token to the clipboard
   sfctl even status                      # shows the URL the endpoint listens on
   ```

   A name cannot be one the Even app reserves (Even Agent, Even AI, Muse, Grok Bot, Hark Pro, Dot) or one already used.
3. In the Even app add a Custom Agent with:
   - **Name:** the name you chose
   - **URL:** `http://<this computer's Tailscale IP>:18790/v1/chat/completions` (no trailing slash; plain HTTP is
     fine for a 100.x address)
   - **Token:** paste from the clipboard

   Saving makes the app call `GET /v1/models` on the same address; both routes need the token.

Each connection has its own token, its own bot and its own conversation. The conversation survives restarts of the
endpoint and of the app. Say 「新對話」 (or `/new`) to start a fresh one. Another phone or another bot is another
`sfctl even add`.

`sfctl even` commands: `list`, `add`, `remove`, `reset`, `token [--show]`, `status`, `serve` (foreground), `stop`.
`token` works only in a real terminal (it refuses when its input or output is a pipe), so an AI running a command
for you cannot read it.

## Why it is read-only

The glasses can be driven by anyone who holds the token, and a ShellBot tab runs with permissions bypassed. So the
endpoint never writes into a tab. Each request starts one new headless Claude with this exact command line:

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
- The process gets only a small environment (no ShellBot, bridge or API variables) and the prompt arrives on stdin.
- It reads nothing of the bot's folder or memory; only its name and job line are used as the persona.

Asked to send a message, pay, publish, delete, run a command or hand work to another bot, it says the glasses channel
cannot do that. The model defaults to Sonnet (`even_agent.model` in `config.json`; any name containing `opus` is
ignored), the timeout is 90 s (`even_agent.timeout_s`), the port 18790 (`even_agent.port`) and the reply style can be
replaced with `even_agent.style_prompt`. Every failure still answers with a short Chinese line so the glasses show
something.

## Where things are

`~/.config/shellframe/even_agent/` (override with `--state-dir` or `SHELLFRAME_EVEN_STATE_DIR`):

| File | What |
|---|---|
| `connections.json` | id, name, bot, the token's **sha256** and the Claude session id (mode 0600); never the token |
| `conns/<id>/workspace/` | the working folder of that connection's Claude |
| `even_agent.log` | time, connection id, route, status, latency, prompt length; never a header, token or text. Rotated at 1 MB |
| `even_agent.pid`, `even_agent.addr` | the running process and its address |

On macOS the token itself is in the Keychain (service `ShellFrame Even Agent`, account = connection id), written
through `security -i` so it never appears in a process list. Elsewhere it is `tokens/<id>` (0600; Windows: your user
only). `SHELLFRAME_EVEN_TOKEN_BACKEND=file` forces the file backend.

## Networking

The endpoint binds only the Tailscale IPv4 address (`tailscale ip -4`, else the interface list, 100.64.0.0/10), never
`0.0.0.0`, a LAN address or loopback. If Tailscale is not up yet (right after boot) it retries every 10 s; it checks
the address every minute and rebinds if it changed. From the LAN address of the same computer the port is refused.

A computer that is not the one with the bots (a second Mac, say) runs its own endpoint with its own connections and
tokens; the two never talk to each other, and this one reaches only this computer's bots.
