"""
GTD専用のNotionデータベース構造を作成するスクリプト

GTDワークフローに最適化されたデータベースとビューを構築します
"""

import os
from notion_client import Client
from dotenv import load_dotenv

load_dotenv()

def create_gtd_database():
    """
    GTD用のデータベースを作成
    """
    notion = Client(auth=os.getenv("NOTION_API_KEY"))

    # 親ページ（ワークスペース）の取得または作成
    print("📁 GTDワークスペースの作成...")

    # データベースのプロパティ定義
    database_properties = {
        "名前": {
            "title": {
                "text": {}
            }
        },
        "ステータス": {
            "select": {
                "options": [
                    {"name": "インデックス", "color": "gray"},
                    {"name": "ドラフト", "color": "brown"},
                    {"name": "アクション待ち", "color": "orange"},
                    {"name": "プロジェクト", "color": "blue"},
                    {"name": "タスク", "color": "green"},
                    {"name": "進行中", "color": "blue"},
                    {"name": "完了", "color": "gray"},
                ],
                "default": "インデックス"
            }
        },
        "GTDステージ": {
            "select": {
                "options": [
                    {"name": "インボックス", "color": "gray"},
                    {"name": "処理中", "color": "orange"},
                    {"name": "整理済み", "color": "green"},
                    {"name": "実行中", "color": "blue"},
                    {"name": "完了", "color": "gray"},
                ]
            }
        },
        "優先度": {
            "select": {
                "options": [
                    {"name": "高", "color": "red"},
                    {"name": "中", "color": "yellow"},
                    {"name": "弱", "color": "gray"},
                ],
                "default": "弱"
            }
        },
        "タスクタイプ": {
            "select": {
                "options": [
                    {"name": "カエル", "color": "red"},
                    {"name": "集中", "color": "orange"},
                    {"name": "作業", "color": "blue"},
                ],
                "default": "作業"
            }
        },
        "締切日": {
            "date": {}
        },
        "見積時間": {
            "number": {
                "format": "number",
                "default": 1
            }
        },
        "実行日時": {
            "date": {}
        },
        "完了日": {
            "date": {}
        },
        "コンテキスト": {
            "multi_select": {
                "options": [
                    {"name": "家", "color": "blue"},
                    {"name": "オフィス", "color": "green"},
                    {"name": "外出中", "color": "orange"},
                    {"name": "PC", "color": "gray"},
                    {"name": "スマホ", "color": "purple"},
                ]
            }
        },
        "エネルギー": {
            "select": {
                "options": [
                    {"name": "高エネルギー", "color": "red"},
                    {"name": "中エネルギー", "color": "yellow"},
                    {"name": "低エネルギー", "color": "gray"},
                ]
            }
        },
        "親タスク": {
            "relation": {
                "database_id": "",  # 自己参照、作成後に更新
                "single_property": {}
            }
        },
        "サブタスク": {
            "relation": {
                "database_id": "",  # 自己参照、作成後に更新
                "rollup": {
                    "type": "array",
                    "relation_property_name": "親タスク",
                    "array_property_name": "名前"
                }
            }
        },
        "メモ": {
            "rich_text": {}
        },
        "作成日": {
            "created_time": {}
        }
    }

    # タイトルと説明
    database_title = "📋 GTDタスクマネージャー"
    database_description = "Getting Things Doneワークフロー用の統合タスク管理システム"

    print(f"\n✅ データベース構造が設計されました: {database_title}")
    print(f"   プロパティ数: {len(database_properties)}")

    # 環境変数に保存するデータベースID（手動で作成した後に入力）
    print("\n📝 次のステップ:")
    print("1. Notionで新しいデータベースを手動で作成")
    print("2. 上記のプロパティ構造を適用")
    print("3. データベースIDを .env に保存:")
    print("   NOTION_GTD_DATABASE_ID=your_database_id_here")

    return database_properties


def print_view_configurations():
    """
    GTDワークフロー用のビュー設定を出力
    """
    print("\n" + "="*60)
    print("🎨 GTD専用ビュー設定")
    print("="*60)

    views = {
        "📥 インボックス": {
            "filter": {
                "and": [
                    {
                        "property": "GTDステージ",
                        "select": {
                            "equals": "インボックス"
                        }
                    },
                    {
                        "property": "ステータス",
                        "select": {
                            "does_not_equal": "完了"
                        }
                    }
                ]
            },
            "sorts": [
                {
                    "property": "作成日",
                    "direction": "descending"
                }
            ],
            "visible_properties": ["名前", "メモ", "作成日", "コンテキスト"],
            "description": "すべての未処理タスクをここに集約"
        },

        "📝 ドラフト": {
            "filter": {
                "and": [
                    {
                        "property": "GTDステージ",
                        "select": {
                            "equals": "処理中"
                        }
                    },
                    {
                        "property": "ステータス",
                        "select": {
                            "equals": "ドラフト"
                        }
                    }
                ]
            },
            "visible_properties": ["名前", "メモ", "優先度", "見積時間", "締切日"],
            "description": "整理・分析中のタスク"
        },

        "🎯 プロジェクト": {
            "filter": {
                "property": "ステータス",
                "select": {
                    "equals": "プロジェクト"
                }
            },
            "sorts": [
                {
                    "property": "優先度",
                    "direction": "descending"
                }
            ],
            "visible_properties": ["名前", "メモ", "優先度", "締切日", "サブタスク"],
            "description": "複数のアクションを含むプロジェクト"
        },

        "⚡ 今やるべきこと": {
            "filter": {
                "and": [
                    {
                        "property": "ステータス",
                        "select": {
                            "equals": "タスク"
                        }
                    },
                    {
                        "property": "実行日時",
                        "date": {
                            "is_not_empty": True
                        }
                    },
                    {
                        "or": [
                            {
                                "property": "ステータス",
                                "select": {
                                    "equals": "進行中"
                                }
                            },
                            {
                                "property": "実行日時",
                                "date": {
                                    "on_or_before": "today"
                                }
                            }
                        ]
                    }
                ]
            },
            "sorts": [
                {
                    "property": "実行日時",
                    "direction": "ascending"
                },
                {
                    "property": "優先度",
                    "direction": "descending"
                }
            ],
            "visible_properties": ["名前", "実行日時", "優先度", "見積時間", "タスクタイプ", "締切日"],
            "description": "今日やるべきタスク（スケジューラーにより自動設定）"
        },

        "📅 予定されたタスク": {
            "filter": {
                "and": [
                    {
                        "property": "ステータス",
                        "select": {
                            "does_not_equal": "完了"
                        }
                    },
                    {
                        "property": "実行日時",
                        "date": {
                            "is_not_empty": True
                        }
                    },
                    {
                        "property": "実行日時",
                        "date": {
                            "after": "today"
                        }
                    }
                ]
            },
            "sorts": [
                {
                    "property": "実行日時",
                    "direction": "ascending"
                }
            ],
            "visible_properties": ["名前", "実行日時", "優先度", "見積時間", "締切日"],
            "description": "未来にスケジュールされたタスク"
        },

        "🔧 タスク一覧": {
            "filter": {
                "and": [
                    {
                        "property": "ステータス",
                        "select": {
                            "in": ["タスク", "進行中"]
                        }
                    },
                    {
                        "property": "実行日時",
                        "date": {
                            "is_empty": True
                        }
                    }
                ]
            },
            "sorts": [
                {
                    "property": "優先度",
                    "direction": "descending"
                },
                {
                    "property": "締切日",
                    "direction": "ascending"
                }
            ],
            "visible_properties": ["名前", "優先度", "見積時間", "締切日", "タスクタイプ", "エネルギー"],
            "description": "スケジュール待ちのタスク"
        },

        "✅ 完了ログ": {
            "filter": {
                "property": "ステータス",
                "select": {
                    "equals": "完了"
                }
            },
            "sorts": [
                {
                    "property": "完了日",
                    "direction": "descending"
                }
            ],
            "visible_properties": ["名前", "完了日", "見積時間", "タスクタイプ"],
            "description": "完了したタスクの記録"
        },

        "⏰ アクション待ち": {
            "filter": {
                "property": "ステータス",
                "select": {
                    "equals": "アクション待ち"
                }
            },
            "visible_properties": ["名前", "メモ", "締切日"],
            "description": "外部要因を待っているタスク"
        }
    }

    for view_name, config in views.items():
        print(f"\n【{view_name}】")
        print(f"  説明: {config['description']}")
        print(f"  表示プロパティ: {', '.join(config['visible_properties'])}")
        if 'sorts' in config:
            for sort in config['sorts']:
                print(f"  ソート: {sort['property']} ({sort['direction']})")

    print("\n" + "="*60)
    print("💡 GTDワークフローの使い方:")
    print("="*60)
    print("""
1. 📥 インボックス (Inbox)
   - 新しいタスク・アイデアをすべてここに追加
   - 定期的（1日1回以上）に「処理中」に移動

2. 📝 ドラフト (Draft)
   - タスクを分析・整理
   - 具体的なアクションに分解
   - 必要に応じてプロジェクトに変換

3. 🎯 プロジェクト (Projects)
   - 複数の関連タスクを管理
   - サブタスクを作成して階層化

4. ⚡ 今やるべきこと (Do Now)
   - スケジューラーが自動設定
   - 今日実行すべきタスクが表示される

5. 🔧 タスク一覧 (Task List)
   - スケジュール待ちの単発タスク
   - 優先度順に表示

6. ✅ 完了ログ (Completed)
   - 完了したタスクの記録
   - 振り返り・分析に使用

7. ⏰ アクション待ち (Waiting For)
   - 他者の返信を待つ等、外部要因に依存するタスク
    """)


def main():
    print("="*60)
    print("🚀 GTDデータベース構築ツール")
    print("="*60)

    # データベース構造の設計
    properties = create_gtd_database()

    # ビュー設定の表示
    print_view_configurations()

    print("\n" + "="*60)
    print("📚 追加リソース:")
    print("="*60)
    print("""
• Getting Things Done (GTD) 公式ガイド:
  https://gettingthingsdone.com/

• Notion API ドキュメント:
  https://developers.notion.com/reference

• 次のステップ:
  1. 上記の構造でNotionデータベースを作成
  2. .env ファイルに NOTION_GTD_DATABASE_ID を追加
  3. main.py を更新してGTDワークフローに対応
    """)


if __name__ == "__main__":
    main()
