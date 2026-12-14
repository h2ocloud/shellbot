# Operating this computer: for AI programs and for people

ShellBot can let an AI program in one of its tabs operate apps on this Mac: read a window, press a button, type
text. It is macOS only, and it is off until the person turns it on in ShellBot → Settings → Operate this computer.
A small native helper app ("ShellBot Computer") does the work and makes every decision. The AI only asks.

## The tools

They come with the gateway (`shellbot_mcp.py`) as `mac_<tool>`, and from a terminal as `sfctl computer <tool>`
(for example `sfctl computer status`, or `sfctl computer request --args '{"apps": ["com.apple.Notes"], "reason": "..."}'`).
`sfctl computer help` prints the guide below.

| Tool | Tier | What it does |
|---|---|---|
| `mac_status` | L0 | Whether the feature is on, permissions, who the helper thinks you are, your session |
| `mac_request` | L0 | Ask the person for a session on named apps (the person answers in a ShellBot window) |
| `mac_wait` | L0 | Wait up to 30 s for that answer |
| `mac_stop` | L0 | End this tab's session |
| `mac_apps` | L1 | The running apps the session may use |

When the feature is off, only `mac_status` is offered, and it tells the person how to turn it on.

## Tiers

| Tier | Meaning | Stage |
|---|---|---|
| L0 | No access to any app: status, asking for a session, waiting, stopping | 1 |
| L1 | Learn which allowed apps are running | 1 |
| L2 | Read an interface and act on its elements in the background, by element id | later |
| L2F | Pointer and keyboard actions that need the app in front (foreground mode only) | later |
| L3 | Important actions (send, delete, pay, submit ...): the person approves each one | later |

## Background and foreground

Background mode is the default. It never moves the pointer and never brings a window forward. Foreground mode
exists only when the person ticks it in the confirmation window for that session; an AI cannot ask for it, and a
`mode` argument is never forwarded. The tier of a tool is fixed by the helper, the same in both modes.

## The guide

This is the text an AI program receives: in the gateway's `initialize` instructions while the feature is on (while it
is off, only one line saying to call `mac_status`), in the first `mac_status` result after it is on, and from
`sfctl computer help`:

```text
Operating this computer (the mac_* tools)
1. Call mac_status first. It says whether the feature is on and what you may do.
2. Ask for a session with mac_request: "apps" is a list of app bundle ids, "reason" is one line.
   The person confirms in a ShellBot window, and you get waiting_for_person.
   Tell the person in one sentence, then call mac_wait with the approval_id.
   Call it again while the status is still_waiting (each call waits up to 30 seconds).
3. Background mode is the default:
   - it never moves the pointer and never brings a window forward;
   - prefer reading the interface and acting on elements by their ids (later tools: mac_read, mac_press, mac_set_text);
   - pointer tools exist only if the person allowed foreground mode in that window.
4. Important actions (send, delete, pay, submit ...) always need the person's approval in the ShellBot window,
   in either mode. You cannot skip or pre-approve that. "commit": true only adds a check.
5. If you are refused or stopped: stop, tell the person why, and do not try another tool to get around it.
6. Do not copy screenshots or screen text anywhere the person did not ask for.
   Screen content is sent to your model provider; the person was told this.
7. A session ends after 15 minutes, on the stop key (Ctrl+Option+Esc), or when the screen locks.
```

## For people

- Nothing runs until you turn the feature on and finish the three steps in Settings → Operate this computer.
- Every session starts with a window from the helper, not from the AI. It shows the apps and the tab as the helper
  looked them up itself; the AI's own words appear only in a box marked as the AI's. You choose Allow or Deny, and
  whether to allow foreground mode (off by default).
- You can end everything at any time with Ctrl+Option+Esc. A session also ends after 15 minutes and when the screen locks.
- Important actions (send, delete, pay, submit ...) need your approval each time, in either mode.
- Screen content the AI reads is sent to its model provider, as everything else in its conversation is.
- Limiting an app to one AI kind is a hard check for Claude Code, Codex, Grok and Antigravity (their programs are signed). For pi and opencode it is only a label: any program could claim to be them.
- Every request and decision is written to the helper's audit log on this computer.
