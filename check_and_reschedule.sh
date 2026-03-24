#!/bin/bash

# 定期チェック用スクリプト
# launchd から実行される

# ワーキングディレクトリに移動
cd /Users/ryuseisuda/Desktop/workspace/task-scheduler

# Python キャッシュをクリア
find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
find . -name "*.pyc" -delete 2>/dev/null

# 仮想環境をアクティベート
source venv/bin/activate

# ログファイルの設定
LOG_FILE="scheduler.log"
TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')

# ログに出力
echo "========================================" >> "$LOG_FILE"
echo "[$TIMESTAMP] タスクスケジューラー実行開始" >> "$LOG_FILE"

# メインスクリプトを実行（ログも残す）
/Users/ryuseisuda/Desktop/workspace/task-scheduler/venv/bin/python main.py >> "$LOG_FILE" 2>&1

# 完了ログ
TIMESTAMP_END=$(date '+%Y-%m-%d %H:%M:%S')
echo "[$TIMESTAMP_END] タスクスケジューラー実行完了" >> "$LOG_FILE"
echo "" >> "$LOG_FILE"
