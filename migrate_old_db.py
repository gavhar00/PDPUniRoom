"""Eski bazadagi ma’lumotni yangi bazaga ko‘chiradi.

Eski bot SQLite faylida (uniroom.db, jadval nomi `bookings`) ishlagan. Bu skript
undagi foydalanuvchilar, binolar, xonalar, dars jadvali, xodimlar, bronlar va
fikrlarni .env da ko‘rsatilgan yangi bazaga (MySQL yoki SQLite) ko‘chiradi.

    python migrate_old_db.py                    # shu papkadagi uniroom.db dan
    python migrate_old_db.py D:\\eski\\uniroom.db

Eski fayl faqat o‘qiladi, o‘zgartirilmaydi. Yangi baza bo‘sh bo‘lishi kerak.
"""
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import config
import database


def _utc_to_local(value: Optional[str]) -> Optional[str]:
    """Eski created_at SQLite datetime('now') bilan, ya’ni UTC da yozilgan."""
    if not value:
        return None
    try:
        parsed = datetime.strptime(value[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    local = parsed.replace(tzinfo=timezone.utc).astimezone(config.TZ)
    return local.strftime(database.DT_FORMAT)


def _local(value: Optional[str]) -> Optional[str]:
    """Eski bot mahalliy vaqtni 'YYYY-MM-DDTHH:MM:SS' ko‘rinishida saqlagan."""
    if not value:
        return None
    text = value[:19].replace("T", " ")
    try:
        datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return text


def _cut(value: Any, limit: int) -> Any:
    return value[:limit] if isinstance(value, str) else value


def _columns(source: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in source.execute(f'PRAGMA table_info("{table}")')}


def migrate(source_path: Path) -> dict[str, int]:
    if not source_path.is_file():
        raise SystemExit(f"Eski baza topilmadi: {source_path}")
    if config.DB_ENGINE == "sqlite" and source_path.resolve() == Path(config.SQLITE_PATH).resolve():
        raise SystemExit("Eski va yangi baza bitta fayl bo‘lmasligi kerak.")

    source = sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    tables = {
        row["name"]
        for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    if "users" not in tables or "rooms" not in tables:
        raise SystemExit("Bu fayl eski UniRoom bazasiga o‘xshamaydi.")

    database.init_db()
    copied: dict[str, int] = {}
    now_text = config.now().strftime(database.DT_FORMAT)

    if not database.is_empty():
        raise SystemExit(
            "Yangi baza bo‘sh emas. Ko‘chirish faqat bo‘sh bazaga bajariladi."
        )

    with database.transaction() as tx:
        rows = source.execute("SELECT * FROM users ORDER BY id").fetchall()
        for row in rows:
            role = row["role"] if row["role"] in {"student", "staff", "admin"} else "student"
            tx.insert(
                """
                INSERT INTO users (id, telegram_id, full_name, first_name, last_name,
                                   group_name, role, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row["id"], row["telegram_id"], _cut(row["full_name"], 200),
                    _cut(row["first_name"], 100), _cut(row["last_name"], 100),
                    _cut(row["group_name"], 60), role,
                    _utc_to_local(row["created_at"]) or now_text,
                ),
            )
        copied["users"] = len(rows)

        rows = source.execute("SELECT * FROM buildings ORDER BY id").fetchall()
        for row in rows:
            tx.insert(
                "INSERT INTO buildings (id, name) VALUES (%s, %s)",
                (row["id"], _cut(row["name"], 120)),
            )
        copied["buildings"] = len(rows)

        rows = source.execute("SELECT * FROM floors ORDER BY id").fetchall()
        for row in rows:
            tx.insert(
                "INSERT INTO floors (id, building_id, floor_number) VALUES (%s, %s, %s)",
                (row["id"], row["building_id"], row["floor_number"]),
            )
        copied["floors"] = len(rows)

        has_number = "room_number" in _columns(source, "rooms")
        used_numbers: set[tuple[int, str]] = set()
        rows = source.execute("SELECT * FROM rooms ORDER BY id").fetchall()
        for row in rows:
            number = (row["room_number"] if has_number else None) or ""
            if not number:
                match = re.search(r"(\d+)\s*$", row["name"] or "")
                number = match.group(1) if match else (row["name"] or f"x{row['id']}")
            number = number.strip()[:20]
            if (row["building_id"], number.lower()) in used_numbers:
                number = f"{number[:14]}-{row['id']}"  # takror raqam: ajratib qo‘yamiz
            used_numbers.add((row["building_id"], number.lower()))
            tx.insert(
                """
                INSERT INTO rooms (id, building_id, floor_id, name, room_number,
                                   room_type, capacity, is_blocked)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row["id"], row["building_id"], row["floor_id"],
                    _cut(row["name"], 120) or number, number, _cut(row["room_type"], 40),
                    row["capacity"], 1 if row["is_blocked"] else 0,
                ),
            )
        copied["rooms"] = len(rows)

        rows = source.execute("SELECT * FROM staff ORDER BY id").fetchall()
        for row in rows:
            tx.insert(
                "INSERT INTO staff (id, user_id, building_id, floor_id) VALUES (%s, %s, %s, %s)",
                (row["id"], row["user_id"], row["building_id"], row["floor_id"]),
            )
        copied["staff"] = len(rows)

        rows = source.execute("SELECT * FROM class_schedule ORDER BY id").fetchall()
        for row in rows:
            tx.insert(
                """
                INSERT INTO class_schedule (id, room_id, day_of_week, start_time,
                                            end_time, subject_title)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    row["id"], row["room_id"], row["day_of_week"], row["start_time"][:5],
                    row["end_time"][:5], _cut(row["subject_title"], 200),
                ),
            )
        copied["class_schedule"] = len(rows)

        copied["reservations"] = 0
        if "bookings" in tables:
            old = _columns(source, "bookings")

            def field(row: sqlite3.Row, name: str) -> Any:
                return row[name] if name in old else None

            rows = source.execute("SELECT * FROM bookings ORDER BY id").fetchall()
            for row in rows:
                status = row["status"] if row["status"] in {
                    "pending", "approved", "rejected", "completed", "expired"
                } else "completed"
                answer = field(row, "opening_feedback")
                answer = answer if answer in {"YES", "NO"} else None
                answered_at = _local(field(row, "feedback_answered_at"))
                tx.insert(
                    """
                    INSERT INTO reservations
                        (id, room_id, user_id, staff_id, booking_date, start_time, end_time,
                         status, rejection_reason, created_at, open_notified_at,
                         close_notified_at, opening_feedback, feedback_sent_at,
                         feedback_answered_at, opening_confirmed_at, opening_delay_minutes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        row["id"], row["room_id"], row["user_id"], row["staff_id"],
                        row["booking_date"], row["start_time"][:5], row["end_time"][:5],
                        status, _cut(field(row, "rejection_reason"), 500),
                        _utc_to_local(row["created_at"]) or now_text,
                        _local(field(row, "open_notified_at")),
                        _local(field(row, "close_notified_at")),
                        answer, _local(field(row, "feedback_sent_at")), answered_at,
                        _local(field(row, "opening_confirmed_at")),
                        field(row, "opening_delay_minutes"),
                    ),
                )
                if answer:
                    tx.insert(
                        """
                        INSERT INTO opening_feedback
                            (reservation_id, user_id, answer, answered_at)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (row["id"], row["user_id"], answer, answered_at or now_text),
                    )
            copied["reservations"] = len(rows)

        copied["feedbacks"] = 0
        if "feedbacks" in tables:
            rows = source.execute("SELECT * FROM feedbacks ORDER BY id").fetchall()
            for row in rows:
                tx.insert(
                    """
                    INSERT INTO feedbacks (id, user_id, feedback_text, status, created_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        row["id"], row["user_id"], row["feedback_text"],
                        _cut(row["status"], 20) or "new",
                        _utc_to_local(row["created_at"]) or now_text,
                    ),
                )
            copied["feedbacks"] = len(rows)

    source.close()
    return copied


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else config.BASE_DIR / "uniroom.db"
    result = migrate(path)
    target = (
        f"MySQL · {config.MYSQL_DATABASE}"
        if config.DB_ENGINE == "mysql"
        else f"SQLite · {config.SQLITE_PATH}"
    )
    print(f"Ko‘chirildi: {path} -> {target}")
    for name, count in result.items():
        print(f"  {name:15} {count} ta")
