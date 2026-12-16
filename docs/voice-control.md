# Voice control (experimental)

> 中文摘要：實驗性功能，預設關閉（設定 → Telegram Bridge → 語音轉錄卡片裡的「語音控制」）。打開後，
> 按 **Ctrl+Option+V** 開始錄音，再按一次送出：語音在這台 Mac 上用本機 whisper 轉成文字，打進主要 bot 的分頁
> （或畫面上的分頁）。錄音檔轉完立刻刪除，不會上傳。沒裝本機語音辨識時只會提示去裝，不會退回雲端。

Press Ctrl+Option+V, speak, press it again. Your words are typed into a tab, as if you had typed them.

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
   and a desktop notice says "Listening… press Ctrl+Option+V again to send".
2. Second press: the recording stops, the words are made on this Mac, and they are typed into the target tab.
   A notice says which tab got them (not what you said).
3. A recording nobody sent is dropped after 2 minutes, deleted unheard, and nothing is sent.

`settings.voice_control.target` picks the tab: `"primary"` (default) is the first primary bot's tab, `"active"` is the tab
on screen. There is no fallback from one to the other: with no primary bot, or its tab closed, nothing is sent and the
notice shows the words so you can type them yourself.

## What it will not do

- Speech is only typed text. It is never a key press, and it never answers a ShellBot Computer panel (those need a click
  on the panel itself).
- It does not type into a tab that is waiting on a decision (a permission question, for instance); you answer that by hand.
- It does not use the chat microphone's speech-to-text chain at all (see the next section).

## Where the audio goes

Nowhere outside this Mac.

1. `ffmpeg` records the microphone to a 16 kHz mono wav in this Mac's temporary folder.
2. `whisper-cli` (whisper.cpp, the one the **Install local STT** button installs, with its ggml model) runs as a child
   process on this Mac and prints the words. The command is `whisper-cli -m <model> -f <recording> -l auto -nt -np`; it is not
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
  `_mic_halt` in `api_voice.py`; the typing is `_mic_inject_text`, shared with the chat microphone.
- `tests_voice_control.py` uses a fake registrar, a fake recorder and a fake engine; it never registers a real hotkey,
  records or runs whisper.
