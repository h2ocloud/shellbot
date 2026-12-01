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
