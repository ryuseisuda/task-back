# Task Scheduler - MVP

Notion のタスクをタイムボクシングで自動スケジューリングするツール。

## 機能

- Notion DB から未着手・進行中のタスクを取得
- 優先度・締切日・タスクタイプに基づいて並び替え
- タイムボクシングで時間を割り当て
- 実行日時を Notion DB に保存
- **NEW**: Google Calendar の既存予定を避けてスケジュール（未実装）

## セットアップ

### 1. 依存関係のインストール

```bash
pip install -r requirements.txt
```

### 2. Notion Integration の作成

1. [Notion My Integrations](https://www.notion.so/my-integrations) にアクセス
2. "New integration" をクリック
3. 名前を入力（例: "Task Scheduler"）
4. Workspace を選択
5. 権限で "Read content", "Update content" を有効化
6. "Internal Integration Token" をコピー

### 3. Notion DB に Integration を接続

1. 対象のデータベースを開く
2. 右上の "..." メニューをクリック
3. "Add connections" を選択
4. 作成した Integration を選択

### 4. Database ID の取得

1. 対象のデータベースを開く
2. URL から Database ID をコピー
   - 例: `https://www.notion.so/username/[DATABASE_ID]?v=...`
   - `[DATABASE_ID]` の部分（32文字の英数字）

### 5. .env ファイルの作成

```bash
cp .env.example .env
```

`.env` を編集:

```bash
NOTION_API_KEY=your_internal_integration_token_here
NOTION_DATABASE_ID=your_database_id_here
GOOGLE_CALENDAR_ID=primary  # またはメールアドレス
EXECUTION_DATE=  # 空欄で今日の日付、または "2026-03-17" の形式で指定
```

## 実行

```bash
python main.py
```

## スケジュールルール

**時間割:**
- 09:00 - 10:00: 🐸 カエル（朝イチ1時間）
- 10:00 - 12:00: 🔥 集中（午前中2時間）
- 13:00 - 17:00: 🤖 作業（午後4時間）
- 17:00 - 18:00: 雑務（残った細かなタスク）

**並び替え優先順位:**
1. 総合優先度（高 > 中 > 弱、締切迫る > 締切遠い）
2. 締切日（近い順）
3. タスクタイプ（カエル > 集中 > 作業）

## Notion DB のプロパティ構造

| プロパティ名 | 種類 | 設定内容 |
|------------|------|---------|
| タスク名 | タイトル | - |
| タスクタイプ | セレクト | 🐸 カエル / 🔥 集中 / 🤖 作業 |
| 優先度 | セレクト | 高 / 中 / 弱 |
| 締切日 | 日付 | 日付のみ |
| 実行日時 | 日付 | 開始〜終了の時刻を含む |
| ステータス | セレクト | 未着手 / 進行中 / 完了 |

## TODO

- [ ] Google Calendar API の認証実装（OAuth 2.0）
- [ ] Google Calendar からの既存予定取得
- [ ] 既存予定を避けてスケジューリング
