# 日文桌面介面執行時文案驗收

基準版本 `a6b5d7b`。同一份虛構的冊子編輯資料、同一個瀏覽器版本與桌面尺寸（1440 × 900），依序開啟六個畫面。英文與繁體中文版共比對 12 組。日文以實際畫面的文字、輸入提示與畫布繪字驗證。

## 截圖比對

| 語言 | 畫面 | 改前 MD5 | 改後 MD5 | 結果 |
|---|---|---|---|---|
| zh-TW | [主視窗（終端機）](zh-TW-main.png) | `815b5e04da7b3a4140be63fdcdc02e9c` | `815b5e04da7b3a4140be63fdcdc02e9c` | 檔案相同 |
| zh-TW | [設定](zh-TW-settings.png) | `c6f9229a31d6e27fe7bc59b888666b35` | `c6f9229a31d6e27fe7bc59b888666b35` | 檔案相同 |
| zh-TW | [辦公室](zh-TW-office.png) | `bd2f00cf4f06c82f5bc7db5582f27d6d` | `dbb4475b3e27b5ab5078beacab0a1b98` | [基準圖](zh-TW-office-before.png)與改後圖已並排檢視，房間、角色標籤、圖例與工具列一致。動畫及即時幀率會隨拍攝時機變動。 |
| zh-TW | [看板付箋](zh-TW-board-sticky.png) | `9f2141af2c619af5ac85b6087a019988` | `9f2141af2c619af5ac85b6087a019988` | 檔案相同 |
| zh-TW | [看板表格](zh-TW-board-table.png) | `2d7651e12ba3284aad7343a61e7ecf97` | `2d7651e12ba3284aad7343a61e7ecf97` | 檔案相同 |
| zh-TW | [對話](zh-TW-chat.png) | `eec19e2c5610d81aa176df8aa7eeea66` | `eec19e2c5610d81aa176df8aa7eeea66` | 檔案相同 |
| en | 主視窗（終端機） | `79ec7963fc1c92507389af3ca1e1631d` | `79ec7963fc1c92507389af3ca1e1631d` | 檔案相同 |
| en | 設定 | `4f4d26a07bb888f536801049ce86b97d` | `4f4d26a07bb888f536801049ce86b97d` | 檔案相同 |
| en | [辦公室](en-office.png) | `b6bb7ae6591b4b8f63ac935212e1ec68` | `19ac087115ed2943695f54bb15511fef` | [基準圖](en-office-before.png)與改後圖已並排檢視，房間、角色標籤、圖例與工具列一致。動畫及即時幀率會隨拍攝時機變動。 |
| en | 看板付箋 | `8fb46bb91ff9e4a6226c7a2a69ffc9db` | `8fb46bb91ff9e4a6226c7a2a69ffc9db` | 檔案相同 |
| en | 看板表格 | `780253e070dc5e900d002e6cbf733dd2` | `780253e070dc5e900d002e6cbf733dd2` | 檔案相同 |
| en | 對話 | `ceb23330781288bbe7b4be71dff048f6` | `ceb23330781288bbe7b4be71dff048f6` | 檔案相同 |

## 三語字串

共 92 個具名詞條。位置指向顯示字串的程式或元件資料。英文、繁體中文與日文均從本次版本的詞庫取出。大括號代表由程式填入的值，帶數字的括號代表參數的順序。標有 † 的畫布和配對看板文案，在基準版本的英文介面也使用中文原句，本次保留這項行為。

| 程式位置 | 英文詞條 | 繁體中文 | 日文 |
|---|---|---|---|
| [web/board_table.js:100](../../web/board_table.js#L100) | `just asked` | `剛剛問的` | `たった今届いた質問` |
| [web/board_table.js:101](../../web/board_table.js#L101) | `waiting {} min` | `等了 {} 分鐘` | `回答待ち：{}分` |
| [web/board_table.js:102](../../web/board_table.js#L102) | `waiting {} h` | `等了 {} 小時` | `回答待ち：{}時間` |
| [web/board_table.js:103](../../web/board_table.js#L103) | `waiting {} d` | `等了 {} 天` | `回答待ち：{}日` |
| [web/board_table.js:113](../../web/board_table.js#L113) | `child` | `子項` | `子タスク` |
| [web/board_table.js:113](../../web/board_table.js#L113) | `waited for` | `被等著` | `このタスクの完了待ち` |
| [web/board_table.js:113](../../web/board_table.js#L113) | `do first` | `要先做` | `先に取り組むタスク` |
| [web/board_table.js:113](../../web/board_table.js#L113) | `parent` | `上層` | `親タスク` |
| [web/board_table.js:208](../../web/board_table.js#L208) | `Answer to #{}` | `#{} 的回答` | `#{}への回答` |
| [web/board_table.js:215](../../web/board_table.js#L215) | `Asked {} at {}; no need to ask again for 30 minutes.` | `{1} 已請 {0} 標過了，30 分鐘內不用再請。` | `{1}に{0}へ依頼しました。30分間は再依頼不要です。` |
| [web/board_table.js:219](../../web/board_table.js#L219) | `Send {} answers` | `送出 {} 題` | `回答を{}件送信` |
| [web/board_table.js:219](../../web/board_table.js#L219) | `Send 1 answer` | `送出 1 題` | `回答を1件送信` |
| [web/board_table.js:223](../../web/board_table.js#L223)、[web/board_table.js:265](../../web/board_table.js#L265) | `Filled {} / {}` | `已填 {}／{}` | `{} / {} 件を入力済み` |
| [web/board_table.js:227](../../web/board_table.js#L227) | `Ask {} to find questions that depend on each other` | `請 {} 找出互相牽動的題目` | `{}に関連する質問を探してもらう` |
| [web/board_table.js:325](../../web/board_table.js#L325) | `Sent 1 answer` | `已送出 1 題` | `回答を1件送信しました` |
| [web/board_table.js:326](../../web/board_table.js#L326) | `{} did not go through (the reason is under each)` | `{} 題沒成功（原因在各題下面）` | `{}件を送信できませんでした。理由は各質問の下に表示されます` |
| [web/board_table.js:327](../../web/board_table.js#L327) | `could not tell {}` | `沒能告訴 {}` | `{}に通知できませんでした` |
| [web/bots.js:268](../../web/bots.js#L268)、[web/bots.js:704](../../web/bots.js#L704)、[web/bots.js:899](../../web/bots.js#L899) | `Bot` | `Bot` | `ボット` |
| [web/bots.js:703](../../web/bots.js#L703) | `BOTS` | `BOTS` | `ボット` |
| [web/chat.js:294](../../web/chat.js#L294) | `What every tab shows, and what a new tab opens on. Chat shows the conversation with buttons for questions; Native CLI shows the terminal as it is. The switch at the top ({}) changes this for all tabs at once, unless Advanced has each tab switching on its own, which is on now. Claude Code, Codex, OpenCode, Grok, Pi and Cursor tabs have the chat view; Antigravity and terminal tabs always show their terminal.` | `全部分頁看到的畫面，新開的分頁也照這個。「對話」顯示對話內容，要你決定的事會變成按鈕；「原生 CLI」就是終端機原本的樣子。上方的切換鈕（或 {}）會讓全部分頁一起切換；「進階」裡的「每個分頁各自切換」現在是開著的，切換只影響目前分頁。Claude Code、Codex、OpenCode、Grok、Pi、Cursor 分頁有對話畫面；Antigravity 和終端機分頁一律顯示終端機。` | `新しいタブを含め、各タブに表示する画面を選びます。「チャット」では会話を読み、質問にはボタンで回答できます。「CLIの標準画面」ではターミナルをそのまま表示します。現在は「詳細設定」でタブごとの切り替えが有効なため、上部の切り替えボタン（{}）は今のタブだけに適用されます。チャットに対応するのはClaude Code、Codex、OpenCode、Grok、Pi、Cursorです。Antigravityと通常のターミナルタブは、常にターミナルを表示します。` |
| [web/chat.js:294](../../web/chat.js#L294) | `What every tab shows, and what a new tab opens on. Chat shows the conversation with buttons for questions; Native CLI shows the terminal as it is. The switch at the top ({}) changes this for all tabs at once (Advanced has an option to switch each tab on its own). Claude Code, Codex, OpenCode, Grok, Pi and Cursor tabs have the chat view; Antigravity and terminal tabs always show their terminal.` | `全部分頁看到的畫面，新開的分頁也照這個。「對話」顯示對話內容，要你決定的事會變成按鈕；「原生 CLI」就是終端機原本的樣子。上方的切換鈕（或 {}）會讓全部分頁一起切換（「進階」裡可以改成每個分頁各自切換）。Claude Code、Codex、OpenCode、Grok、Pi、Cursor 分頁有對話畫面；Antigravity 和終端機分頁一律顯示終端機。` | `新しいタブを含め、各タブに表示する画面を選びます。「チャット」では会話を読み、質問にはボタンで回答できます。「CLIの標準画面」ではターミナルをそのまま表示します。上部の切り替えボタン（{}）はすべてのタブに適用されます。「詳細設定」でタブごとの切り替えにも変更できます。チャットに対応するのはClaude Code、Codex、OpenCode、Grok、Pi、Cursorです。Antigravityと通常のターミナルタブは、常にターミナルを表示します。` |
| [web/chat.js:564](../../web/chat.js#L564) | `Message {} — Enter to send, Shift+Enter for a new line` | `傳訊息給 {}（Enter 送出，Shift+Enter 換行）` | `{}にメッセージを入力（Enterで送信、Shift+Enterで改行）` |
| [web/chat.js:564](../../web/chat.js#L564) | `Message {} on {} — Enter to send, Shift+Enter for a new line` | `傳訊息給 {1} 上的 {0}（Enter 送出，Shift+Enter 換行）` | `{1}の{0}にメッセージを入力（Enterで送信、Shift+Enterで改行）` |
| [web/chat_rules.js:178](../../web/chat_rules.js#L178) | `Building` | `正在建置` | `ビルド中` |
| [web/chat_rules.js:178](../../web/chat_rules.js#L178) | `Running the tests` | `正在跑測試` | `テストを実行中` |
| [web/chat_rules.js:179](../../web/chat_rules.js#L179) | `Working with git` | `正在處理 git` | `gitで作業中` |
| [web/chat_rules.js:179](../../web/chat_rules.js#L179) | `Installing packages` | `正在安裝套件` | `パッケージをインストール中` |
| [web/chat_rules.js:180](../../web/chat_rules.js#L180) | `Looking through files` | `正在翻檔案` | `ファイルを確認中` |
| [web/chat_rules.js:180](../../web/chat_rules.js#L180) | `Fetching from the network` | `正在連網路` | `ネットワークから取得中` |
| [web/chat_rules.js:185](../../web/chat_rules.js#L185) | `Running a command` | `正在執行指令` | `コマンドを実行中` |
| [web/chat_rules.js:212](../../web/chat_rules.js#L212) | `Updating its plan` | `正在整理待辦` | `作業計画を整理中` |
| [web/chat_rules.js:213](../../web/chat_rules.js#L213) | `Asking you something` | `正在問你問題` | `質問しています` |
| [web/chat_rules.js:216](../../web/chat_rules.js#L216) | `Using a tool` | `正在用工具` | `ツールを使用中` |
| [web/chat_rules.js:217](../../web/chat_rules.js#L217) | `Thinking…` | `正在想…` | `考え中…` |
| [web/index.html:997](../../web/index.html#L997)、[web/entry.js:30](../../web/entry.js#L30)、[web/bots.js:1543](../../web/bots.js#L1543) | `Bots` | `Bots` | `ボット` |
| [web/office.html:913](../../web/office.html#L913) | `Waiting` | `等你` | `判断待ち` |
| [web/office.html:917](../../web/office.html#L917) | `Group: Custom` | `分區：自訂分組` | `グループを指定` |
| [web/office.html:917](../../web/office.html#L917) | `Group: None` | `分區：不分區` | `グループ分けなし` |
| [web/office.html:924](../../web/office.html#L924) | `Small orange hat = part-timer (a subagent sent to a tab, leaves when done)` | `小個子橘帽＝工讀生（分頁派出去的 subagent，做完就走）` | `小さなオレンジの帽子＝アルバイト（タブから呼ばれ、作業が終わると退席）` |
| [web/office.html:931](../../web/office.html#L931) | `Style` | `風格` | `スタイル` |
| [web/office.html:942](../../web/office.html#L942) | `Recent events` | `最近事件` | `最近の動き` |
| [web/office.html:944](../../web/office.html#L944) | `Open in chat` | `在對話頁開啟` | `チャットで開く` |
| [web/office.html:945](../../web/office.html#L945) | `Drag the view to look elsewhere temporarily` | `拖曳畫面可暫時看別處` | `画面をドラッグすると、一時的に別の場所を見られます` |
| [web/office.html:1199](../../web/office.html#L1199) † | `Office area` | `辦公區` | `執務エリア` |
| [web/office.html:1200](../../web/office.html#L1200) † | `Ungrouped` | `未分組` | `未分類` |
| [web/office.html:1201](../../web/office.html#L1201) † | `Other AI` | `其他 AI` | `その他のAI` |
| [web/office.html:1448](../../web/office.html#L1448) | `Night blue` | `夜藍` | `ナイトブルー` |
| [web/office.html:1460](../../web/office.html#L1460) | `Warm wood` | `暖木` | `温かみのある木目` |
| [web/office.html:1471](../../web/office.html#L1471) | `Nordic light` | `北歐淺色` | `北欧風の淡い色調` |
| [web/office.html:2147](../../web/office.html#L2147) † | `Assigned by {}` | `{} 交辦` | `{}からの依頼` |
| [web/office.html:2148](../../web/office.html#L2148) † | `Waiting for {} and others ({} total)` | `在等 {} 等 {} 位` | `{0}ほか計{1}名の対応待ち` |
| [web/office.html:2148](../../web/office.html#L2148) † | `Waiting for {}` | `在等 {}` | `{}の対応待ち` |
| [web/office.html:2164](../../web/office.html#L2164) | `Staff <b>{}</b> · Interns <b>{}</b> · Part-timers <b>{}</b> · Other computer <b>{}</b> · Away <b>{}</b> · <b>{}</b> groups` | `正職 <b>{}</b> · 實習生 <b>{}</b> · 工讀生 <b>{}</b> · 隔壁 <b>{}</b> · 休息 <b>{}</b> · <b>{}</b> 區` | `正社員 <b>{}</b> · インターン <b>{}</b> · アルバイト <b>{}</b> · 別の端末 <b>{}</b> · 休止中 <b>{}</b> · <b>{}</b>グループ` |
| [web/office.html:2207](../../web/office.html#L2207) † | `Lobby · intern table` | `大廳 · 實習生長桌` | `ロビー · インターンの共同デスク` |
| [web/office.html:2207](../../web/office.html#L2207) † | `{} · seat {}` | `{} · 第 {} 位` | `{0} · {1}番席` |
| [web/office.html:2645](../../web/office.html#L2645) † | `This computer does not share its tasks with you.` | `那台沒有開放給這台看任務` | `この端末にはタスクを表示する権限がありません。` |
| [web/office.html:2645](../../web/office.html#L2645) † | `Reading…` | `讀取中…` | `読み込み中…` |
| [web/office.html:2645](../../web/office.html#L2645) † | `This computer is running an older ShellBot. Update it to view its board.` | `那台的 ShellBot 版本較舊，還看不到它的白板（更新那台之後就有）` | `相手のShellBotを更新すると、タスクボードを表示できます。` |
| [web/office.html:2646](../../web/office.html#L2646) † | `Cannot connect to that computer or read its tasks yet.` | `暫時連不上那台，還沒有讀到它的任務` | `相手の端末に接続できず、タスクをまだ取得できていません。` |
| [web/office.html:2646](../../web/office.html#L2646) † | `Cannot connect. Showing the board from {} min ago.` | `暫時連不上，顯示的是 {} 分鐘前的內容` | `接続できないため、{}分前のタスクボードを表示しています。` |
| [web/office.html:2689](../../web/office.html#L2689) | `{}'s board` | `{} 的白板` | `{}のタスクボード` |
| [web/office.html:2749](../../web/office.html#L2749) | `{} days ago` | `{} 天前` | `{}日前` |
| [web/office.html:2749](../../web/office.html#L2749) | `{} hr ago` | `{} 小時前` | `{}時間前` |
| [web/office.html:2749](../../web/office.html#L2749) | `{} min ago` | `{} 分鐘前` | `{}分前` |
| [web/office.html:2750](../../web/office.html#L2750) | `{} idle` | `{}沒動` | `最終更新：{}` |
| [web/office.html:2788](../../web/office.html#L2788) † | `User on that computer` | `那台的使用者` | `相手の端末のユーザー` |
| [web/office.html:2791](../../web/office.html#L2791) † | `Show {}` | `看{}` | `{}を表示` |
| [web/office.html:2811](../../web/office.html#L2811) | `Due today` | `今天到期` | `期限は今日` |
| [web/office.html:2811](../../web/office.html#L2811) | `Due tomorrow` | `明天到期` | `期限は明日` |
| [web/office.html:2839](../../web/office.html#L2839) † | `Waiting for that user` | `等使用者決定` | `相手の判断待ち` |
| [web/office.html:2855](../../web/office.html#L2855) † | `No task data received yet` | `還沒有讀到` | `タスクをまだ取得できていません` |
| [web/office.html:2855](../../web/office.html#L2855) † | `That computer has no tasks right now` | `那台現在沒有任務` | `相手の端末には現在タスクがありません` |
| [web/office.html:2857](../../web/office.html#L2857) † | `No tasks yet` | `還沒有任務` | `タスクはまだありません` |
| [web/office.html:2857](../../web/office.html#L2857) † | `When a bot on that computer uses <code>sfctl task add</code>, its task appears here.` | `那台電腦的 bot 用 <code>sfctl task add</code> 記下手上的事，就會貼在這塊白板上。` | `相手の端末のボットが <code>sfctl task add</code> でタスクを登録すると、ここに表示されます。` |
| [web/office.html:2862](../../web/office.html#L2862) | `Waiting for that user or overdue` | `等那台的使用者決定或逾期` | `相手の判断待ち、または期限超過` |
| [web/office.html:2862](../../web/office.html#L2862) | `Red` | `紅` | `赤` |
| [web/office.html:2862](../../web/office.html#L2862) | `Waiting for your decision or overdue` | `等你決定或逾期` | `あなたの判断待ち、または期限超過` |
| [web/office.html:2863](../../web/office.html#L2863) | `Blue` | `藍` | `青` |
| [web/office.html:2863](../../web/office.html#L2863) | `Orange` | `橘` | `オレンジ` |
| [web/office.html:2863](../../web/office.html#L2863) | `Stuck or due within 24 hours` | `卡住或 24 小時內到期` | `作業が停滞中、または期限まで24時間以内` |
| [web/office.html:2863](../../web/office.html#L2863) | `To do` | `待辦` | `未着手` |
| [web/office.html:2863](../../web/office.html#L2863) | `Yellow` | `黃` | `黄` |
| [web/office.html:2863](../../web/office.html#L2863) | `In progress or waiting` | `進行中、等待中` | `進行中、または待機中` |
| [web/office.html:3437](../../web/office.html#L3437) | `Next door: {}'s board` | `隔壁：{} 的白板` | `ペアリング先（{}）のタスクボード` |
| [web/office.html:3805](../../web/office.html#L3805) † | `Intern area · AI tabs that are not bots` | `實習生區 · 不是 bot 的 AI 分頁` | `インターン席 · ボットとして保存していないAIタブ` |
| [web/office.html:3815](../../web/office.html#L3815) † | `Primary` | `主要` | `メイン` |
| [web/office.html:3815](../../web/office.html#L3815) † | ` (left; seat held until {})` | `（已離開・位子留到 {}）` | `（退席中・{}まで席を確保）` |
| [web/office.html:3846](../../web/office.html#L3846) † | `Cannot swap seats across teams` | `不同團隊，不能換` | `別のチームとは席を交換できません` |
| [web/office.html:3846](../../web/office.html#L3846) † | `Move to this empty seat` | `換到這個空位` | `この空席に移動` |
| [web/office.html:3846](../../web/office.html#L3846) † | `Swap seats with {}` | `和 {} 互換` | `{}と席を交換` |
| [web/office.html:3880](../../web/office.html#L3880) | `{} fps · power save` | `{} fps · 省電` | `毎秒{}コマ・省電力` |
| [web/office.html:3880](../../web/office.html#L3880) | `{} fps · live` | `{} fps · 即時` | `毎秒{}コマ・ライブ表示` |

下列既有譯文也用在本批調整過的狀態分支。聊天活動保留原本的指令或檔案名稱。

| 程式位置 | 英文 | 繁體中文 | 日文 |
|---|---|---|---|
| [web/chat_rules.js:194](../../web/chat_rules.js#L194) | `Waiting for you` | `等你決定` | `あなたの判断待ち` |
| [web/chat_rules.js:195](../../web/chat_rules.js#L195) | `Seems stuck` | `好像卡住了` | `作業が滞っているようです` |
| [web/chat_rules.js:206](../../web/chat_rules.js#L206) | `Reading` | `正在看` | `読み取り中` |
| [web/chat_rules.js:207](../../web/chat_rules.js#L207) | `Editing` | `正在改` | `編集中` |
| [web/chat_rules.js:209](../../web/chat_rules.js#L209) | `Searching` | `正在搜尋` | `検索中` |
| [web/chat_rules.js:210](../../web/chat_rules.js#L210) | `Looking it up online` | `正在查網路` | `ウェブで検索中` |
| [web/chat_rules.js:211](../../web/chat_rules.js#L211) | `Handing off a sub-task` | `正在派子任務` | `別のエージェントにサブタスクを依頼中` |
| [web/chat_rules.js:214](../../web/chat_rules.js#L214) | `Using a connected tool` | `正在用外部工具` | `連携ツールを使用中` |
| [web/chat_rules.js:215](../../web/chat_rules.js#L215) | `Making an image` | `正在做圖` | `画像を生成中` |
| [web/office.html:2801](../../web/office.html#L2801) | `To do` | `待辦` | `未着手` |
| [web/office.html:2801](../../web/office.html#L2801) | `In progress` | `進行中` | `進行中` |
| [web/office.html:2801](../../web/office.html#L2801) | `Waiting` | `等待中` | `待機中` |
| [web/office.html:2801](../../web/office.html#L2801) | `Done` | `完成` | `完了` |
| [web/office.html:2801](../../web/office.html#L2801) | `Dropped` | `放棄` | `取りやめ` |

## 驗證

- 改前以 `scripts/cjk_scan.py` 掃描。七個介面來源檔共有 529 筆字元片段，其中 `web/office.html` 489、`web/board_table.js` 25、`web/index.html` 13、`web/chat_rules.js` 2。另以瀏覽器檢查動態內容與畫布，包含掃描器略過的雙語呼叫。
- `check_ja.js` 檢查 1304 條。filler、mixed、same、nojp、prefix、chinese 均為 0。`tests_i18n_ja_scan.py` 的 1272 個來源全部有日文。
- `tests_i18n.js` 12 項、`tests_i18n_ja.js` 24 項、`tests_architecture.py` 33 項與 `tests_cjk_scan.py` 均通過。`web/index.html` 為 10149 行，上限 10250 行。
- 三語瀏覽器實測均無 JavaScript 或 console 錯誤。另驗證日文辦公室的畫布標籤、「判断待ち」與「待機中」的區別，以及任務卡標籤與值之間的間距。
