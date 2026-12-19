from datetime import timedelta
from html import escape
from typing import Any, Optional, Sequence

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config


def safe(value: object) -> str:
    return escape(str(value), quote=False)


def card(title: str, body: str) -> str:
    return f"<b>{safe(title)}</b>\n<blockquote>{body}</blockquote>"


def value_line(label: str, value: object) -> str:
    return f"<b>{safe(label)}:</b> <b>{safe(value)}</b>"


def status_line(label: str, value: str) -> str:
    return f"<b>{safe(label)}:</b> {value}"


def clock(value: object) -> str:
    """'YYYY-MM-DD HH:MM:SS' -> 'HH:MM' (bazadagi vaqt belgisidan soat-daqiqa)."""
    text = str(value)
    return text[11:16] if len(text) >= 16 else text


def registration_prompt(step: int, title: str, instruction: str) -> str:
    return card(
        "UniRoom · Ro‘yxatdan o‘tish",
        f"<b>{step}/3 · {safe(title)}</b>\n{safe(instruction)}",
    )


def home_text(name: Optional[str] = None) -> str:
    greeting = f"Assalomu alaykum, <b>{safe(name)}</b>!\n" if name else ""
    return card(
        "PDPUniRoom",
        greeting
        + "Universitetdagi xonalarni onlayn bron qiling.\n\n"
        "🏢 Bo‘sh xonalarni toping\n"
        "📅 Dars jadvali va bandlikni tekshiring\n"
        "📋 Bronlaringizni kuzating\n\n"
        "Kerakli bo‘limni tanlang.",
    )


def home_keyboard(management: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="🏢 Xonalarni ko‘rish", callback_data="menu:rooms")],
        [InlineKeyboardButton(text="📅 Dars jadvali", callback_data="menu:schedule")],
        [InlineKeyboardButton(text="📝 Xona bron qilish", callback_data="menu:book")],
        [InlineKeyboardButton(text="📋 Mening bronlarim", callback_data="menu:my")],
        [InlineKeyboardButton(text="ℹ️ Yordam", callback_data="menu:help")],
        [InlineKeyboardButton(text="💬 Fikr-mulohaza", callback_data="menu:feedback")],
    ]
    if management:
        rows.append(
            [InlineKeyboardButton(text="🛠 Boshqaruv", callback_data="menu:manage")]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def schedule_text() -> str:
    return card(
        "Dars jadvali",
        "Xonalar bandligi dars jadvali va faol bronlar bilan birga tekshiriladi.\n\n"
        "Xona va sanani tanlab, bo‘sh vaqtlarni ko‘ring.",
    )


def schedule_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🏢 Xonalar bo‘yicha ko‘rish",
                    callback_data="menu:rooms",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Menyu", callback_data="menu:home")],
        ]
    )


def help_text() -> str:
    return card(
        "PDPUniRoom yordam markazi",
        "<code>/start</code> — Asosiy menyu\n"
        "<code>/rooms</code> — Xonalarni ko‘rish\n"
        "<code>/schedule</code> — Dars jadvali\n"
        "<code>/booking</code> — Xona bron qilish\n"
        "<code>/mybookings</code> — Mening bronlarim\n"
        "<code>/help</code> — Yordam\n"
        "<code>/id</code> — Telegram ID\n\n"
        "Bron 80 daqiqa davom etadi. Jarayonni bekor qilish uchun "
        "<code>/cancel</code> buyrug‘ini yuboring.",
    )


def navigation_keyboard(
    back_data: str = "menu:home",
    back_text: str = "⬅️ Orqaga",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=back_text, callback_data=back_data)],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")],
        ]
    )


def registration_cancel_keyboard() -> InlineKeyboardMarkup:
    return navigation_keyboard()


def room_types_keyboard(room_types: Sequence[str]) -> InlineKeyboardMarkup:
    labels = {
        "auditoriya": "Auditoriya",
        "laboratoriya": "Kompyuter laboratoriyasi",
        "majlis_zali": "Majlis zali",
    }
    buttons = [
        InlineKeyboardButton(
            text=labels.get(value, value.replace("_", " ").capitalize()),
            callback_data=f"viewtype:{value}",
        )
        for value in room_types
    ]
    rows = [[button] for button in buttons]
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu:home")]
    )
    rows.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def date_keyboard(room_type: str) -> InlineKeyboardMarkup:
    today = config.now().date()
    tomorrow = today + timedelta(days=1)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Bugun · {today:%d.%m}",
                    callback_data=f"viewdate:{room_type}:{today.isoformat()}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Ertaga · {tomorrow:%d.%m}",
                    callback_data=f"viewdate:{room_type}:{tomorrow.isoformat()}",
                ),
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu:rooms")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")],
        ]
    )


def buildings_keyboard(
    room_type: str, booking_date: str, buildings: Sequence[object]
) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=safe(row["name"]),
            callback_data=f"viewbuilding:{room_type}:{booking_date}:{row['id']}",
        )
        for row in buildings
    ]
    rows = [
        [
            InlineKeyboardButton(
                text="Barcha binolar",
                callback_data=f"viewbuilding:{room_type}:{booking_date}:0",
            )
        ]
    ]
    rows.extend([[button] for button in buttons])
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"viewtype:{room_type}")]
    )
    rows.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def floors_keyboard(
    room_type: str,
    booking_date: str,
    building_id: int,
    floors: Sequence[object],
) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"{row['floor_number']}-qavat",
            callback_data=(
                f"viewfloor:{room_type}:{booking_date}:{building_id}:{row['id']}"
            ),
        )
        for row in floors
    ]
    rows = [
        [
            InlineKeyboardButton(
                text="Barcha qavatlar",
                callback_data=f"viewfloor:{room_type}:{booking_date}:{building_id}:0",
            )
        ]
    ]
    rows.extend([[button] for button in buttons])
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Orqaga",
                callback_data=f"viewdate:{room_type}:{booking_date}",
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def rooms_keyboard(
    room_type: str,
    booking_date: str,
    building_id: Optional[int],
    floor_id: Optional[int],
    page: int,
    has_previous: bool,
    has_next: bool,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    page_buttons = []
    if has_previous:
        page_buttons.append(
            InlineKeyboardButton(
                text="⬅️ Oldingi",
                callback_data=(
                    f"viewrooms:{room_type}:{booking_date}:"
                    f"{building_id or 0}:{floor_id or 0}:{page - 1}"
                ),
            )
        )
    if has_next:
        page_buttons.append(
            InlineKeyboardButton(
                text="Keyingi ➡️",
                callback_data=(
                    f"viewrooms:{room_type}:{booking_date}:"
                    f"{building_id or 0}:{floor_id or 0}:{page + 1}"
                ),
            )
        )
    rows.extend([[button] for button in page_buttons])
    back_data = (
        f"viewbuilding:{room_type}:{booking_date}:{building_id}"
        if building_id
        else f"viewdate:{room_type}:{booking_date}"
    )
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=back_data)]
    )
    rows.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def room_card(
    room_number: str,
    building: str,
    floor_number: object,
    capacity: object,
    booking_date: str,
    statuses: Sequence[tuple[str, str]],
) -> str:
    available = next(
        (slot for slot, status in statuses if status.startswith("🟢")), None
    )
    next_free = available or "Bu sanada bo‘sh vaqt yo‘q"
    current_time = config.now().strftime("%H:%M")
    current_status = next(
        (
            status
            for slot, status in statuses
            if booking_date > config.now().date().isoformat() or slot >= current_time
        ),
        "⚫ Bugungi vaqtlar yakunlangan",
    )
    status_text = " · ".join(
        f"<b>{safe(slot)}</b> {status}" for slot, status in statuses
    )
    return card(
        f"🏫 {room_number}-xona",
        "\n".join(
            [
                value_line("Bino", building),
                value_line("Qavat", floor_number),
                value_line("Sig‘im", f"{capacity} kishi"),
                value_line("Sana", booking_date),
                status_line("Holat", current_status),
                status_line("Keyingi bo‘sh vaqt", safe(next_free)),
                status_line("Vaqtlar", status_text),
            ]
        ),
    )


def booking_prompt(room_number: str) -> str:
    return card(
        "Bron qilish",
        f"{value_line('Xona', room_number)}\n"
        "Boshlanish vaqtini <code>HH:MM</code> formatida yuboring.",
    )


def booking_room_prompt() -> str:
    return card(
        "Bron qilish · 1/3",
        "Xona raqamini kiriting. Masalan: <code>222</code>",
    )


def booking_date_prompt(room_number: str) -> str:
    return card(f"{safe(room_number)}-xona · 2/3", "Qaysi kunga bron qilasiz?")


def booking_date_keyboard() -> InlineKeyboardMarkup:
    today = config.now().date()
    tomorrow = today + timedelta(days=1)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Bugun · {today:%d.%m}",
                    callback_data=f"bookdate:{today.isoformat()}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Ertaga · {tomorrow:%d.%m}",
                    callback_data=f"bookdate:{tomorrow.isoformat()}",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="book:restart")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")],
        ]
    )


def booking_time_prompt(room_number: str, booking_date: str) -> str:
    return card(
        f"{safe(room_number)}-xona · 3/3",
        f"{value_line('Sana', booking_date)}\n"
        "Boshlanish vaqtini <code>HH:MM</code> formatida yuboring. "
        "Bron 80 daqiqa davom etadi.",
    )


def booking_receipt(
    booking_id: int,
    student: str,
    group_name: str,
    room_number: str,
    building: str,
    floor_number: object,
    booking_date: str,
    start_time: str,
    end_time: str,
) -> str:
    return card(
        f"Bron so‘rovi · #{booking_id}",
        "\n".join(
            [
                value_line("Talaba", student),
                value_line("Guruh", group_name or "—"),
                value_line("Xona", room_number),
                value_line("Joylashuv", f"{building}, {floor_number}-qavat"),
                value_line("Sana", booking_date),
                value_line("Vaqt", f"{start_time} — {end_time} · 80 daqiqa"),
                status_line("Holat", "⏳ Tasdiq kutilmoqda"),
                "Tasdiqlansa, mas’ul xodim boshlanishida ochadi va tugashida "
                "xonani qabul qiladi.",
            ]
        ),
    )


def my_bookings_card(rows: Sequence[object], labels: dict[str, str]) -> str:
    if not rows:
        return card("Bronlarim", "Hozircha bronlar yo‘q.")
    blocks = []
    for row in rows[:8]:
        status = labels.get(row["status"], safe(row["status"]))
        reason = (
            f"\n{status_line('Sabab', safe(row['rejection_reason']))}"
            if row["rejection_reason"]
            else ""
        )
        blocks.append(
            card(
                f"Bron · #{row['id']}",
                "\n".join(
                    [
                        value_line(
                            "Xona", row["room_number"] or row["room_name"]
                        ),
                        value_line("Sana", row["booking_date"]),
                        value_line(
                            "Vaqt", f"{row['start_time']} — {row['end_time']}"
                        ),
                        status_line("Holat", status),
                    ]
                )
                + reason,
            )
        )
    if len(rows) > 8:
        blocks.append(card("Davomi", "So‘nggi 8 ta bron ko‘rsatildi."))
    return "\n\n".join(blocks)


def my_bookings_keyboard(rows: Sequence[Any]) -> InlineKeyboardMarkup:
    """Boshlanmagan bronlar uchun «Bekor qilish» tugmalari."""
    keyboard = [
        [
            InlineKeyboardButton(
                text=f"🚫 Bekor qilish · #{row['id']}",
                callback_data=f"mycancel:{row['id']}",
            )
        ]
        for row in rows[:8]
        if row["can_cancel"]
    ]
    keyboard.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu:home")]
    )
    keyboard.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def staff_booking_card(
    booking_id: int,
    student: str,
    group_name: str,
    room_number: str,
    building: str,
    floor_number: object,
    booking_date: str,
    start_time: str,
    end_time: str,
) -> str:
    return card(
        f"Bron so‘rovi · #{booking_id}",
        "\n".join(
            [
                value_line("Talaba", student),
                value_line("Guruh", group_name or "—"),
                value_line("Xona", room_number),
                value_line("Joylashuv", f"{building}, {floor_number}-qavat"),
                value_line("Sana va vaqt", f"{booking_date} · {start_time}–{end_time}"),
            ]
        ),
    )


def decision_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Tasdiqlash",
                    callback_data=f"decision:approve:{booking_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Rad etish",
                    callback_data=f"decision:reject:{booking_id}",
                )
            ]
        ]
    )


def opening_feedback_prompt(
    room_number: object, booking_date: str, start_time: str, end_time: str
) -> str:
    """11.1: boshlanishdan 5 daqiqa o‘tgach talabaga yuboriladigan savol."""
    return card(
        "Xona ochilishi · fikringiz",
        f"<b>{safe(room_number)}-xona</b> sizga o‘z vaqtida ochib berildimi?\n"
        + value_line("Bron", f"{booking_date} · {start_time}–{end_time}"),
    )


def opening_feedback_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Ha, vaqtida ochib berildi",
                    callback_data=f"openfb:yes:{booking_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Yo‘q, ochib berilmadi",
                    callback_data=f"openfb:no:{booking_id}",
                )
            ],
        ]
    )


def opening_confirmation_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔓 Xonani ochdim",
                    callback_data=f"openconfirm:{booking_id}",
                )
            ]
        ]
    )


def opening_problem_keyboard(booking_id: int, can_confirm: bool) -> InlineKeyboardMarkup:
    """«Yo‘q» ogohlantirishi ostidagi tugmalar (11.3)."""
    rows = []
    if can_confirm:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔓 Xonani ochdim",
                    callback_data=f"openconfirm:{booking_id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="✅ Hal qilindi",
                callback_data=f"openresolve:{booking_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def delay_text(minutes: object) -> str:
    if minutes is None:
        return "qayd etilmagan"
    return "kechikishsiz" if int(minutes) == 0 else f"{int(minutes)} daqiqa"


def opening_confirmed_card(booking: Any) -> str:
    return card(
        "Ochish qayd etildi",
        "\n".join(
            [
                value_line("Xona", booking["room_number"] or booking["room_name"]),
                value_line(
                    "Bron vaqti",
                    f"{booking['booking_date']} · "
                    f"{booking['start_time']}–{booking['end_time']}",
                ),
                value_line(
                    "Haqiqiy ochilgan vaqt", clock(booking["opening_confirmed_at"])
                ),
                value_line("Kechikish", delay_text(booking["opening_delay_minutes"])),
            ]
        ),
    )


FOLLOWUP_TITLES = {
    "problems": "Ochilmagan xonalar",
    "unanswered": "Javobsiz so‘rovlar",
}
FOLLOWUP_CODES = {"problems": "p", "unanswered": "u"}


def opening_followups_text(data: Any) -> str:
    """Ochish nazorati ro‘yxatining bitta sahifasi."""
    kind, rows = data["kind"], data["rows"]
    total = data["counts"][kind]
    summary = f"Jami: {total}"
    if data["pages"] > 1:
        summary += f" · {data['page'] + 1}/{data['pages']}-sahifa"
    blocks = [card(f"Ochish nazorati · {FOLLOWUP_TITLES[kind]}", summary)]
    if not rows:
        empty = (
            "Hal qilinmagan murojaat yo‘q."
            if kind == "problems"
            else "Javobsiz so‘rov yo‘q."
        )
        return card(f"Ochish nazorati · {FOLLOWUP_TITLES[kind]}", empty)
    for row in rows:
        if kind == "problems":
            answer = "❌ vaqtida ochilmadi"
            if row["feedback_answered_at"]:
                answer += f" ({clock(row['feedback_answered_at'])})"
        elif row["feedback_delivery_failed"]:
            answer = "savol yetkazilmadi (bot bloklangan bo‘lishi mumkin)"
        else:
            answer = f"javob kutilmoqda (savol {clock(row['feedback_sent_at'])} da yuborilgan)"
        staff_mark = (
            f"{clock(row['opening_confirmed_at'])} da ochilgan deb belgilangan"
            if row["opening_confirmed_at"]
            else "qayd etilmagan"
        )
        blocks.append(
            card(
                f"#{row['id']} · {row['room_number'] or row['room_name']}-xona",
                "\n".join(
                    [
                        value_line("Talaba", row["requester_name"] or "Talaba"),
                        value_line("Guruh", row["group_name"] or "—"),
                        value_line(
                            "Sana va vaqt",
                            f"{row['booking_date']} · {row['start_time']}–{row['end_time']}",
                        ),
                        value_line("Mas’ul", row["staff_name"] or "Biriktirilmagan"),
                        status_line("Talaba javobi", safe(answer)),
                        status_line("Xodim qaydi", safe(staff_mark)),
                    ]
                ),
            )
        )
    return "\n\n".join(blocks)


def opening_followups_keyboard(data: Any, back_callback: str) -> InlineKeyboardMarkup:
    kind, page = data["kind"], data["page"]
    code = FOLLOWUP_CODES[kind]
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in data["rows"]:
        actions = []
        if row["can_confirm"]:
            actions.append(
                InlineKeyboardButton(
                    text=f"🔓 Ochdim · #{row['id']}",
                    callback_data=f"oplist:confirm:{row['id']}:{code}:{page}",
                )
            )
        if kind == "problems":
            actions.append(
                InlineKeyboardButton(
                    text=f"✅ Hal qilindi · #{row['id']}",
                    callback_data=f"oplist:resolve:{row['id']}:{code}:{page}",
                )
            )
        keyboard.extend([[action] for action in actions])

    pager = []
    if page > 0:
        pager.append(
            InlineKeyboardButton(
                text="⬅️ Oldingi", callback_data=f"oplist:show:{code}:{page - 1}"
            )
        )
    if page + 1 < data["pages"]:
        pager.append(
            InlineKeyboardButton(
                text="Keyingi ➡️", callback_data=f"oplist:show:{code}:{page + 1}"
            )
        )
    keyboard.extend([[button] for button in pager])

    keyboard.extend(
        [
            [
                InlineKeyboardButton(
                    text=f"{'• ' if kind == name else ''}{label} ({data['counts'][name]})",
                    callback_data=f"oplist:show:{FOLLOWUP_CODES[name]}:0",
                )
            ]
            for name, label in (("problems", "❌ Ochilmagan"), ("unanswered", "⏳ Javobsiz"))
        ]
    )
    keyboard.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=back_callback)]
    )
    keyboard.append([InlineKeyboardButton(text="🏠 Menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def pending_bookings_keyboard(booking_ids: Sequence[int]) -> InlineKeyboardMarkup:
    rows = []
    for booking_id in booking_ids:
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text=f"✅ Tasdiqlash · #{booking_id}",
                        callback_data=f"decision:approve:{booking_id}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=f"❌ Rad etish · #{booking_id}",
                        callback_data=f"decision:reject:{booking_id}",
                    )
                ],
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")]
    )
    rows.append([InlineKeyboardButton(text="🏠 Menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Statistika", callback_data="admin:stats")],
            [InlineKeyboardButton(text="⏳ Bronlar", callback_data="admin:pending")],
            [InlineKeyboardButton(text="➕ Xona", callback_data="admin:addroom")],
            [InlineKeyboardButton(text="🔒 Holat", callback_data="admin:block")],
            [InlineKeyboardButton(text="📚 Jadval", callback_data="admin:schedule")],
            [InlineKeyboardButton(text="👤 Xodim", callback_data="admin:assign")],
            [InlineKeyboardButton(text="💬 Fikrlar", callback_data="admin:feedbacks")],
            [InlineKeyboardButton(text="🚪 Ochish nazorati", callback_data="admin:opening")],
            [InlineKeyboardButton(text="🏠 Menyu", callback_data="menu:home")],
        ]
    )


def admin_cancel_keyboard() -> InlineKeyboardMarkup:
    return navigation_keyboard("admin:home")


def staff_room_keyboard(rooms: Sequence[object]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for room in rooms:
        room_number = safe(room["room_number"] or room["name"])
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text=(
                            f"{'🔓 Ochish' if room['is_blocked'] else '🔒 Band qilish'} "
                            f"{room_number}"
                        ),
                        callback_data=f"stafftoggle:{room['id']}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=f"📚 Jadval · {room_number}",
                        callback_data=f"staffschedule:{room['id']}",
                    )
                ],
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="🚪 Ochish nazorati", callback_data="staff:opening")]
    )
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu:home")]
    )
    rows.append([InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
