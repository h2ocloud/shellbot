# Strip comments run

mode: check

| type | files | changed | comments | comment lines | bytes | kept | skipped |
|---|---|---|---|---|---|---|---|
| css | 20 | 20 | 156 | 205 | 15565 | 14 | 0 |
| html | 2 | 2 | 1978 | 2098 | 173676 | 74 | 0 |
| js | 40 | 40 | 1278 | 1542 | 139190 | 68 | 0 |
| py | 152 | 131 | 3939 | 3939 | 316910 | 261 | 0 |

## Files

| file | comment lines | bytes |
|---|---|---|
| _connectors_fake.py | 4 | 278 |
| _connectors_homes_fake.py | 1 | 94 |
| _mcp_fake_upstream.py | 2 | 109 |
| _paste_shapes.py | 1 | 103 |
| _plaud_fake.py | 1 | 81 |
| _remote_fake.py | 4 | 225 |
| a2a_host.py | 14 | 927 |
| a2a_ssh.py | 1 | 115 |
| account_manager.py | 18 | 1537 |
| agent_cursor.py | 1 | 99 |
| agent_detail.py | 5 | 468 |
| agent_grok.py | 24 | 2781 |
| agent_group.py | 1 | 62 |
| agent_link.py | 64 | 4872 |
| agent_model.py | 32 | 2688 |
| agent_pi.py | 9 | 881 |
| agent_route.py | 2 | 189 |
| ai_skill.py | 3 | 274 |
| api_accounts.py | 56 | 4504 |
| api_bot_memory.py | 5 | 567 |
| api_bots.py | 70 | 5691 |
| api_bridges.py | 14 | 885 |
| api_chat.py | 19 | 1571 |
| api_connect.py | 13 | 1295 |
| api_deliverables.py | 12 | 1392 |
| api_desktop.py | 22 | 1416 |
| api_even.py | 1 | 74 |
| api_extensions.py | 1 | 69 |
| api_grok.py | 1 | 64 |
| api_history.py | 272 | 20926 |
| api_link.py | 1 | 174 |
| api_mentions.py | 3 | 228 |
| api_office.py | 7 | 695 |
| api_office_objects.py | 1 | 83 |
| api_ops.py | 2 | 111 |
| api_push.py | 8 | 839 |
| api_remote.py | 166 | 14073 |
| api_schedules.py | 7 | 554 |
| api_status.py | 95 | 8002 |
| api_tab_model.py | 10 | 922 |
| api_tasks.py | 31 | 3192 |
| api_tmux.py | 5 | 417 |
| api_update.py | 56 | 4350 |
| api_voice.py | 13 | 900 |
| app_bundle.py | 7 | 513 |
| board_card.py | 8 | 790 |
| board_table.py | 6 | 410 |
| bot_memory.py | 26 | 2400 |
| bot_names.py | 2 | 100 |
| bot_skills.py | 3 | 180 |
| bots.py | 47 | 4584 |
| bridge_base.py | 1 | 61 |
| bridge_delivery.py | 10 | 684 |
| bridge_home.py | 34 | 2707 |
| bridge_line.py | 9 | 718 |
| bridge_menu.py | 7 | 500 |
| bridge_queue.py | 5 | 351 |
| bridge_telegram.py | 1219 | 91843 |
| chat_images.py | 17 | 1609 |
| cli_install.py | 3 | 266 |
| connect_tabs.py | 1 | 114 |
| connectors/adapter.py | 7 | 560 |
| connectors/cli_files.py | 3 | 250 |
| connectors/clis.py | 15 | 1382 |
| connectors/detect.py | 9 | 967 |
| connectors/engine.py | 28 | 3208 |
| connectors/health.py | 2 | 182 |
| connectors/problems.py | 8 | 422 |
| connectors/registry.py | 11 | 1246 |
| connectors/remote_mcp.py | 10 | 1292 |
| connectors/services/_apple_events.py | 2 | 154 |
| connectors/services/_claude_connector.py | 1 | 50 |
| connectors/services/_local_mcp.py | 2 | 157 |
| connectors/services/_tab_test.py | 12 | 1140 |
| connectors/services/figma.py | 1 | 63 |
| connectors/services/github.py | 2 | 110 |
| connectors/services/gmail.py | 32 | 2755 |
| connectors/services/plaud.py | 11 | 923 |
| deliv_judge.py | 4 | 343 |
| desktop_notify.py | 2 | 168 |
| even_cli.py | 2 | 137 |
| even_panel.py | 8 | 1008 |
| even_supervisor.py | 2 | 122 |
| grok_link.py | 11 | 978 |
| host_lookup.py | 2 | 147 |
| js_guard.py | 2 | 152 |
| launch_cmd.py | 13 | 772 |
| link_bots.py | 19 | 1342 |
| link_office.py | 15 | 1482 |
| link_ops.py | 5 | 559 |
| link_presets.py | 2 | 146 |
| link_records.py | 2 | 116 |
| link_relay.py | 3 | 295 |
| link_usage.py | 4 | 347 |
| main.py | 630 | 48585 |
| office_bookshelf.py | 7 | 537 |
| office_deliverables.py | 17 | 1495 |
| office_helpers.py | 2 | 141 |
| office_objects.py | 21 | 2027 |
| office_ops.py | 39 | 2712 |
| office_personnel.py | 2 | 150 |
| office_places.py | 1 | 86 |
| office_sky.py | 15 | 2053 |
| ops_rules.py | 12 | 790 |
| ops_sampler.py | 29 | 2211 |
| output_pump.py | 30 | 2867 |
| plugin_sdk.py | 8 | 454 |
| relay_server.py | 7 | 451 |
| sched_view.py | 12 | 1533 |
| scripts/bump_version.py | 3 | 83 |
| scripts/cjk_scan.py | 2 | 155 |
| sf_agent_hook.py | 11 | 699 |
| sf_config.py | 2 | 110 |
| sf_lang.py | 3 | 319 |
| sf_log.py | 4 | 244 |
| sf_push.py | 19 | 2155 |
| sf_trail.py | 8 | 897 |
| sfctl.py | 61 | 4740 |
| shellbot_mcp.py | 17 | 2073 |
| state_store.py | 16 | 1307 |
| tab_delivery.py | 67 | 5587 |
| tab_login.py | 6 | 436 |
| tab_model.py | 23 | 1823 |
| tcc_check.py | 1 | 95 |
| tg_origins.py | 7 | 788 |
| tg_push.py | 2 | 107 |
| tg_reply_route.py | 13 | 1457 |
| usage_probe.py | 94 | 7292 |
| wake_watch.py | 1 | 76 |
| web/board.js | 27 | 2653 |
| web/board_new.css | 2 | 284 |
| web/board_new.js | 12 | 1223 |
| web/board_table.css | 3 | 401 |
| web/board_table.js | 47 | 5311 |
| web/bots.css | 32 | 2338 |
| web/bots.js | 179 | 15663 |
| web/bots_kit.js | 7 | 725 |
| web/chat.css | 60 | 4611 |
| web/chat.js | 184 | 15714 |
| web/chat_images.js | 20 | 1943 |
| web/chat_rules.js | 110 | 9807 |
| web/connect.css | 14 | 824 |
| web/connect.js | 91 | 8125 |
| web/ctxmenu.css | 2 | 179 |
| web/ctxmenu.js | 23 | 1425 |
| web/deliv_draw.js | 42 | 2921 |
| web/deliverables.css | 2 | 182 |
| web/deliverables.js | 13 | 707 |
| web/dialog.css | 5 | 421 |
| web/dialog.js | 8 | 603 |
| web/entry.css | 7 | 532 |
| web/entry.js | 21 | 2370 |
| web/even_panel.css | 3 | 385 |
| web/even_panel.js | 8 | 258 |
| web/grok_link.css | 2 | 265 |
| web/grok_link.js | 6 | 267 |
| web/guide.css | 7 | 633 |
| web/guide.js | 65 | 5429 |
| web/i18n.js | 1 | 62 |
| web/i18n_ja.js | 1 | 72 |
| web/icons.css | 3 | 280 |
| web/icons.js | 9 | 893 |
| web/index.html | 1516 | 112038 |
| web/ja_lookup.js | 4 | 341 |
| web/layout.js | 7 | 397 |
| web/office.css | 4 | 380 |
| web/office.html | 582 | 61638 |
| web/office.js | 158 | 16635 |
| web/office_app_host.js | 45 | 4694 |
| web/office_arrange.js | 53 | 4722 |
| web/office_core.js | 75 | 7550 |
| web/office_holiday_draw.js | 17 | 1712 |
| web/office_holidays.js | 10 | 773 |
| web/office_objects.css | 3 | 319 |
| web/office_objects.js | 59 | 6041 |
| web/office_ops.css | 15 | 616 |
| web/office_ops.js | 40 | 4128 |
| web/ops_state.js | 5 | 309 |
| web/pending.css | 8 | 435 |
| web/pending.js | 59 | 4988 |
| web/quiet.js | 28 | 2039 |
| web/remote_presets.js | 9 | 621 |
| web/schedules.css | 11 | 800 |
| web/schedules.js | 21 | 1422 |
| web/settings.css | 19 | 1522 |
| web/storage_shim.js | 10 | 680 |
| web/sync_gate.js | 27 | 2329 |
| web/tablogin.js | 7 | 581 |
| web/tabmodel.css | 3 | 158 |
| web/tabmodel.js | 11 | 1178 |
| web/termkeys.js | 23 | 1879 |
| win_instance.py | 11 | 711 |
| win_shell.py | 1 | 82 |

## Skipped

- `a2a_reply.py`: kept on purpose (keep file `file:a2a_reply.py`)
- `agent_status.py`: kept on purpose (keep file `file:agent_status.py`)
- `api_server.py`: kept on purpose (keep file `file:api_server.py`)
- `connectors/secrets.py`: kept on purpose (keep file `file:connectors/secrets.py`)
- `deliverables.py`: kept on purpose (keep file `file:deliverables.py`)
- `even_agent.py`: kept on purpose (keep file `file:even_agent.py`)
- `even_live.py`: kept on purpose (keep file `file:even_live.py`)
- `even_store.py`: kept on purpose (keep file `file:even_store.py`)
- `frame_link.py`: kept on purpose (keep file `file:frame_link.py`)
- `link_secrets.py`: kept on purpose (keep file `file:link_secrets.py`)
- `restart_wait.py`: kept on purpose (keep file `file:restart_wait.py`)
- `sf_notify.py`: kept on purpose (keep file `file:sf_notify.py`)

## Kept on purpose

Comments that stay, per rule: how many and in which files. Files skipped whole by a `file:` line of the keep
file keep every comment and are listed first.

- **keep file `file:` globs** (12 files, all comments): `a2a_reply.py`, `agent_status.py`, `api_server.py`, `connectors/secrets.py`, `deliverables.py`, `even_agent.py`, `even_live.py`, `even_store.py`, `frame_link.py`, `link_secrets.py`, `restart_wait.py`, `sf_notify.py`
- `/security|安全|never|不要|do not|don't|must not|secret|token|license|copyright|SPDX/i`: 378 comments in 91 files: `_mcp_fake_upstream.py` (2), `_plaud_fake.py` (1), `a2a_host.py` (1), `account_manager.py` (10), `agent_grok.py` (1), `agent_link.py` (4), `agent_model.py` (2), `api_accounts.py` (2), `api_bots.py` (3), `api_chat.py` (2), `api_connect.py` (1), `api_history.py` (4), `api_remote.py` (4), `api_schedules.py` (1), `api_status.py` (2), `api_update.py` (3), `app_bundle.py` (1), `bot_memory.py` (1), `bots.py` (2), `bridge_delivery.py` (1), `bridge_home.py` (3), `bridge_queue.py` (2), `bridge_telegram.py` (66), `chat_images.py` (2), `connectors/adapter.py` (1), `connectors/clis.py` (1), `connectors/engine.py` (2), `connectors/health.py` (1), `connectors/problems.py` (1), `connectors/services/_tab_test.py` (1), `connectors/services/gmail.py` (1), `connectors/services/plaud.py` (1), `even_cli.py` (1), `link_bots.py` (3), `link_presets.py` (1), `link_relay.py` (1), `main.py` (37), `office_deliverables.py` (1), `office_objects.py` (4), `office_ops.py` (1), `office_sky.py` (1), `ops_sampler.py` (2), `relay_server.py` (1), `sched_view.py` (1), `sf_agent_hook.py` (1), `sf_lang.py` (1), `sf_push.py` (5), `sfctl.py` (5), `shellbot_mcp.py` (7), `tab_delivery.py` (6), `tab_model.py` (2), `tg_push.py` (1), `tg_reply_route.py` (2), `usage_probe.py` (13), `web/board_new.js` (1), `web/board_table.css` (1), `web/board_table.js` (4), `web/bots.css` (5), `web/bots.js` (7), `web/chat.css` (1), `web/chat.js` (4), `web/chat_images.js` (1), `web/chat_rules.js` (6), `web/connect.css` (1), `web/connect.js` (3), `web/ctxmenu.js` (3), `web/deliverables.js` (1), `web/dialog.js` (2), `web/entry.css` (2), `web/entry.js` (1), `web/even_panel.js` (1), `web/grok_link.js` (2), `web/guide.js` (2), `web/icons.css` (1), `web/index.html` (59), `web/layout.js` (1), `web/office.html` (10), `web/office.js` (12), `web/office_app_host.js` (3), `web/office_arrange.js` (2), `web/office_holiday_draw.js` (1), `web/office_holidays.js` (1), `web/office_objects.css` (1), `web/office_objects.js` (3), `web/office_ops.js` (1), `web/ops_state.js` (1), `web/pending.css` (2), `web/pending.js` (2), `web/sync_gate.js` (1), `web/tabmodel.js` (1), `web/termkeys.js` (1)
- `tool directive (noqa, type:, pragma, pylint:, fmt: ...)`: 16 comments in 14 files: `agent_model.py` (1), `api_connect.py` (1), `api_desktop.py` (2), `api_history.py` (1), `api_schedules.py` (1), `app_bundle.py` (1), `board_table.py` (1), `bridge_telegram.py` (1), `connectors/remote_mcp.py` (1), `connectors/services/_claude_connector.py` (1), `deliv_judge.py` (1), `link_bots.py` (2), `main.py` (1), `usage_probe.py` (1)
- `shebang`: 9 comments in 9 files: `main.py` (1), `relay_server.py` (1), `scripts/bump_version.py` (1), `scripts/cjk_scan.py` (1), `scripts/gen_office_places.py` (1), `scripts/user_files_guard.py` (1), `sf_agent_hook.py` (1), `sfctl.py` (1), `shellbot_mcp.py` (1)
- `^#\s*[\u2600-\u27BF\U0001F300-\U0001FAFF][\u2600-\u27BF\U0001F300-\U0001FAFF\uFE0F\u200D ]*$`: 5 comments in 1 files: `main.py` (5)
- `^# (Compatibility marker|sf_lang\.pick\()`: 3 comments in 2 files: `api_accounts.py` (1), `api_remote.py` (2)
- `^// (同一時間只跑一輪 reconcile。|Expose for Python to nudge|正在建立中的 sid。)`: 3 comments in 1 files: `web/index.html` (3)
- `^# Ensure user is tracked`: 1 comments in 1 files: `bridge_telegram.py` (1)
- `^/\* Account switcher`: 1 comments in 1 files: `web/index.html` (1)
- `^// if_idle\b`: 1 comments in 1 files: `web/index.html` (1)
