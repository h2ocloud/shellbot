# ShellBot

AIボットのための作業場所です。Claude Code、Codex、Grok Build、OpenCodeなど、普段使っているCLIエージェントをそれぞれのタブで動かせます。タブをボットにすると、顔、担当、タブを閉じても残るメモリ、ほかのボットへ仕事を渡す仕組みが付きます。上部のメインボットが状況を確認し、仕事を振り分けます。

> ShellBotは以前の **ShellFrame** という名前を引き継いでいます。表示名だけが変わり、コマンド（`sfctl`）と設定フォルダー（`~/.config/shellframe`）は互換性のためそのままです。

## 特徴

| 機能 | 説明 |
|---|---|
| **チャット表示** | ターミナルの代わりに会話として返信を読み、ツール呼び出しを折りたたみ、判断が必要な質問をボタンで答えられます。画像やファイルも貼り付けられます。 |
| **ボット** | AIタブは一時ボットとして始まり、「Keep」で名前、顔、担当、スキル、専用メモリを持つボットになります。CLIやモデルを変更しても名前、顔、メモリは残ります。 |
| **メインボット** | 忙しいボット、止まっているボット、判断を待っているボットを確認し、適切なボットへ仕事を渡します。ボット間通信（A2A）は実験機能で、初期状態では無効です。 |
| **タスクボード** | 付箋を緊急度ごとのレーンに並べ、判断カードへの返信、完了、コメントを行えます。 |
| **オフィス** | ボット、AIタブ、サブエージェントを机に配置し、誰が何をしているかを一目で確認できます。新規インストールでは実験機能が有効です。 |
| **成果物** | ボットが渡したファイルやリンクを机に置き、開く、保留する、持ち出す、修正を依頼する操作ができます。 |
| **リモートタブ** | Frame Linkで別のコンピューターをペアリングすると、そのタブとオフィスの部屋を同じ画面から確認できます。 |
| **対応CLI** | Claude Code、Codex、Grok Build、OpenCode、Pi、Cursor、Antigravityを内蔵しています。ほかのターミナルコマンドもタブで起動できます。 |

## インストール

### macOS / Linux

```bash
curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash
```

### Windows

```powershell
irm https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.ps1 | iex
```

インストール後は ShellBot を起動してください。既存の設定とペアリングは保持されます。

## 使い方

タブを開き、CLIを選んでメッセージを送ります。ボットにしたいタブで **Keep** を押すと、名前、担当、顔、メモリ、スキルを設定できます。ボードの判断カードは回答すると完了になり、必要に応じて質問したボットへ回答が送られます。

`sfctl` はShellBotのローカル操作コマンドです。例：

```bash
sfctl task add "次の作業" --owner bot
sfctl task list --decisions
sfctl task done 12
```

## アーキテクチャ

ShellBotはpywebviewの画面とPython APIで構成されています。各タブはPTYまたはtmuxセッションで動き、セッションとスクロールバックは再起動後も復元されます。詳細は [docs/architecture.md](docs/architecture.md) を参照してください。

## ドキュメント

- [日本語製品ページ](docs/index.html?lang=ja)
- [英語製品ページ](docs/index.html?lang=en)
- [AI向けガイド](docs/ai-skill.md)
- [開発ガイド](DEVELOPMENT.md)

## ライセンス

[MIT](LICENSE)
## 補足情報

### 作業の流れ

1. タブを開き、使うCLIを選びます。
2. 必要ならチャット表示に切り替えます。
3. 会話をKeepしてボットとして保存します。
4. タスクボードで判断待ちと成果物を確認します。
5. 完了したらボットのメモリを保存します。

### タスクの例

~~~
sfctl task add "次の作業" --owner bot
sfctl task list --decisions
sfctl task done 12
~~~

タスクには担当、次の手順、期限、待っている相手、履歴を記録できます。判断を伴うタスクはボードの判断カードとして表示されます。

### 接続の考え方

ShellBotは接続サービスの認証情報を製品ページへ送信しません。接続の確認は設定したローカルサーバー、またはサービスが提供する認証ページを使います。

### ペアリング

Frame Linkで別のコンピューターをペアリングすると、相手のタブ、ボット、オフィスの部屋を確認できます。読み取り専用のボードは相手のコンピューターに保存されたままです。

### 画面の言語

設定の一般タブでEnglish、繁體中文、日本語を選択できます。日本語では、対応しているメイン画面、設定、オフィス、ボード、チャットの表示が日本語になります。AIへ送るプロンプト、CLIの出力、ログ、コマンド名は変更しません。

### 互換性

既存のShellFrame設定フォルダー、sfctlコマンド、ペアリング情報はそのまま利用できます。表示名はShellBotですが、互換性のため内部の設定パスはshellframeのままです。

### 変更の適用

画面の変更はホットリロード、Pythonの変更はセッションを保った完全再起動で適用します。更新前にタブの作業を確認してください。

### トラブルシューティング

画面が表示されない場合はShellBotを再起動し、CLIのログを確認してください。接続できない場合は、設定のConnectで接続状態を確認し、必要なら再接続してください。

### データのバックアップ

タスクデータはコンピューター上のデータベースに保存され、日次バックアップが作成されます。設定フォルダーをバックアップすると、設定とペアリング情報も保管できます。

### テスト

変更を加えた開発者は関連するテストを実行してください。画面の変更では、デスクトップ幅と狭い幅の両方を確認してください。

### 製品ページ

製品ページでは既存の公開済み機能だけを説明しています。ページとREADMEのスクリーンショットはデモデータであり、実在の利用者やコンピューターを示しません。

### 用語

Botはボット、primary botはメインボット、tabはタブ、officeはオフィス、task boardはタスクボード、sticky notesは付箋、internはインターン、deliverableは成果物と表記します。

### 貢献

改善案やバグ報告は、再現手順、環境、期待した結果、実際の結果を添えて提出してください。認証情報や個人情報は貼り付けないでください。

### 最終確認

ShellBotを更新する前に未送信の入力を確認し、実行中のボットを必要に応じて待機させてください。


## ShellBotの目的

ShellBotは複数のAI CLIを一つのデスクトップ画面で扱うオープンソースアプリです。各CLIは独立したタブで動き、ターミナル表示とチャット表示を切り替えられます。

### 対応するCLI

Claude Code、Codex、Grok Build、OpenCode、Pi、Cursor、Antigravityに対応しています。ほかのターミナルコマンドも通常のタブとして開けます。

### ボットとメインボット

新しい会話は一時ボットとして始まります。Keepを押すと名前、顔、担当、スキル、メモリを持つボットになります。メインボットは状況を確認し、適切なボットへ作業を渡します。A2Aは実験機能です。

### タスクボードとオフィス

タスクは付箋として緊急、重要、進行中、緊急でない、の4レーンに表示されます。判断カードには返信、完了、コメントがあります。オフィスではボットを机、AIタブをインターン用の長机、サブエージェントをアルバイトとして表示します。

## インストールの詳細

### macOSとLinux

ターミナルで次を実行します。

~~~
curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash
~~~

curlがない場合は次を使います。

~~~
wget -qO- https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash
~~~

インストーラーは必要なパッケージ、Python環境、コマンド、アプリケーションを順に準備します。再実行すると既存のShellBotを更新できます。

### Windows

PowerShellで実行します。

~~~
irm https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.ps1 | iex
~~~

Git、Python、WebView2がなければ準備します。Windowsではtmuxの代わりにソフトウェア方式でタブ一覧を復元します。

### 必要な環境

- Python 3.10以上
- macOSまたはLinuxではtmux
- pywebviewとpyte
- Windowsではpywinpty
- 利用するAI CLI

## 使い方

### 起動

~~~
shellframe
~~~

MacではSpotlightまたはLaunchpadから起動できます。初回起動後、タブを追加してCLIを選びます。

### キーボードショートカット

| 操作 | macOS | Windows |
|---|---|---|
| 新しいタブ | Cmd+T | Ctrl+T / Ctrl+Shift+T |
| タブを閉じる | Cmd+W | Ctrl+W / Ctrl+Shift+W |
| 次／前のタブ | Ctrl+Tab / Ctrl+Shift+Tab | Ctrl+Tab / Ctrl+Shift+Tab |
| 画像やファイルを貼り付け | Cmd+V | Ctrl+V |
| 設定 | Cmd+, | Ctrl+, |
| 選択範囲をコピー | Cmd+C | Ctrl+C |
| セッション名を変更 | ダブルクリック | ダブルクリック |

通常のCtrlキーはターミナルのために残します。タブを閉じる操作では確認を表示します。

### タブの表示

各タブはターミナルまたはチャットで表示できます。チャット表示では返信、ツール呼び出し、判断が必要な質問を分けます。画像やファイルを入力欄へドロップできます。

### アイドルタブの整理

設定の「詳細」からAIタブの自動整理を設定できます。要約待ち時間と入力がない時間を指定します。

~~~
"idle_reaper": {
  "enabled": true,
  "idle_sec": 1800,
  "summary_grace_sec": 120
}
~~~

### メイン／ワーカー委任

~~~
sfctl roster
sfctl delegate 研究 "今週の作業を整理する"
sfctl peek s6 --lines 80
~~~

委任されたタブは、すぐに渡せる形式で結果を返します。

### Telegramブリッジ

設定でTelegram Bridgeを開き、ボットトークンと許可するユーザーIDを登録します。

| コマンド | 操作 |
|---|---|
| /list | セッション一覧 |
| /1、/2 | セッション切り替え |
| /new | 新しいセッション |
| /close | 現在のセッションを閉じる |
| /pause、/resume | 停止／再開 |
| /restart | ShellBotを再起動 |
| /status | 状態を表示 |

音声メッセージは設定したSTTプロバイダーで文字起こしできます。

### 音声入力（STT）

ローカルのwhisper.cpp、whisper互換HTTPサーバー、独自プラグインを選択できます。モードは自動、ローカル、リモート、プラグイン、オフです。

## アーキテクチャ

ShellBotはpywebviewの画面とPython APIで構成されます。各タブはPTYまたはtmuxセッションで動きます。

~~~
shellframe/
├── main.py                 # PTY、pywebview、tmux、ブリッジAPI
├── bridge_telegram.py      # TelegramルーティングとSTT
├── bridge_base.py          # ブリッジ共通処理
├── web/index.html          # xterm.js、タブ、サイドバー、設定
├── sfctl.py                # ローカル操作CLI
├── install.sh              # macOS/Linuxインストーラー
├── install.ps1             # Windowsインストーラー
├── requirements.txt        # Python依存関係
└── docs/                   # 製品ページと技術文書
~~~

### 技術スタック

| 部品 | 技術 |
|---|---|
| GUI | pywebview（ネイティブWebView） |
| ターミナル | xterm.js 5.5 |
| PTY | Unixのpty.forkとtmux、WindowsのConPTY |
| Telegram | Python標準ライブラリとpyte |
| STT | whisper.cpp、HTTPプロバイダー、プラグイン |
| 設定 | JSON |
| IPC | sfctlによるローカルファイル通信 |

### セッションの保持

macOSとLinuxでは各PTYをtmux内で動かします。ShellBotを閉じてもセッションは残り、次回起動時に再接続されます。Windowsではタブ一覧を保存し、次回起動時に新しいPTYを作成します。

## ボットの管理

### ボットを保存する

タブのKeepを押すと会話がボットになります。担当、CLI、モデル、顔、スキル、メモリフォルダーを後から設定できます。

### メモリとスキル

ボットは終了前に会話の要点をメモリへ保存します。メモリが大きくなった場合はトピック別に整理します。スキルはSKILL.mdと関連するMarkdownファイルで定義します。

### 成果物

ボットが渡したファイルやリンクは成果物として机に表示されます。開く、保持する、履歴へ移す、修正を依頼する操作があります。

## 接続とリモート

### 接続カタログ

設定のConnectには接続可能なサービスが一覧表示されます。検索、カテゴリ、推奨サービス、接続状態を確認できます。

### リモートタブ

ペアリングしたコンピューターのタブはサイドバーから開けます。チャット表示では相手の会話を読み、入力欄からメッセージを送れます。

### モバイル

iPhoneとiPadのアプリはFrame Linkで接続します。現在は開発者向けインストールで、アプリストアからは配布していません。

## 設定

### 一般

ターミナルフォント、インターフェースサイズ、言語、テーマを変更できます。日本語を選ぶと対応する画面が日本語になります。

### オフィス

オフィス、タスク共有、表示スタイル、配置を設定できます。機能をオフにするとオフィスの処理は停止します。

### 詳細

自動compact、モデル表示、ローカルHTTP API、アイドルタブ整理、TelegramとLINEのラッパーを設定できます。

## セキュリティ

ShellBotはローカルアプリとして動作します。URL、キー、トークンは設定とログでマスクします。ローカルHTTP APIはループバックに限定され、Bearerトークンで保護されます。公開用の文書やサンプルに個人名、ホスト名、IPアドレス、顧客情報を含めません。

## 設定ファイルと保存場所

| 用途 | macOS/Linux | Windows |
|---|---|---|
| ソースと仮想環境 | ~/.local/apps/shellframe | %USERPROFILE%/.local/apps/shellframe |
| 設定 | ~/.config/shellframe/config.json | %USERPROFILE%/.config/shellframe/config.json |
| STTプラグイン | ~/.config/shellframe/stt_plugin.py | 同じ |
| Whisperモデル | ~/.local/share/shellframe/whisper-models/ | 同じ |
| 一時ログ | /tmp/shellframe_*.log | %TEMP%/shellframe_*.log |

## 更新

起動時に更新を確認します。手動で更新する場合：

~~~
cd ~/.local/apps/shellframe && git pull
~~~

Telegramからは /update_now を使えます。更新後に再起動が必要な場合は通知します。

## 開発

アーキテクチャと開発上の注意点は docs/architecture.md と DEVELOPMENT.md を参照してください。プルリクエストの手順は .github/REVIEW_WORKFLOW.md にあります。変更後は関連するテストを実行してください。

## 公開ページ

日本語の製品ページは docs/index.html?lang=ja です。製品ページは同じHTMLで英語、繁体字中国語、日本語を表示します。スクリーンショットはデモデータを使います。公開前に翻訳、リンク、モバイル幅を確認してください。

## ライセンス

ShellBotはMITライセンスで公開されています。

[MIT](LICENSE)
