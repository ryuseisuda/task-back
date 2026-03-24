"""
GTDダッシュボード - Notionからデータを取得して見やすいUIを表示
"""

import os
import json
from datetime import datetime, date, timedelta
from notion_client import Client
from dotenv import load_dotenv

load_dotenv()

class GTDDashboard:
    def __init__(self):
        self.notion = Client(auth=os.getenv("NOTION_API_KEY"))
        self.task_db_id = os.getenv("NOTION_DATABASE_ID")  # task DB
        self.project_db_id = os.getenv("NOTION_PROJECT_DATABASE_ID")  # project DB

    def fetch_tasks(self):
        """タスクをすべて取得"""
        tasks = []
        has_more = True
        start_cursor = None

        while has_more:
            response = self.notion.databases.query(
                database_id=self.task_db_id,
                start_cursor=start_cursor
            )
            tasks.extend(response.get("results", []))
            has_more = response.get("has_more", False)
            start_cursor = response.get("next_cursor")

        return self._process_tasks(tasks)

    def fetch_projects(self):
        """プロジェクトをすべて取得"""
        if not self.project_db_id:
            return []

        projects = []
        has_more = True
        start_cursor = None

        while has_more:
            response = self.notion.databases.query(
                database_id=self.project_db_id,
                start_cursor=start_cursor
            )
            projects.extend(response.get("results", []))
            has_more = response.get("has_more", False)
            start_cursor = response.get("next_cursor")

        return self._process_projects(projects)

    def _process_tasks(self, tasks):
        """タスクデータを整形"""
        processed = []

        for task in tasks:
            properties = task.get("properties", {})

            # 名前
            title_prop = properties.get("名前", properties.get("Name", {}))
            name = title_prop.get("title", [{}])[0].get("plain_text", "Unnamed")

            # ステータス
            status_prop = properties.get("ステータス", {})
            if "status" in status_prop:
                status = status_prop.get("status", {}).get("name", "未着手")
            else:
                status = status_prop.get("select", {}).get("name", "未着手")

            # 優先度
            priority = properties.get("優先度", {}).get("select", {}).get("name", "弱")

            # 締切日
            deadline = None
            deadline_prop = properties.get("締切日", {})
            if deadline_prop.get("date"):
                deadline_str = deadline_prop["date"].get("start", "")
                if deadline_str:
                    try:
                        if "T" not in deadline_str:
                            deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
                        else:
                            deadline = datetime.strptime(deadline_str[:10], "%Y-%m-%d").date()
                    except:
                        pass

            # 見積時間
            estimate = properties.get("見積時間", {}).get("number", 1)

            # タスクタイプ
            task_type = properties.get("タスクタイプ", {}).get("select", {}).get("name", "作業")

            # 実行日時
            scheduled = None
            scheduled_prop = properties.get("実行日時", {})
            if scheduled_prop.get("date"):
                scheduled_str = scheduled_prop["date"].get("start", "")
                if scheduled_str:
                    try:
                        scheduled = datetime.fromisoformat(scheduled_str.replace("+09:00", ""))
                    except:
                        pass

            processed.append({
                "id": task.get("id"),
                "name": name,
                "status": status,
                "priority": priority,
                "deadline": deadline,
                "estimate": estimate,
                "task_type": task_type,
                "scheduled": scheduled,
                "url": task.get("url")
            })

        return processed

    def _process_projects(self, projects):
        """プロジェクトデータを整形"""
        processed = []

        for project in projects:
            properties = project.get("properties", {})

            # 名前
            title_prop = properties.get("名前", properties.get("Name", {}))
            name = title_prop.get("title", [{}])[0].get("plain_text", "Unnamed")

            # ステータス
            status_prop = properties.get("ステータス", {})
            if "status" in status_prop:
                status = status_prop.get("status", {}).get("name", "未着手")
            else:
                status = status_prop.get("select", {}).get("name", "未着手")

            # 締切日
            deadline = None
            deadline_prop = properties.get("締切日", {})
            if deadline_prop.get("date"):
                deadline_str = deadline_prop["date"].get("start", "")
                if deadline_str:
                    try:
                        if "T" not in deadline_str:
                            deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
                        else:
                            deadline = datetime.strptime(deadline_str[:10], "%Y-%m-%d").date()
                    except:
                        pass

            processed.append({
                "id": project.get("id"),
                "name": name,
                "status": status,
                "deadline": deadline,
                "url": project.get("url")
            })

        return processed

    def render_dashboard(self):
        """ダッシュボードをレンダリング"""
        tasks = self.fetch_tasks()
        projects = self.fetch_projects()

        today = date.today()
        now = datetime.now()

        print("\n" + "="*100)
        print("📊 GTD ダッシュボード".center(100))
        print(f"🕐 {now.strftime('%Y-%m-%d %H:%M')}".center(100))
        print("="*100)

        # セクション1: 今日のスケジュール
        print("\n📅 今日のスケジュール")
        print("-"*100)

        today_tasks = [t for t in tasks if t["scheduled"] and t["scheduled"].date() == today]
        today_tasks.sort(key=lambda x: x["scheduled"])

        if not today_tasks:
            print("  📭 今日のスケジュールはありません")
        else:
            for task in today_tasks:
                start = task["scheduled"]
                end = start + timedelta(hours=task["estimate"])
                time_range = f"{start.strftime('%H:%M')} - {end.strftime('%H:%M')}"

                type_emoji = {"カエル": "🐸", "集中": "🎯", "作業": "🔧"}.get(task["task_type"], "📋")

                print(f"  {time_range} | {type_emoji} {task['name']} ({task['estimate']}h)")

        # セクション2: インボックス（未処理タスク）
        print("\n📥 インボックス (未処理タスク)")
        print("-"*100)

        inbox_tasks = [t for t in tasks if t["status"] == "未着手" and not t["scheduled"]]

        if not inbox_tasks:
            print("  ✅ インボックスは空です")
        else:
            for i, task in enumerate(inbox_tasks[:10], 1):
                priority_emoji = {"高": "🔴", "中": "🟡", "弱": "⚪"}.get(task["priority"], "⚪")
                deadline_str = task["deadline"].strftime('%m/%d') if task["deadline"] else "なし"
                print(f"  {i}. {priority_emoji} {task['name']} (締切: {deadline_str})")

            if len(inbox_tasks) > 10:
                print(f"  ... 他 {len(inbox_tasks) - 10} 件")

        # セクション3: プロジェクト状況
        if projects:
            print("\n🎯 プロジェクト")
            print("-"*100)

            for project in projects[:5]:
                status_emoji = {"完了": "✅", "進行中": "🔄", "未着手": "📝"}.get(project["status"], "📋")
                deadline_str = project["deadline"].strftime('%m/%d') if project["deadline"] else "なし"
                print(f"  {status_emoji} {project['name']} (締切: {deadline_str})")

            if len(projects) > 5:
                print(f"  ... 他 {len(projects) - 5} 件")

        # セクション4: 今後3日分の予定
        print("\n📅 今後3日の予定")
        print("-"*100)

        for day_offset in range(3):
            target_date = today + timedelta(days=day_offset)
            day_tasks = [t for t in tasks if t["scheduled"] and t["scheduled"].date() == target_date]
            day_tasks.sort(key=lambda x: x["scheduled"])

            if day_offset == 0:
                date_label = "📆 今日"
            elif day_offset == 1:
                date_label = "📆 明日"
            else:
                date_label = f"📆 {target_date.strftime('%m/%d')}"

            total_hours = sum(t["estimate"] for t in day_tasks)

            print(f"\n  {date_label}: {len(day_tasks)}件 / {total_hours:.1f}h")

            for task in day_tasks[:3]:
                start = task["scheduled"]
                type_emoji = {"カエル": "🐸", "集中": "🎯", "作業": "🔧"}.get(task["task_type"], "📋")
                print(f"     • {start.strftime('%H:%M')} {type_emoji} {task['name']}")

            if len(day_tasks) > 3:
                print(f"     ... 他 {len(day_tasks) - 3} 件")

        # セクション5: 優先度高のタスク
        print("\n🔥 優先度: 高")
        print("-"*100)

        high_priority = [t for t in tasks if t["priority"] == "高" and t["status"] != "完了" and not t["scheduled"]]

        if not high_priority:
            print("  ✅ 優先度「高」のタスクはありません")
        else:
            for i, task in enumerate(high_priority[:5], 1):
                deadline_str = task["deadline"].strftime('%m/%d') if task["deadline"] else "なし"
                print(f"  {i}. {task['name']} (締切: {deadline_str})")

        # セクション6: 統計
        print("\n📊 統計")
        print("-"*100)

        status_counts = {}
        for task in tasks:
            status = task["status"]
            status_counts[status] = status_counts.get(status, 0) + 1

        for status, count in sorted(status_counts.items(), key=lambda x: -x[1]):
            status_emoji = {"完了": "✅", "進行中": "🔄", "未着手": "📝"}.get(status, "📋")
            print(f"  {status_emoji} {status}: {count}件")

        print(f"\n  🔧 総タスク数: {len(tasks)}件")
        print(f"  🎯 プロジェクト数: {len(projects)}件")
        print(f"  ⏰ スケジュール済み: {len([t for t in tasks if t['scheduled']])}件")

        print("\n" + "="*100)


def main():
    dashboard = GTDDashboard()
    dashboard.render_dashboard()


if __name__ == "__main__":
    main()
