import os
import datetime
import requests
from typing import List, Dict, Any, Tuple
from icalendar import Calendar
from notion_client import Client
from dotenv import load_dotenv

# 環境変数の読み込み
load_dotenv()

# 1日の稼働時間設定
DAILY_WORK_HOURS = {
    "morning": {"start": datetime.time(7, 0), "end": datetime.time(12, 0), "hours": 5},
    "afternoon": {"start": datetime.time(13, 0), "end": datetime.time(18, 0), "hours": 5},
    "total_hours": 10
}


def get_google_calendar_events(start_date: datetime.date, end_date: datetime.date) -> List[Tuple[datetime.datetime, datetime.datetime]]:
    """
    Google Calendar から指定された期間の予定を取得する（ICAL URL 使用）
    """
    ical_url = os.getenv("GOOGLE_CALENDAR_ICAL_URL")

    if not ical_url:
        return []

    try:
        response = requests.get(ical_url)
        response.raise_for_status()

        calendar = Calendar.from_ical(response.text)
        events = []

        for component in calendar.walk():
            if component.name == "VEVENT":
                start = component.get('dtstart')
                end = component.get('dtend')

                if start and end:
                    if hasattr(start, 'dt'):
                        start_dt = start.dt
                    else:
                        start_dt = datetime.datetime.combine(start, datetime.time.min)

                    if hasattr(end, 'dt'):
                        end_dt = end.dt
                    else:
                        end_dt = datetime.datetime.combine(end, datetime.time.min)

                    # 終日の予定（VALUE=DATE）をスキップ
                    if isinstance(start_dt, datetime.date) and not isinstance(start_dt, datetime.datetime):
                        continue
                    if isinstance(end_dt, datetime.date) and not isinstance(end_dt, datetime.datetime):
                        continue

                    # タイムゾーン情報を削除
                    if start_dt.tzinfo is not None:
                        start_dt = start_dt.replace(tzinfo=None)
                    if end_dt.tzinfo is not None:
                        end_dt = end_dt.replace(tzinfo=None)

                    if start_dt.date() >= start_date and start_dt.date() <= end_date:
                        events.append((start_dt, end_dt))

        return events

    except Exception as e:
        print(f"❌ Google Calendar の取得に失敗: {e}")
        return []


def sort_tasks_for_scheduling(notion_tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Notionから取得したタスクを、優先度・締切・タスクタイプに基づいて並び替える
    """
    today = datetime.date.today()
    processed_tasks = []

    for task in notion_tasks:
        properties = task.get("properties", {})

        # タスク名の取得
        title_prop = properties.get("名前", properties.get("Name", {}))
        task_name = title_prop.get("title", [{}])[0].get("plain_text", "Untitled")

        # 優先度のスコア化
        priority_prop = properties.get("優先度", {})
        priority_str = priority_prop.get("select", {}).get("name", "弱")
        priority_map = {"高": 3, "中": 2, "弱": 1}
        manual_score = priority_map.get(priority_str, 1)

        # 締切日のスコア化
        deadline_prop = properties.get("締切日", {})
        deadline_date = None

        if deadline_prop.get("date"):
            deadline_str = deadline_prop["date"].get("start", "")
            if deadline_str:
                if "T" not in deadline_str:
                    deadline_date = datetime.datetime.strptime(deadline_str, "%Y-%m-%d").date()
                else:
                    deadline_date = datetime.datetime.strptime(deadline_str[:10], "%Y-%m-%d").date()

        if deadline_date:
            days_left = (deadline_date - today).days
            if days_left <= 3:
                deadline_score = 3
            elif days_left <= 7:
                deadline_score = 2
            else:
                deadline_score = 1
        else:
            deadline_score = 1
            deadline_date = datetime.date.max

        final_score = max(manual_score, deadline_score)

        # タスクタイプのスコア化
        type_prop = properties.get("タスクタイプ", {})
        type_str = type_prop.get("select", {}).get("name", "作業")
        type_map = {"カエル": 1, "集中": 2, "作業": 3}
        type_score = type_map.get(type_str, 3)

        # 見積時間の取得（単位: 分）
        estimate_prop = properties.get("min", {})
        estimate_minutes = int(estimate_prop.get("number", 60))  # デフォルト60分

        # ステータスの確認
        status_prop = properties.get("ステータス", {})
        if "status" in status_prop:
            status_str = status_prop.get("status", {}).get("name", "未着手")
        else:
            status_str = status_prop.get("select", {}).get("name", "未着手")

        task["_task_name"] = task_name
        task["_final_score"] = final_score
        task["_deadline_date"] = deadline_date
        task["_type_score"] = type_score
        task["_estimate_minutes"] = estimate_minutes
        task["_status"] = status_str
        task["_type_name"] = type_str

        processed_tasks.append(task)

    # 完了タスクを除外
    active_tasks = [t for t in processed_tasks if t["_status"] != "完了"]

    sorted_tasks = sorted(
        active_tasks,
        key=lambda x: (
            -x["_final_score"],
            x["_deadline_date"],
            x["_type_score"]
        )
    )

    return sorted_tasks


def calculate_available_minutes(target_date: datetime.date, google_events: List[Tuple[datetime.datetime, datetime.datetime]]) -> int:
    """
    指定された日の実際の空き時間（分）を計算する

    稼働時間:
    - 07:00-12:00 (5時間 = 300分)
    - 13:00-18:00 (5時間 = 300分)
    - 合計: 10時間 = 600分

    Google Calendar のイベント時間を引いて、実際の空き時間を返す
    """
    # 稼働時間の定義
    work_start_morning = datetime.datetime.combine(target_date, DAILY_WORK_HOURS["morning"]["start"])
    work_end_morning = datetime.datetime.combine(target_date, DAILY_WORK_HOURS["morning"]["end"])
    work_start_afternoon = datetime.datetime.combine(target_date, DAILY_WORK_HOURS["afternoon"]["start"])
    work_end_afternoon = datetime.datetime.combine(target_date, DAILY_WORK_HOURS["afternoon"]["end"])

    total_work_minutes = DAILY_WORK_HOURS["total_hours"] * 60  # 600分

    # Google Calendar のイベント時間を計算（稼働時間内のみ）
    event_minutes = 0

    for event_start, event_end in google_events:
        # target_date のイベントのみを考慮
        event_date = event_start.date()

        if event_date != target_date:
            continue  # 別の日のイベントはスキップ

        # イベントが稼働時間と重なる部分のみ計算
        event_work_start = max(event_start, work_start_morning)
        event_work_end = min(event_end, work_end_afternoon)

        if event_work_start < event_work_end:
            # 重なり時間（分）
            overlap_minutes = int((event_work_end - event_work_start).total_seconds() / 60)
            event_minutes += overlap_minutes

    available_minutes = total_work_minutes - event_minutes

    return max(0, available_minutes)  # 負値にならないように


def select_daily_tasks(sorted_tasks: List[Dict[str, Any]], target_date: datetime.date, google_events: List[Tuple[datetime.datetime, datetime.datetime]], scheduled_task_ids: set) -> List[Dict[str, Any]]:
    """
    1日分のタスクを選別する（優先順位ベース）

    ルール:
    - 締切が target_date のタスクは絶対含める
    - 1日の実際の空き時間（Google Calendar考慮済み）に収まるように選別
    - 優先度順に並べ替え済みのタスクリストから選ぶ
    - 既にスケジュールされたタスクは除外
    """
    selected_tasks = []
    total_minutes = 0

    # 実際の空き時間を計算
    available_minutes = calculate_available_minutes(target_date, google_events)

    print(f"🔍 {target_date.strftime('%m/%d')}: 締切チェック開始 (空き{available_minutes/60:.1f}h)")

    # 第1パス: 締切が target_date のタスクを絶対含める
    for task in sorted_tasks:
        task_id = task.get("id")
        task_name = task.get("_task_name", "Unknown")
        deadline_date = task.get("_deadline_date")
        estimate_minutes = task.get("_estimate_minutes", 60)

        if task_id in scheduled_task_ids:
            print(f"  ⊗ {task_name}: 既にスケジュール済み")
            continue

        if deadline_date == target_date:
            print(f"  ✓ {task_name}: 締切{target_date}")
            selected_tasks.append(task)
            # scheduled_task_ids には追加しない（スケジュール処理の後で追加）
            total_minutes += estimate_minutes

    # 第2パス: 残りの時間で、優先度順にタスクを追加
    for task in sorted_tasks:
        task_id = task.get("id")
        if task_id in scheduled_task_ids:
            continue  # 既にスケジュール済み

        task_name = task.get("_task_name", "Unknown")
        estimate_minutes = task.get("_estimate_minutes", 60)

        if total_minutes + estimate_minutes <= available_minutes:
            print(f"  + {task_name}: 優先度{task.get('_final_score', 1)} ({estimate_minutes}m)")
            selected_tasks.append(task)
            # scheduled_task_ids には追加しない（スケジュール処理の後で追加）
            total_minutes += estimate_minutes
        else:
            break  # 時間枠いっぱい

    print(f"📊 {target_date.strftime('%m/%d')}: {len(selected_tasks)} 件選択 / 空き{available_minutes/60:.1f}h / 使用{total_minutes/60:.1f}h")
    return selected_tasks


def calculate_time_slots(sorted_tasks: List[Dict[str, Any]], start_date: datetime.date, google_events: List[Tuple[datetime.datetime, datetime.datetime]], max_days: int = 3) -> List[Dict[str, Any]]:
    """
    タイムボクシングで時間を割り当てる（Google Calendar 優先、優先度高いタスクは枠超えOK）

    各日ごとにタスクを選別してからスケジュールする
    """
    all_scheduled_tasks = []
    scheduled_task_ids = set()

    time_slots = [
        (datetime.time(7, 0), datetime.time(12, 0), "午前中"),
        (datetime.time(13, 0), datetime.time(18, 0), "午後"),
    ]

    now = datetime.datetime.now()

    # 各日ごとにタスクを選別してスケジュール
    for day_offset in range(max_days):
        current_date = start_date + datetime.timedelta(days=day_offset)

        # その日のタスクを選別（実際の空き時間を考慮）
        daily_tasks = select_daily_tasks(sorted_tasks, current_date, google_events, scheduled_task_ids)

        # 選ばれたタスクをスケジュール
        for task in daily_tasks:
            task_type = task.get("properties", {}).get("タスクタイプ", {}).get("select", {}).get("name", "作業")
            task_name = task.get("_task_name", "Unnamed")
            estimate_minutes = task.get("_estimate_minutes", 60)
            final_score = task.get("_final_score", 1)

            scheduled = False

            # 各枠に優先度スコアをつけて、良い順に試す
            slot_candidates = []

            for slot_start, slot_end, slot_type in time_slots:
                slot_start_dt = datetime.datetime.combine(current_date, slot_start)
                slot_end_dt = datetime.datetime.combine(current_date, slot_end)

                # 枠の開始時刻が現在時刻より前の場合、現在時刻から開始するように調整
                # ただし、枠自体が完全に過去の場合はスキップ
                if slot_end_dt <= now:
                    continue

                # 枠の開始時刻が現在時刻より前でも、枠の終了時刻が未来ならOK
                # （例: 現在20:43、枠19:00-20:00はダメ、枠19:00-21:00はOK）

                # 優先度スコアを計算
                slot_preference_score = 1  # デフォルト

                if final_score < 3:  # 優先度中・低
                    if task_type == "カエル":
                        if slot_start.hour < 9:
                            slot_preference_score = 3  # 朝イチが一番良い
                        elif slot_start.hour < 12:
                            slot_preference_score = 2  # 午前中もOK
                        else:
                            slot_preference_score = 1  # 午後は後回し
                    elif task_type == "集中":
                        if slot_type == "午前中":
                            slot_preference_score = 3  # 午前中が一番良い
                        else:
                            slot_preference_score = 1  # 午後は後回し
                    elif task_type == "作業":
                        if slot_type == "午後":
                            slot_preference_score = 3  # 午後が一番良い
                        else:
                            slot_preference_score = 1  # 午前中は後回し

                slot_candidates.append((slot_preference_score, slot_start_dt, slot_end_dt, slot_type))

            # スコアの高い順にソート
            slot_candidates.sort(key=lambda x: -x[0])

            # 良い順に試す
            for slot_preference_score, slot_start_dt, slot_end_dt, slot_type in slot_candidates:
                # この枠の空いている時間を探す
                slot_start_dt_available = slot_start_dt

                # 既存スケジュールの終了時刻をチェックして、空いている開始時刻を探す
                for scheduled_task in all_scheduled_tasks:
                    scheduled_start = scheduled_task.get("_scheduled_start")
                    scheduled_end = scheduled_task.get("_scheduled_end")

                    if scheduled_start and scheduled_end:
                        # 同じ枠内の既存スケジュールの後ろに追加
                        if slot_start_dt <= scheduled_start < slot_end_dt:
                            slot_start_dt_available = max(slot_start_dt_available, scheduled_end)

                # Google Calendar イベントで埋まっている時間を避ける
                temp_start = slot_start_dt_available
                for event_start, event_end in google_events:
                    # このイベントと重なるかチェック
                    if not (event_end <= temp_start or event_start >= slot_end_dt):
                        # イベントの後ろから再開
                        temp_start = max(temp_start, event_end)

                slot_start_dt_available = temp_start

                # 現在時刻より前なら調整
                if slot_start_dt_available < now:
                    slot_start_dt_available = now

                # 枠の終了時刻を超えている場合はスキップ
                if slot_start_dt_available >= slot_end_dt:
                    continue

                # この枠を使う
                start_time = slot_start_dt_available

                # 見積時間を使用
                duration = datetime.timedelta(minutes=estimate_minutes)
                end_time = start_time + duration

                if end_time > slot_end_dt:
                    end_time = slot_end_dt

                task["_scheduled_start"] = start_time
                task["_scheduled_end"] = end_time
                all_scheduled_tasks.append(task)
                scheduled_task_ids.add(task.get("id"))  # スケジュール成功時にIDを追加
                scheduled = True
                print(f"✅ {task_name}: {current_date.strftime('%m/%d')} {start_time.strftime('%H:%M')}-{end_time.strftime('%H:%M')} ({task_type}, 優先度{final_score}, 枠優先{slot_preference_score})")
                break

            if not scheduled:
                print(f"⚠️  スケジュールできませんでした: {task_name}")

    return all_scheduled_tasks

    return scheduled_tasks


def clear_all_schedules(notion: Client, all_tasks: List[Dict[str, Any]]):
    """
    すべてのタスクの実行日時をクリアする
    """
    print("🗑️  既存のスケジュールをクリア中...")
    cleared_count = 0

    for task in all_tasks:
        task_id = task.get("id")
        task_name = task.get("properties", {}).get("名前", {}).get("title", [{}])[0].get("plain_text", "Unknown")

        # 既存の実行日時があるか確認
        existing_date = task.get("properties", {}).get("実行日時", {}).get("date")

        if existing_date:
            try:
                notion.pages.update(
                    page_id=task_id,
                    properties={
                        "実行日時": None  # Null でクリア
                    }
                )
                cleared_count += 1
            except Exception as e:
                print(f"❌ クリア失敗: {task_name} - {e}")

    print(f"✅ {cleared_count} 件のスケジュールをクリア")


def update_notion_with_schedule(notion: Client, tasks: List[Dict[str, Any]]):
    """
    Notion DB の実行日時プロパティを更新する
    """
    updated_count = 0
    skipped_count = 0

    for task in tasks:
        task_id = task.get("id")
        task_name = task.get("_task_name", "Unknown")
        start_time = task.get("_scheduled_start")
        end_time = task.get("_scheduled_end")

        if not start_time or not end_time:
            skipped_count += 1
            print(f"⏭️  スキップ: {task_name} (スケジュールされていません)")
            continue

        start_str = start_time.strftime("%Y-%m-%dT%H:%M:%S+09:00")
        end_str = end_time.strftime("%Y-%m-%dT%H:%M:%S+09:00")

        try:
            notion.pages.update(
                page_id=task_id,
                properties={
                    "実行日時": {
                        "date": {
                            "start": start_str,
                            "end": end_str
                        }
                    }
                }
            )
            updated_count += 1
        except Exception as e:
            print(f"❌ エラー: {task_name} - {e}")

    print(f"✅ {updated_count} 件更新 / {skipped_count} 件スキップ")


def main():
    """
    メイン処理
    """
    notion = Client(auth=os.getenv("NOTION_API_KEY"))
    database_id = os.getenv("NOTION_DATABASE_ID")

    if not database_id:
        print("❌ NOTION_DATABASE_ID が設定されていません")
        return

    # 現在時刻を取得
    now = datetime.datetime.now()
    start_date = now.date()

    print(f"\n📅 タスクスケジューラー - {start_date}")
    print(f"🕐 実行時刻: {now.strftime('%Y-%m-%d %H:%M')}")
    print("=" * 50)

    # 1. Notion からタスクを取得
    print("\n📥 Notion からタスクを取得中...")
    try:
        response = notion.databases.query(database_id=database_id)
        all_tasks = response.get("results", [])
        print(f"✅ {len(all_tasks)} 件のタスクを取得")
    except Exception as e:
        print(f"❌ タスクの取得に失敗: {e}")
        return

    # 2. タスクを並び替え
    print("\n🔄 タスクを並び替え中...")
    sorted_tasks = sort_tasks_for_scheduling(all_tasks)

    # 3. Google Calendar から既存の予定を取得（3日分）
    print("\n📅 Google Calendar から予定を取得中...")
    end_date = start_date + datetime.timedelta(days=3)
    google_events = get_google_calendar_events(start_date - datetime.timedelta(days=3), end_date)
    print(f"✅ {len(google_events)} 件の予定を取得")

    # 4. すべての既存スケジュールをクリア
    clear_all_schedules(notion, all_tasks)

    # 5. タイムボクシングでスケジュール（3日分、各日の空き時間を考慮）
    print("\n⏰ タイムボクシングで時間割り当て中（3日分）...")
    scheduled_tasks = calculate_time_slots(sorted_tasks, start_date, google_events, max_days=3)

    # 5. Notion DB を更新
    print("\n💾 Notion DB を更新中...")
    update_notion_with_schedule(notion, scheduled_tasks)

    print("\n✅ 完了！")


if __name__ == "__main__":
    main()
