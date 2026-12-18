"""Sinab ko‘rish uchun namunaviy ma’lumot: bitta bino, uchta xona, bitta dars.

    python seed_test.py

Qayta ishga tushirilsa takror qo‘shmaydi. Baza .env dagi DB_ENGINE bo‘yicha tanlanadi.
"""
from datetime import timedelta

import config
from database import (
    add_class_schedule,
    add_room,
    get_room_by_number,
    init_db,
    is_slot_available,
    transaction,
)

ROOMS = (
    ("101", "auditoriya", 30),
    ("201", "laboratoriya", 20),
    ("301", "majlis_zali", 50),
)


def seed() -> None:
    init_db()
    for number, room_type, capacity in ROOMS:
        try:
            add_room("A-bino", 1, number, room_type, capacity)
        except ValueError:
            pass  # xona allaqachon bor
    with transaction() as tx:
        tx.run("UPDATE rooms SET is_blocked = 1 WHERE room_number = %s", ("301",))
    try:
        add_class_schedule("101", 0, "09:00", "10:20", "Algoritmlar")
    except ValueError:
        pass  # jadval allaqachon bor

    print("Test ma’lumotlari qo‘shildi!")
    room = get_room_by_number("101")
    today = config.now().date()
    next_monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    for start in ("09:00", "10:30"):
        print(next_monday, start, is_slot_available(room["id"], next_monday.isoformat(), start))


if __name__ == "__main__":
    seed()
