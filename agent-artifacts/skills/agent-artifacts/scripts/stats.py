"""Analyze an export_artifacts gzip CSV file.

Usage:
    python3 stats.py summary <export_file> [--users U1,U2] [--top N]
    python3 stats.py items   <export_file> <items.md> [--users U1,U2]
    python3 stats.py themes  <export_file> <themes.json> [--users U1,U2]
"""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime


def load_rows(path: str, users: list[str] | None) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if users:
        rows = [row for row in rows if row["用户 ID"] in users]
    for row in rows:
        row["updated"] = datetime.strptime(row["更新时间"], "%Y-%m-%d %H:%M:%S")
        row["occurrences"] = int(row["出现次数"])
        name = row["产物名称"].lower()
        row["suffix"] = name[name.rfind(".") :] if name.rfind(".") > 0 else ""
        # Rows without a conversation are grouped per user under one key.
        row["group_key"] = row["对话 ID"] or f"none:{row['用户 ID']}"
    return rows


def last_updated_at(rows: list[dict]) -> str:
    return max(row["updated"] for row in rows).isoformat(sep=" ")


def group_by(rows: list[dict], key: str) -> dict[str, list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[key]].append(row)
    return dict(
        sorted(
            grouped.items(),
            key=lambda item: (-len(item[1]), -sum(r["occurrences"] for r in item[1])),
        )
    )


def display_name(row: dict) -> str:
    return row["姓名"] or row["用户名"] or row["用户 ID"]


def session_entry(key: str, items: list[dict]) -> dict:
    return {
        "group_key": key,
        "session_id": items[0]["对话 ID"] or None,
        "title": items[0]["对话标题"],
        "artifacts": len(items),
        "occurrences": sum(row["occurrences"] for row in items),
        "last_updated_at": last_updated_at(items),
        "artifact_names": [row["产物名称"] for row in items[:10]],
    }


def user_summary(items: list[dict], top: int) -> dict:
    occurrences = sum(row["occurrences"] for row in items)
    repeated = sorted(
        (row for row in items if row["occurrences"] > 1),
        key=lambda row: -row["occurrences"],
    )
    return {
        "user_id": items[0]["用户 ID"],
        "username": items[0]["用户名"],
        "full_name": items[0]["姓名"],
        "artifacts": len(items),
        "occurrences": occurrences,
        "avg_occurrences": round(occurrences / len(items), 2),
        "suffixes": dict(Counter(row["suffix"] for row in items).most_common()),
        "last_updated_at": last_updated_at(items),
        "top_sessions": [
            session_entry(key, rows)
            for key, rows in list(group_by(items, "group_key").items())[:top]
        ],
        "top_repeated": [
            {
                "artifact_name": row["产物名称"],
                "occurrences": row["occurrences"],
                "latest_session_id": row["对话 ID"] or None,
                "latest_session_title": row["对话标题"],
            }
            for row in repeated[:top]
        ],
    }


def missing_users(rows: list[dict], users: list[str] | None) -> list[str]:
    found = {row["用户 ID"] for row in rows}
    return [user for user in users or [] if user not in found]


def summary(rows: list[dict], users: list[str] | None, top: int) -> dict:
    return {
        "scope": {
            "artifacts": len(rows),
            "users": len({row["用户 ID"] for row in rows}),
            "last_updated_at": last_updated_at(rows) if rows else None,
            "missing_users": missing_users(rows, users),
        },
        "suffixes": dict(Counter(row["suffix"] for row in rows).most_common()),
        "users": [
            user_summary(items, top) for items in group_by(rows, "用户 ID").values()
        ],
    }


def items_markdown(rows: list[dict]) -> str:
    lines = ["# 产物清单", "", "每个会话的 key 用于 themes.json。", ""]
    for user_rows in group_by(rows, "用户 ID").values():
        first = user_rows[0]
        heading = f"## {display_name(first)}（{first['用户 ID']}），{len(user_rows)} 个产物"
        lines += [heading, ""]
        for key, items in group_by(user_rows, "group_key").items():
            title = items[0]["对话标题"] or "（无会话标题）"
            lines.append(f"### {title}")
            lines.append(
                f"key: `{key}`，{len(items)} 个产物，最近更新 {last_updated_at(items)}"
            )
            for row in items:
                count = row["occurrences"]
                repeat = f"（出现 {count} 次）" if count > 1 else ""
                lines.append(f"- {row['产物名称']}{repeat}")
            lines.append("")
    return "\n".join(lines)


def themes(rows: list[dict], theme_map: dict[str, str]) -> dict:
    unclassified = sorted({row["group_key"] for row in rows} - set(theme_map))
    classified = [row for row in rows if row["group_key"] in theme_map]
    by_theme = defaultdict(list)
    for row in classified:
        by_theme[theme_map[row["group_key"]]].append(row)
    return {
        "unclassified": {"count": len(unclassified), "keys": unclassified[:50]},
        "themes": [
            {
                "theme": theme,
                "artifacts": len(items),
                "users": len({row["用户 ID"] for row in items}),
                "sessions": len({row["group_key"] for row in items}),
            }
            for theme, items in sorted(by_theme.items(), key=lambda item: -len(item[1]))
        ],
        "users": [
            {
                "user_id": items[0]["用户 ID"],
                "full_name": display_name(items[0]),
                "artifacts": len(items),
                "themes": dict(
                    Counter(theme_map[row["group_key"]] for row in items).most_common()
                ),
            }
            for items in group_by(classified, "用户 ID").values()
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("summary", "items", "themes"))
    parser.add_argument("dataset")
    parser.add_argument("path", nargs="?", help="items 的输出文件，或 themes 的输入文件")
    parser.add_argument("--users", help="以逗号分隔的 user_id，只分析这些用户")
    parser.add_argument("--top", type=int, default=5, help="每人列出的重点会话数")
    args = parser.parse_args()
    if args.command != "summary" and not args.path:
        parser.error(f"{args.command} 需要指定文件路径")

    users = [user.strip() for user in args.users.split(",")] if args.users else None
    rows = load_rows(args.dataset, users)
    if args.command == "summary":
        print(json.dumps(summary(rows, users, args.top), ensure_ascii=False, indent=1))
    elif args.command == "items":
        with open(args.path, "w", encoding="utf-8") as file:
            file.write(items_markdown(rows))
        result = {
            "items_file": args.path,
            "groups": len({row["group_key"] for row in rows}),
            "artifacts": len(rows),
            "missing_users": missing_users(rows, users),
        }
        print(json.dumps(result, ensure_ascii=False))
    else:
        with open(args.path, encoding="utf-8") as file:
            theme_map = json.load(file)
        print(json.dumps(themes(rows, theme_map), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
