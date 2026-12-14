# Operating this computer: for AI programs and for people

ShellBot can let an AI program in one of its tabs operate apps on this Mac: read a window, press a button, type
text. It is macOS only, and it is off until the person turns it on in ShellBot → Settings → Advanced → Operate this
computer. A small native helper app ("ShellBot Computer") does the work and makes every decision. The AI only asks.

## Turning it on (for people)

Settings → Advanced has a switch 「操作這台電腦（實驗性）」 / "Operate this computer (experimental)". Turning it on
shows the section with its own switch for AI tabs (`settings.computer_use.enabled`, off by default; the feature is on only
while both switches are on, so turning the experimental one off turns it off) and three steps,
each with a live status line:

1. **The helper is installed.** The page looks for `build/computer/ShellBot Computer.app`. If it is not there it shows the
   developer command `scripts/build_computer_helper.sh build/computer`; a signed build comes later. The page never runs
   the build.
2. **Permissions for 「ShellBot Computer」** (not for ShellBot, and not for tmux). Two buttons open the System Settings
   panes for Accessibility and Screen Recording. The status lines come from the helper's own `status`. Opening a pane
   asks for nothing: ShellBot never calls the prompting permission functions. If the helper is not running the page says
   「未啟動（第一次有 AI 用到時會自動開）」 and does not start it; the helper starts the first time an AI tab uses a tool.
3. **Try it.** Ask an AI tab: 「用 mac_status 看看操作電腦的狀態」.

The helper's status is read once when the section is shown, on 「重新檢查」 and when the window gets focus again
(after System Settings), with a 2 second limit, on a worker thread. There is no timer.

**The switch is a convenience, not a boundary.** An AI in a tab can edit `config.json`, so the switch cannot keep it
out. Every real decision is in the helper and needs the person's click in a ShellBot Computer window.

What the page tells the person, in plain words:

- Once you allow an app, its screen and interface text are sent to the AI in that tab, and so to its provider
  (Anthropic, OpenAI, xAI ...).
- Every important action (send, delete, pay ...) asks you in a ShellBot Computer window. You cannot turn that off.
- Limiting an app to one AI is a hard check for Claude Code, Codex, Grok and Antigravity. For pi and opencode it is
  only a label.
- Two known gaps until ShellBot is signed with a Team ID: a fake app with ShellBot's identifier, or an edited install,
  could pass the tab check.
- The tab check stops mistakes and casual misuse. A program on the same account that attacks on purpose can still use
  the known gaps above, and an AI that was misled into following attack steps counts as one: it runs as the same account
  too. The real last line is the person's own click in the ShellBot Computer window, every time. A cover that is removed
  after the person read the window but before the click is not caught either.

## The tools

They come with the gateway (`shellbot_mcp.py`) as `mac_<tool>`, and from a terminal as `sfctl computer <tool>`
(for example `sfctl computer status`, or `sfctl computer request --args '{"apps": ["com.apple.Notes"], "reason": "..."}'`).
`sfctl computer help` prints the guide below.

| Tool | Tier | What it does |
|---|---|---|
| `mac_status` | L0 | Whether the feature is on, permissions, who the helper thinks you are, your session |
| `mac_request` | L0 | Ask the person for a session on named apps (the person answers in a ShellBot window) |
| `mac_wait` | L0 | Wait up to 30 s for that answer (`approval_id`) or for a hand-back (`handoff_id`) |
| `mac_ask_human` | L0 | "Please take over": ask the person to do a step (a login, a CAPTCHA, a payment) and hand the tab back |
| `mac_stop` | L0 | End this tab's session |
| `mac_apps` | L1 | The running apps the session may use |

When the feature is off, only `mac_status` is offered, and it tells the person how to turn it on.

## Asking the person to take over

`mac_ask_human` with a `reason` (at most 300 characters) needs a live session of the tab. The helper opens a window
built like the approval window: the helper's own facts (tab, AI, apps), the AI's reason in the box marked as the AI's,
and one button, 「我做完了，交還給 AI」 / "Done, hand it back to the AI". The AI gets `waiting_for_person` and a
`handoff_id`, and calls `mac_wait` with it; `mac_wait` returns `handed_back` when the person clicks.

- While it is open every action of that session is frozen, in both modes, reads included (the person is typing in those
  apps). Other tabs' sessions are not touched.
- The button takes a real mouse click only, with the same checks as Allow: the click must be a hardware event inside the
  button, and the whole window must have been uncovered for a second before the press, during it and at the release.
- Closing the window, the session running out, `mac_stop` or the stop key count as handed back. None of them starts a
  cooldown: it is not a session request and counts toward no limit.
- One hand-over at a time per tab. While it is open the tab cannot ask for a session.

## When the helper ends

The helper ends with ShellBot. At start-up it looks for the running ShellBot launcher (parent is launchd, and its running
code passes a strict check against ShellBot's identifier: the same rule as the tab check) and watches it. When the last one
exits, every session, waiting approval and hand-over ends as cancelled (no cooldown), the log gets
`helper_exit:shellbot_gone` and the helper exits. With no ShellBot running at start-up it exits at once
(`helper_exit:no_shellbot`). The next tool call from an AI starts it again. A helper with nothing to do still exits after
10 minutes. The identifier check is what the "fake app with ShellBot's identifier" gap above is about.

## Tiers

| Tier | Meaning | Stage |
|---|---|---|
| L0 | No access to any app: status, asking for a session, waiting, asking the person to take over, stopping | 1 |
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
5. If you are stuck, or a step needs the person (a login, a CAPTCHA, a payment), call mac_ask_human and wait;
   do not try to get around it. A window asks the person to take over; call mac_wait with the handoff_id until
   the status is handed_back. While the window is open you cannot read or act in that session.
6. If you are refused or stopped: stop, tell the person why, and do not try another tool to get around it.
7. Do not copy screenshots or screen text anywhere the person did not ask for.
   Screen content is sent to your model provider; the person was told this.
8. A session ends after 15 minutes, on the stop key (Ctrl+Option+Esc), or when the screen locks.
```

## For people

- Nothing runs until you turn the feature on and finish the three steps in Settings → Advanced → Operate this computer.
- Every session starts with a window from the helper, not from the AI. It shows the apps and the tab as the helper
  looked them up itself; the AI's own words appear only in a box marked as the AI's. You choose Allow or Deny, and
  whether to allow foreground mode (off by default).
- You can end everything at any time with Ctrl+Option+Esc. A session also ends after 15 minutes, when the screen locks and when ShellBot quits.
- When an AI is stuck on a step that needs you, it can open a hand-over window. Do the step, then click the button; until then it can neither read nor act.
- Important actions (send, delete, pay, submit ...) need your approval each time, in either mode.
- Screen content the AI reads is sent to its model provider, as everything else in its conversation is.
- Limiting an app to one AI kind is a hard check for Claude Code, Codex, Grok and Antigravity (their programs are signed). For pi and opencode it is only a label: any program could claim to be them.
- Every request and decision is written to the helper's audit log on this computer.
