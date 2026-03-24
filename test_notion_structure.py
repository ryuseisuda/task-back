"""
Notionデータベースの構造を確認するテストスクリプト
"""

import os
import json
from notion_client import Client
from dotenv import load_dotenv

load_dotenv()

notion = Client(auth=os.getenv("NOTION_API_KEY"))

# データベースID
# 注意: これは古い内部インテグレーションのDB IDです。
# OAuthを使用するユーザーの場合、各自のユーザー固有のDB IDに更新してください。
DATABASES = {
    "task": "3251b9ed85e580d5bc94cc2cc1a5fe75",  # 古いDB ID - 要更新
    "project": "3271b9ed85e580549b5de4e4c1e411e4",  # 古いDB ID - 要更新
    "inbox": "3271b9ed85e580419567c9b18617e203",  # 古いDB ID - 要更新
}


def inspect_database(db_name: str, db_id: str):
    """データベースの構造を確認"""
    print(f"\n{'='*80}")
    print(f"📊 {db_name.upper()} データベース")
    print(f"{'='*80}")
    print(f"Database ID: {db_id}")

    try:
        # データベース情報を取得
        db_info = notion.databases.retrieve(db_id)

        print(f"\n📋 データベースタイトル:")
        title = db_info["title"]
        if title:
            print(f"   {title[0]['plain_text'] if title else 'No title'}")

        print(f"\n🔧 プロパティ一覧:")
        properties = db_info["properties"]
        for prop_name, prop_data in properties.items():
            prop_type = prop_data["type"]
            print(f"   • {prop_name} ({prop_type})")

        # 最初の数件のデータを取得
        print(f"\n📄 データサンプル (最初の3件):")
        response = notion.databases.query(db_id)
        results = response.get("results", [])

        if not results:
            print("   ⚠️  データがありません")
            return

        for i, item in enumerate(results[:3], 1):
            print(f"\n   【アイテム {i}】")
            print(f"   ID: {item['id']}")
            print(f"   URL: {item.get('url', 'N/A')}")

            properties = item.get("properties", {})
            print(f"   プロパティ:")

            for prop_name, prop_value in properties.items():
                prop_type = prop_value["type"]

                # タイプに応じて値を取得
                if prop_type == "title":
                    value = prop_value.get("title", [{}])[0].get("plain_text", "")
                elif prop_type == "rich_text":
                    value = prop_value.get("rich_text", [{}])[0].get("plain_text", "")
                elif prop_type == "select":
                    value = prop_value.get("select", {}).get("name", "")
                elif prop_type == "status":
                    value = prop_value.get("status", {}).get("name", "")
                elif prop_type == "date":
                    value = prop_value.get("date", {}).get("start", "")
                elif prop_type == "number":
                    value = prop_value.get("number", "")
                elif prop_type == "checkbox":
                    value = prop_value.get("checkbox", False)
                else:
                    value = f"[{prop_type}]"

                print(f"      - {prop_name}: {value}")

        print(f"\n✅ 総件数: {len(results)}件取得")

    except Exception as e:
        print(f"\n❌ エラー: {e}")
        import traceback
        traceback.print_exc()


def main():
    print("🔍 Notionデータベース構造確認")
    print("="*80)

    # 各データベースを確認
    for db_name, db_id in DATABASES.items():
        inspect_database(db_name, db_id)

    print(f"\n{'='*80}")
    print("✅ 確認完了")
    print("="*80)


if __name__ == "__main__":
    main()
