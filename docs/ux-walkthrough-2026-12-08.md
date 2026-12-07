# UX walkthrough: guidance and connections (2026-12-08)

Branch `ux/guide-connect` (from v0.74.0 candidate `8effca9`). The flows were walked in
Playwright with the tests' stubs and demo data (zh; 1100×720, and the Settings catalogue at
640×520). The walk was cut short by the 00:15 tmux outage, so the fixes are few and the
rest is a proposal list. Screenshots (demo data) are in `qa-shots/ux-*-zh.png`.

Not covered this round: the tour in English, a connection's error → retry → disconnect
path, Esc and focus order in the wizard, the 辦公室 and 看板 intro cards, the Mac apps,
the Even panel and the Grok Bot card.

## 1. First-run tour (zh, with and without a tab)

Friction (`ux-tour-step3-of-10-zh.png`)
- 10 steps. Each card has 略過 / 上一步 / 下一步 and "3 / 10", so there is no dead end,
  but ten cards before the first real action is long.
- The ring around a small dashed toolbar button (辦公室, 看板) hugs the button's own dashed
  outline, so the two read as one shape.

Fixed: nothing this round.

Proposal: keep the 5 things a new user needs on day one (new tab, the bot list, 待你決定,
Settings → 連結, the Guide button); leave the rest to the Guide list.

## 2. Guide list (「導覽」) → 「指給我看」

Friction
- The list is long (every feature, newest first) with no search, so finding a feature
  means scrolling (`ux-guide-list-no-search-zh.png`).
- 「指給我看」 for Telegram rings the Settings nav tab, not the place to start; the card
  says "paste a bot token here" while the ring is elsewhere (`ux-guide-show-telegram-zh.png`).

Fixed: nothing in the list itself (the Telegram panel now says what to do, see 4).

Proposal: a filter box at the top of the list (title and body, zh/en/ja); point the
Telegram and LINE entries at the new steps block (`#settings-bridge-how`,
`#settings-line-how`), falling back to the tab when the bridge is connected.

## 3. Settings → 連結 (catalogue and each service's steps)

Friction
- Two blue buttons on a step with its own button: GitHub 「貼上 token」 had 「儲存 token」
  and 「我做好了」 both blue (`ux-connect-one-primary-before-zh.png`). Saving already moves
  on, so 「我做好了」 there is only a skip.
- A failed check kept 「我做好了」 as the blue button: Gmail step 1 says "Node.js 1.0.0
  太舊了", while the thing to do is 「打開頁面」 to install Node (`ux-connect-gmail-9-steps-zh.png`).
- Gmail's local-server way is 9 steps (`第 1 步，共 9 步`, same shot): the owner's
  "too many steps" complaint fits here.
- The 「看到這個就對了」 box repeats the result once it is green.

Fixed (`81b6abb`)
- On a step with its own button, 「我做好了」 is a plain button until the step's check is
  green; when a check is red and the step has a page to fix it on, 「打開頁面」 is the blue
  one. Test: `tests_connect_github_ui.py` ("one blue button on the paste step"); the
  red-check case has no test yet.
  After: `ux-connect-one-primary-zh.png`.
- Once such a step's check is green, its own button turns plain and 「我做好了」 leads
  (it was two blue buttons again). Test: `tests_connect_ui.py` ("one blue button once the
  step is done").

Proposal
- Gmail/Calendar/Drive: offer the hosted (account) way first and fold the local-server way
  under 「換方式」, the way the Grok Bot card folds 「進階」.
- Hide 「看到這個就對了」 once the check is green.

## 4. Telegram bridge setup

Friction (before: `ux-telegram-howto-before-zh.png`): a bare Bot Token field and 「連線」.
Nothing said where a token comes from, or that an empty 「使用者」 lets anyone who finds the
bot send commands to this computer.

Fixed (after: `ux-telegram-howto-zh.png`; `7456f7f`, `4eb244c`; test: `tests_settings_ui.py` 7b)
- Three numbered steps above the form, in the order the page reads them: BotFather →
  paste the token and fill 「使用者」 (or leave it empty and bind the phone right after) →
  「連線」 (Users is read when 連線 is pressed, so it has to come before). zh/en/ja.
- Connected with an empty allowlist: the steps go, a red line stays and says how to close
  it (bind the phone from the primary bot card) (`ux-telegram-open-allowlist-zh.png`). It
  follows the saved allowlist the bridge runs with (binding a phone adds to it), not the
  field, so typing in 「使用者」 without reconnecting does not hide it.
- The steps start hidden and show only once "not connected" is known, so someone already
  connected sees no flash.
- The STT status lines under it (plugin path, endpoint name, endpoint error) are now
  escaped before they go into the page (review finding 17).

Proposal: the STT block under it (JSON providers) is long and technical; fold it under
「進階」 so the Telegram panel fits one screen. A 「綁定手機」 button in the warning that
opens the primary bot's Telegram panel.

## 5. LINE

Friction (before: `ux-line-howto-before-zh.png`): the same bare form. Reply mode sat in the
fold with Forward + poll first, a mode for a company webhook that connects even with empty
fields, so following the form "succeeded" and then no message ever came in.

Fixed (after: `ux-line-howto-zh.png`; `7456f7f`, `4eb244c`; same test)
- Four steps that lead to the mode they describe: channel → paste both and your own userId
  (where to find it) → 「直連 LINE Messaging API」 and a public https URL → Webhook URL in
  LINE Developers, then 「連線 LINE」. zh/en/ja, with the control names as each page shows
  them (checked in the test for zh and ja).
- With nothing saved, Reply mode now starts on Direct (the option's default, so a picked
  Forward + poll stays picked); a saved setup keeps its mode.

Proposal: move Reply mode out of the fold as two choices ("my own LINE account" / "company
webhook") and show the steps for the chosen one; after connecting, show the Webhook URL to
paste with a copy button instead of the local address.

## 6. Entry-row intro card (Bots, feature off)

Friction: none that blocks. One blue button (打開), one plain (先不要), three bullets and
where to turn it off later. The state grid above the text is large at 1100×720.

## Commits

- `7456f7f` Telegram and LINE settings: three numbered steps above the bare form, gone once connected
- `3c527a9` Settings bridge steps: the CSS comment names no service
- `81b6abb` Connect wizard: one blue button per step
- `4eb244c` Telegram and LINE steps: in the order the form reads them, and LINE leads to Direct (review findings 1, 2, 12, 18, 19, 20)
- `aa3aa15` Connect wizard: a done step's own button steps back, so there is still one blue button
- Telegram STT status: escape the path, name and error (review finding 17) (see `git log`)

Known red, not from this branch: `tests_connect_github_ui.py` "tick boxes only for the
installed AIs" fails on `8effca9` too (WebKit labels end in a newline).
