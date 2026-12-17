# Voice control (experimental)

> 中文摘要：實驗性功能，預設關閉（設定 → Telegram Bridge → 語音轉錄卡片裡的「語音控制」）。打開後，
> 按 **Ctrl+Option+V** 開始錄音（錄音中畫面會即時顯示聽到的字），再按一次：語音在這台 Mac 上用本機 whisper 轉成文字，
> ShellBot 會跳到前景並開一個確認框，顯示文字與要送去的分頁；按 Enter 才打進主要 bot 的分頁（或畫面上的分頁），Esc 取消、
> 什麼都不送（聽錯的句子不會變成動作）。錄音檔轉完立刻刪除，不會上傳。沒裝本機語音辨識時只會提示去裝，不會退回雲端。

Press Ctrl+Option+V, speak, press it again. Your words show in a review box; press Enter and they are typed into a tab,
as if you had typed them. Nothing is typed before you look at it, because a misheard sentence must not become an action.

## Turn it on

**Settings -> Telegram Bridge**, in the speech-to-text card: **Voice control (experimental)**. macOS only, off by
default. The hotkey exists only while the switch is on: ShellBot registers it when you switch on (and when it starts with
the switch on) and drops it when you switch off. With the switch off nothing is registered and the key belongs to
whatever else wants it. The page shows whether the on-device speech engine is installed (with the same
**Install local STT** button as above), whether ffmpeg is there, and whether the hotkey was registered.

The hotkey is Ctrl+Option+V. It is not Ctrl+Option+Space (show/hide ShellBot) and not Ctrl+Option+Esc (ShellBot Computer's
stop key).

## What happens

1. First press: the microphone starts (the same recorder as the microphone button in a terminal), a short sound plays,
   and a desktop notice says "Listening… press Ctrl+Option+V again to send". While you speak, ShellBot's window shows the
   words so far in a box (the same box as the microphone button's; the on-device engine, a second behind).
2. Second press: the recording stops, the words are made on this Mac, ShellBot comes to the front and opens a review box with
   the words and the name of the tab they would go to. Edit them if you like. **Enter** sends (Shift+Enter is a new line, and
   an Enter that picks an input-method candidate does not send), **Esc** or Cancel sends nothing. It works in the terminal
   view and in the chat view. A notice then says which tab got them (not what you said).
3. A recording nobody sent is dropped after 2 minutes, deleted unheard, and nothing is sent. Words nobody confirmed are
   never typed.

`settings.voice_control.target` picks the tab: `"primary"` (default) is the first primary bot's tab, `"active"` is the tab
on screen. There is no fallback from one to the other: with no primary bot, or its tab closed, nothing is sent and the
notice shows the words so you can type them yourself.

## What it will not do

- Speech is only typed text. It is never a key press, and it never answers a ShellBot Computer panel (those need a click
  on the panel itself).
- It does not type into a tab that is waiting on a decision (a permission question, for instance); you answer that by hand.
  This is checked again when you press Enter, not only when the box opens.
- It does not send if the switch was turned off, or the tab was closed, while the box was open.
- It does not use the chat microphone's speech-to-text chain at all (see the next section).

## Where the audio goes

Nowhere outside this Mac.

1. `ffmpeg` records the microphone to a 16 kHz mono wav in this Mac's temporary folder.
2. `whisper-cli` (whisper.cpp, the one the **Install local STT** button installs, with its ggml model) runs as a child
   process on this Mac and prints the words. The command is `whisper-cli -m <model> -f <recording> -l auto -np`; it is not
   asked to write a text file (`--output-txt` would leave your words in a file next to the recording).
3. The recording is deleted in a `finally`: after the words, after an engine error or timeout, after "heard nothing",
   when it is dropped by the 2-minute limit, when you switch the feature off or quit while recording. Anything the engine wrote
   beside it is deleted too.

The speech-to-text settings of the rest of the app (the plugin file, the remote provider chain, `stt_backend: remote`, the
"refine" step through a local language model) are **not** used by voice control: no plugin code runs on the recording, no
provider URL receives it, and the words are not rewritten. If `stt_backend` is `off`, voice control says so and does not
record. If the on-device engine is not installed, voice control says so and points to the install button; it never falls
back to a cloud or remote service.

What you said, as text, does go where any typed text in that tab goes: to the AI in the tab and so to its provider.

## For maintainers

- `voice_hotkey.py`: Carbon `RegisterEventHotKey` with its own id (`ShVC`, 2). Carbon hands a hotkey press to every handler
  on the application target, so both handlers (this one and main.py's Space one) look at which hotkey it was and answer
  `eventNotHandledErr` for the other's.
- `voice_control.py`: pure parts, `transcribe_local` is the only speech-to-text, `play_sound` records instead of playing in
  a test.
- `api_voice_control.py`: the state machine (idle, recording, working), `_voice_control_sync()` from `save_settings` and
  app start, `_voice_control_shutdown()` from `cleanup_all`. The recording itself is `mic_record_start` /
  `_mic_halt` in `api_voice.py`; the typing is `_mic_inject_text`, shared with the chat microphone. It drives the page with
  `evaluate_js` (never under a lock): `window.__sfVoiceLive(on)` (the live words box, fed by `mic_partial`, which works because
  the hotkey shares the recorder) and `window.__sfVoiceReview(text, sid, label)`. The review's Enter calls the js_api method
  `voice_control_send(sid, text)`: switch still on, tab alive, text non-empty (cut at 8000), tab not waiting on a decision,
  then `_mic_inject_text`. `voice_control.bring_to_front` raises the window (macOS: main thread via `AppHelper.callAfter`;
  Windows: restore and show; recorded, not done, in a test).
- `web/index.html`: the review box is shared with the microphone button; the button sends with `mic_send_text`, the hotkey's
  review with `voice_control_send`. `tests_voice_review.py` covers the hotkey's page hooks in both views.
- `tests_voice_control.py` uses a fake registrar, a fake recorder and a fake engine; it never registers a real hotkey,
  records or runs whisper.
