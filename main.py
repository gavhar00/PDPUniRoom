import asyncio
import errno
import logging
import os
import re
import socket
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
)
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardRemove,
)

import config
from config import ADMIN_IDS, BOT_TOKEN, STAFF_CHAT_ID
from database import (
    FEEDBACK_ANSWER_HOURS,
    FEEDBACK_MAX_ATTEMPTS,
    DatabaseUnavailable,
    add_class_schedule,
    add_feedback,
    add_room,
    answer_opening_feedback,
    assign_staff,
    cancel_booking,
    claim_opening_feedback,
    close_connection,
    confirm_booking_opening,
    create_booking,
    decide_booking,
    expire_pending_bookings,
    get_admin_statistics,
    get_admin_telegram_ids,
    get_booking,
    get_buildings,
    get_buildings_for_type,
    get_due_booking_events,
    get_due_opening_feedback,
    get_due_problem_reminders,
    get_feedbacks,
    get_floors_for_type,
    get_my_bookings,
    get_opening_followups,
    get_pending_bookings,
    get_room_by_number,
    get_room_schedule,
    get_room_types,
    get_rooms_for_filter,
    get_staff_dashboard,
    get_user,
    init_db,
    is_empty,
    is_slot_available,
    mark_booking_event_sent,
    mark_opening_feedback_failed,
    mark_opening_feedback_sent,
    mark_problem_notified,
    mark_problem_reminded,
    register_user,
    release_opening_feedback_claim,
    resolve_opening_problem,
    toggle_room_block,
)
import ui as UI

ROOM_TYPE_LABELS = {
    "auditoriya": "Auditoriya",
    "laboratoriya": "Kompyuter laboratoriyasi",
    "majlis_zali": "Majlis zali",
}
BOOKING_SLOTS = ("09:00", "10:30", "12:00", "14:00", "15:30")
BOOKING_STATUS_LABELS = {
    "pending": "⏳ Kutilmoqda",
    "approved": "✅ Tasdiqlangan",
    "rejected": "❌ Rad etilgan",
    "completed": "🏁 Yakunlangan",
    "expired": "⌛ Muddati o‘tdi",
    "cancelled": "🚫 Bekor qilingan",
}
# Dialog (ro‘yxatdan o‘tish, bron, admin formalari) ichida yozilgan buyruq
# javob deb olinmaydi — o‘z buyrug‘i sifatida ishlaydi.
NOT_COMMAND = ~F.text.startswith("/")
DAY_NAMES = (
    "Dushanba",
    "Seshanba",
    "Chorshanba",
    "Payshanba",
    "Juma",
    "Shanba",
    "Yakshanba",
)
PAGE_SIZE = 4
POLL_INTERVAL_SECONDS = 30
EVENT_MAX_ATTEMPTS = 5  # eslatmani yetkazishga necha marta uriniladi
INSTANCE_LOCK_PORT = 47812  # shu kompyuterda bot faqat bitta nusxada ishlashi uchun
ALREADY_RUNNING_EXIT_CODE = 3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("uniroom")
dp = Dispatcher(storage=MemoryStorage())


class RegistrationStates(StatesGroup):
    first_name = State()
    last_name = State()
    group_name = State()


class BookingStates(StatesGroup):
    room_number = State()
    booking_date = State()
    start_time = State()


class FeedbackStates(StatesGroup):
    text = State()


class AdminStates(StatesGroup):
    room_building = State()
    room_floor = State()
    room_number = State()
    room_type = State()
    room_capacity = State()
    block_room = State()
    schedule = State()
    assign_staff = State()


def _is_admin(telegram_id: int) -> bool:
    if telegram_id in ADMIN_IDS:
        return True
    user = get_user(telegram_id)
    return user is not None and user["role"] == "admin"


def _is_registered(telegram_id: int) -> bool:
    user = get_user(telegram_id)
    return bool(
        user
        and user["first_name"]
        and user["last_name"]
        and user["group_name"]
    )


def _main_menu(telegram_id: int) -> InlineKeyboardMarkup:
    has_management = (
        _is_admin(telegram_id) or get_staff_dashboard(telegram_id) is not None
    )
    return UI.home_keyboard(management=has_management)


def _room_type_label(room_type: str) -> str:
    return ROOM_TYPE_LABELS.get(room_type, room_type.replace("_", " ").capitalize())


def _status_badge(room: object, booking_date: str, start_time: str) -> str:
    if room["is_blocked"]:
        return "🔴 Band"
    available, reason = is_slot_available(room["id"], booking_date, start_time)
    if available:
        return "🟢 Bo‘sh"
    if "dars jadvalida" in reason.lower():
        return "🔵 Dars bo‘lyapti"
    if "o‘tib ketgan" in reason.lower():
        return "⚫ Vaqt o‘tgan"
    return "🟠 Bron qilingan"


def _booking_menu_keyboard() -> InlineKeyboardMarkup:
    return UI.room_types_keyboard(get_room_types())


async def _edit_callback(
    callback: CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Optional[Message]:
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_text(text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
        return callback.message
    return await callback.bot.send_message(
        callback.from_user.id, text, reply_markup=reply_markup
    )


async def _store_prompt(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    prompt_id = (await state.get_data()).get("prompt_message_id")
    if prompt_id is not None:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=prompt_id,
                text=text,
                reply_markup=reply_markup,
            )
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            logger.warning("Promptni tahrirlab bo‘lmadi; yangi prompt yuboriladi.")
    sent = await bot.send_message(chat_id, text, reply_markup=reply_markup)
    await state.update_data(prompt_message_id=sent.message_id)


async def _edit_prompt_from_callback(
    callback: CallbackQuery,
    state: FSMContext,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    edited = await _edit_callback(callback, text, reply_markup)
    if edited is not None:
        await state.update_data(prompt_message_id=edited.message_id)


async def _start_inline_message(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup,
) -> Message:
    sent = await message.answer(text, reply_markup=ReplyKeyboardRemove())
    try:
        await sent.edit_reply_markup(reply_markup=reply_markup)
    except TelegramBadRequest:
        logger.warning("Eski reply keyboardni almashtirish uchun yangi inline xabar yuborildi.")
        sent = await message.answer(text, reply_markup=reply_markup)
    return sent


async def _show_rooms(
    callback: CallbackQuery,
    room_type: str,
    booking_date: str,
    building_id: Optional[int],
    floor_id: Optional[int],
    page: int = 0,
) -> None:
    rooms = get_rooms_for_filter(room_type, building_id, floor_id)
    if not rooms:
        await _edit_callback(
            callback,
            UI.card("Xonalar", "Bu filtr bo‘yicha xona topilmadi."),
            UI.navigation_keyboard(f"viewdate:{room_type}:{booking_date}"),
        )
        return

    start_index = page * PAGE_SIZE
    current_rooms = rooms[start_index : start_index + PAGE_SIZE]
    cards = []
    for room in current_rooms:
        number = room["room_number"] or room["name"]
        statuses = [
            (slot, _status_badge(room, booking_date, slot))
            for slot in BOOKING_SLOTS
        ]
        cards.append(
            UI.room_card(
                number,
                room["building_name"],
                room["floor_number"],
                room["capacity"],
                booking_date,
                statuses,
            )
        )
    text = (
        f"<b>{UI.safe(_room_type_label(room_type))} · "
        f"{UI.safe(booking_date)}</b>\n"
        "<blockquote>🟢 Bo‘sh · 🔵 Dars · 🟠 Bron · 🔴 Bloklangan</blockquote>\n\n"
        + "\n\n".join(cards)
    )
    await _edit_callback(
        callback,
        text,
        UI.rooms_keyboard(
            room_type,
            booking_date,
            building_id,
            floor_id,
            page,
            has_previous=page > 0,
            has_next=start_index + PAGE_SIZE < len(rooms),
        ),
    )


def _admin_ids() -> set[int]:
    return ADMIN_IDS | get_admin_telegram_ids()


def _room_label(row: Any) -> str:
    return str(row["room_number"] or row["room_name"])


async def _send_to_responsible(
    bot: Bot,
    staff_telegram_id: Optional[int],
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    also_admins: bool = False,
) -> bool:
    """Xabarni mas’ulga yetkazadi.

    Navbat: biriktirilgan xodim -> xodimlar chati (STAFF_CHAT_ID) -> administratorlar.
    Birinchi yetib borgan bosqichda to‘xtaydi (xodim botni bloklagan bo‘lsa,
    xabar yo‘qolmaydi). also_admins=True bo‘lsa administratorlar har holda
    xabardor qilinadi.
    """
    tried: set[int] = set()

    async def send(recipients: set[int]) -> bool:
        delivered_any = False
        for recipient in recipients:
            if recipient in tried:
                continue
            tried.add(recipient)
            try:
                await bot.send_message(recipient, text, reply_markup=reply_markup)
                delivered_any = True
            except TelegramAPIError as exc:
                logger.warning("Xabar %s ga yetkazilmadi: %s", recipient, exc)
        return delivered_any

    delivered = False
    if staff_telegram_id is not None:
        delivered = await send({staff_telegram_id})
    if not delivered and STAFF_CHAT_ID is not None:
        delivered = await send({STAFF_CHAT_ID})
    if also_admins or not delivered:
        delivered = await send(_admin_ids()) or delivered
    return delivered


async def _notify_booking_staff(
    bot: Bot, booking_id: int, assigned_staff_id: Optional[int]
) -> bool:
    booking = get_booking(booking_id)
    if booking is None:
        logger.error("Bron #%s xabar yuborishdan oldin topilmadi", booking_id)
        return False
    text = UI.staff_booking_card(
        booking_id,
        booking["requester_name"] or "Talaba",
        booking["group_name"] or "—",
        _room_label(booking),
        booking["building_name"],
        booking["floor_number"],
        booking["booking_date"],
        booking["start_time"],
        booking["end_time"],
    )
    delivered = await _send_to_responsible(
        bot, assigned_staff_id, text, UI.decision_keyboard(booking_id)
    )
    if not delivered:
        logger.warning("Bron #%s uchun mas’ul xodim topilmadi", booking_id)
    return delivered


async def _notify_opening_problem(bot: Bot, booking_id: int) -> bool:
    """11.3: talaba «Yo‘q» dedi — mas’ul xodim va administratorga ogohlantirish."""
    booking = get_booking(booking_id)
    if booking is None:
        logger.error("Ochish muammosi uchun bron #%s topilmadi", booking_id)
        return False
    ends_at = datetime.strptime(
        f"{booking['booking_date']} {booking['end_time']}", "%Y-%m-%d %H:%M"
    )
    can_confirm = booking["opening_confirmed_at"] is None and config.now() <= ends_at
    if booking["opening_confirmed_at"]:
        explanation = (
            f"Xodim xonani {UI.clock(booking['opening_confirmed_at'])} da ochilgan deb "
            "qayd etgan, talaba esa ochilmaganini bildirdi. Holatni aniqlab, "
            "<b>«Hal qilindi»</b> tugmasini bosing."
        )
    elif can_confirm:
        explanation = (
            "Talaba xona o‘z vaqtida ochilmaganini bildirdi. Xonani ochgach, "
            "<b>«Xonani ochdim»</b> tugmasini bosing."
        )
    else:
        explanation = (
            "Talaba xona o‘z vaqtida ochilmaganini bildirdi. Holatni aniqlab, "
            "<b>«Hal qilindi»</b> tugmasini bosing."
        )
    late = config.now() > ends_at
    text = UI.card(
        "Kechikkan murojaat · xona ochilmadi" if late else "Zudlik bilan · xona ochilmadi",
        "\n".join(
            [
                UI.value_line(
                    "Bron", f"#{booking_id} · {booking['requester_name'] or 'Talaba'}"
                ),
                UI.value_line("Xona", _room_label(booking)),
                UI.value_line(
                    "Sana va vaqt",
                    f"{booking['booking_date']} · {booking['start_time']}–{booking['end_time']}",
                ),
                explanation,
            ]
        ),
    )
    delivered = await _send_to_responsible(
        bot,
        booking["staff_telegram_id"],
        text,
        UI.opening_problem_keyboard(booking_id, can_confirm),
        also_admins=True,
    )
    if not delivered:
        logger.error("Bron #%s bo‘yicha ogohlantirish oluvchisi yo‘q", booking_id)
    mark_problem_notified(booking_id)
    return delivered


async def _announce_resolution(bot: Bot, booking: Any, actor_id: int) -> None:
    """«Yo‘q» murojaati yopilgani haqida talaba va administratorlarga xabar."""
    room = UI.safe(_room_label(booking))
    if booking["opening_confirmed_at"]:
        student_body = (
            f"<b>{room}-xona</b> ochilgani mas’ul xodim tomonidan qayd etildi."
        )
    else:
        student_body = (
            f"<b>{room}-xona</b> bo‘yicha murojaatingiz ko‘rib chiqildi va yopildi."
        )
    try:
        await bot.send_message(
            booking["requester_telegram_id"],
            UI.card("Muammo hal qilindi", student_body),
        )
    except TelegramAPIError:
        logger.exception(
            "Bron #%s bo‘yicha hal bo‘lgani talabaga yetkazilmadi", booking["id"]
        )
    admin_text = UI.card(
        "Muammo hal qilindi",
        f"#{booking['id']} · <b>{room}-xona</b> · "
        f"{UI.safe(booking['booking_date'])} {UI.safe(booking['start_time'])} — "
        "ochilmagan degan murojaat yopildi.",
    )
    for admin_id in _admin_ids() - {actor_id}:
        try:
            await bot.send_message(admin_id, admin_text)
        except TelegramAPIError:
            logger.exception(
                "Bron #%s bo‘yicha yechim adminlarga yuborilmadi", booking["id"]
            )


# ---------------------------------------------------------------------------
# Rejalashtiruvchi: har POLL_INTERVAL_SECONDS da bir aylanadi
# ---------------------------------------------------------------------------
_event_attempts: dict[tuple[int, str], int] = {}


async def _process_expired_requests(bot: Bot) -> None:
    """Xodim vaqtida ko‘rib chiqmagan so‘rovlar yopiladi, talaba xabardor qilinadi."""
    for row in expire_pending_bookings():
        text = UI.card(
            f"Bron so‘rovi yopildi · #{row['id']}",
            "\n".join(
                [
                    UI.value_line("Xona", _room_label(row)),
                    UI.value_line(
                        "Vaqt",
                        f"{row['booking_date']} · {row['start_time']}–{row['end_time']}",
                    ),
                    "Mas’ul xodim so‘rovni vaqtida ko‘rib chiqmadi. "
                    "Boshqa vaqtga qayta bron qilishingiz mumkin.",
                ]
            ),
        )
        try:
            await bot.send_message(row["requester_id"], text)
        except TelegramAPIError as exc:
            logger.warning(
                "Bron #%s yopilgani talabaga yetkazilmadi: %s", row["id"], exc
            )


async def _handle_booking_event(bot: Bot, event: Any) -> None:
    """Bitta «ochish»/«yopish» eslatmasi."""
    key = (event["id"], event["event_type"])
    is_open = event["event_type"] == "open"
    event_text = UI.card(
        f"Vaqt eslatmasi · #{event['id']}",
        "\n".join(
            [
                "<b>Xonani ochish vaqti</b>"
                if is_open
                else "<b>Bron tugadi · xonani qabul qilib, qulflang</b>",
                UI.value_line("Xona", _room_label(event)),
                UI.value_line("Bino", event["building_name"]),
                UI.value_line("Vaqt", f"{event['start_time']} — {event['end_time']}"),
            ]
        ),
    )
    delivered = await _send_to_responsible(
        bot,
        event["staff_telegram_id"],
        event_text,
        UI.opening_confirmation_keyboard(event["id"]) if is_open else None,
    )
    if not delivered:
        attempts = _event_attempts.get(key, 0) + 1
        _event_attempts[key] = attempts
        if attempts < EVENT_MAX_ATTEMPTS:
            return  # keyingi aylanishda yana urinamiz
        logger.error(
            "Bron #%s: «%s» eslatmasini hech kimga yetkazib bo‘lmadi",
            event["id"],
            event["event_type"],
        )
    _event_attempts.pop(key, None)
    # Avval bazaga yozamiz: eslatma ikki marta ketmaydi va bron holati
    # (yopilganda «completed») xabar yetib borishiga bog‘liq bo‘lib qolmaydi.
    mark_booking_event_sent(event["id"], event["event_type"])

    if delivered:
        note = "Mas’ul xodimga eslatma yuborildi."
    else:
        note = "Mas’ul xodimga eslatma yetkazilmadi. Administratorga murojaat qiling."
    user_text = UI.card(
        "Bron boshlandi" if is_open else "Bron yakunlandi",
        UI.value_line("Xona", _room_label(event)) + "\n" + note,
    )
    try:
        await bot.send_message(event["requester_id"], user_text)
    except TelegramAPIError as exc:
        logger.warning(
            "Bron #%s bo‘yicha talabaga eslatma yuborilmadi: %s", event["id"], exc
        )


async def _process_booking_events(bot: Bot) -> None:
    for event in get_due_booking_events():
        try:
            await _handle_booking_event(bot, event)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — bitta bron qolganlarini to‘xtatmasin
            logger.exception("Bron #%s eslatmasida xatolik", event["id"])


async def _ask_opening_feedback(bot: Bot, event: Any) -> None:
    """11.1: talabaga «xona o‘z vaqtida ochib berildimi?» savolini yuboradi."""
    claimed_at = claim_opening_feedback(event["id"])
    if claimed_at is None:
        return
    prompt = UI.opening_feedback_prompt(
        _room_label(event),
        event["booking_date"],
        event["start_time"],
        event["end_time"],
    )
    try:
        await bot.send_message(
            event["requester_id"],
            prompt,
            reply_markup=UI.opening_feedback_keyboard(event["id"]),
        )
    except (TelegramForbiddenError, TelegramBadRequest, TelegramNotFound) as exc:
        # Talaba botni bloklagan yoki chat yo‘q: qayta urinish foydasiz.
        # So‘rov yo‘qolmaydi — «javobsiz» sifatida ro‘yxat va statistikada turadi.
        mark_opening_feedback_failed(event["id"])
        logger.warning("Bron #%s: savolni yetkazib bo‘lmadi: %s", event["id"], exc)
        return
    except TelegramAPIError as exc:
        attempts = release_opening_feedback_claim(event["id"], claimed_at)
        if attempts >= FEEDBACK_MAX_ATTEMPTS:
            mark_opening_feedback_failed(event["id"])
        logger.warning(
            "Bron #%s: savol yuborilmadi (%s-urinish): %s", event["id"], attempts, exc
        )
        return
    except BaseException:
        release_opening_feedback_claim(event["id"], claimed_at)
        raise

    # Xabar ketdi — endi bazaga belgilaymiz. Baza band bo‘lsa, bir necha marta
    # urinamiz: aks holda savol 2 daqiqadan keyin takror ketishi mumkin edi.
    for attempt in range(3):
        try:
            mark_opening_feedback_sent(event["id"], claimed_at)
            return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception(
                "Bron #%s: yuborilgan savol bazada belgilanmadi (%s-urinish)",
                event["id"],
                attempt + 1,
            )
            await asyncio.sleep(1)


async def _process_opening_feedback(bot: Bot) -> None:
    for event in get_due_opening_feedback():
        try:
            await _ask_opening_feedback(bot, event)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Bron #%s bo‘yicha talaba fikri so‘ralmadi", event["id"])


async def _process_problem_reminders(bot: Bot) -> None:
    """11.3: «Yo‘q» murojaati yopilmasa, mas’ul xodim va administratorga eslatiladi."""
    for row in get_due_problem_reminders():
        try:
            asked = datetime.strptime(row["feedback_answered_at"], "%Y-%m-%d %H:%M:%S")
            minutes = max(0, int((config.now() - asked).total_seconds() // 60))
            text = UI.card(
                f"Eslatma · murojaat hali yopilmagan · #{row['id']}",
                "\n".join(
                    [
                        UI.value_line("Xona", _room_label(row)),
                        UI.value_line("Talaba", row["requester_name"] or "Talaba"),
                        UI.value_line(
                            "Bron",
                            f"{row['booking_date']} · {row['start_time']}–{row['end_time']}",
                        ),
                        f"Talaba xona ochilmaganini {minutes} daqiqa oldin bildirgan. "
                        "Holatni hal qilib, tugmani bosing.",
                    ]
                ),
            )
            ends_at = datetime.strptime(
                f"{row['booking_date']} {row['end_time']}", "%Y-%m-%d %H:%M"
            )
            can_confirm = row["opening_confirmed_at"] is None and config.now() <= ends_at
            await _send_to_responsible(
                bot,
                row["staff_telegram_id"],
                text,
                UI.opening_problem_keyboard(row["id"], can_confirm),
                also_admins=True,
            )
            mark_problem_reminded(row["id"])
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Bron #%s bo‘yicha eslatma yuborilmadi", row["id"])


async def _booking_scheduler(bot: Bot) -> None:
    """Hech qanday xato siklni to‘xtatmaydi: har qadam alohida himoyalangan."""
    steps = (
        _process_expired_requests,
        _process_booking_events,
        _process_opening_feedback,
        _process_problem_reminders,
    )
    while True:
        for step in steps:
            try:
                await step(bot)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Rejalashtiruvchi qadamida xatolik: %s", step.__name__)
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


@dp.message(CommandStart())
async def command_start(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    await state.clear()
    if _is_registered(message.from_user.id):
        user = get_user(message.from_user.id)
        await _start_inline_message(
            message,
            UI.home_text(user["first_name"] if user else None),
            _main_menu(message.from_user.id),
        )
        return
    await state.set_state(RegistrationStates.first_name)
    sent = await _start_inline_message(
        message,
        UI.registration_prompt(1, "Ism", "Ismingizni kiriting."),
        UI.registration_cancel_keyboard(),
    )
    await state.update_data(prompt_message_id=sent.message_id)


@dp.message(RegistrationStates.first_name, NOT_COMMAND)
async def registration_first_name(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not value or len(value) > 80:
        await _store_prompt(
            message.bot,
            message.chat.id,
            state,
            UI.registration_prompt(1, "Ism", "Ism 1–80 ta belgi bo‘lsin. Qayta kiriting."),
            UI.registration_cancel_keyboard(),
        )
        return
    await state.update_data(first_name=value)
    await state.set_state(RegistrationStates.last_name)
    await _store_prompt(
        message.bot,
        message.chat.id,
        state,
        UI.registration_prompt(2, "Familiya", "Familiyangizni kiriting."),
        UI.registration_cancel_keyboard(),
    )


@dp.message(RegistrationStates.last_name, NOT_COMMAND)
async def registration_last_name(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not value or len(value) > 80:
        await _store_prompt(
            message.bot,
            message.chat.id,
            state,
            UI.registration_prompt(
                2, "Familiya", "Familiya 1–80 ta belgi bo‘lsin. Qayta kiriting."
            ),
            UI.registration_cancel_keyboard(),
        )
        return
    await state.update_data(last_name=value)
    await state.set_state(RegistrationStates.group_name)
    await _store_prompt(
        message.bot,
        message.chat.id,
        state,
        UI.registration_prompt(3, "Guruh", "Guruhingizni kiriting. Masalan: 25-408."),
        UI.registration_cancel_keyboard(),
    )


@dp.message(RegistrationStates.group_name, NOT_COMMAND)
async def registration_group(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    value = (message.text or "").strip()
    if not value or len(value) > 40:
        await _store_prompt(
            message.bot,
            message.chat.id,
            state,
            UI.registration_prompt(
                3, "Guruh", "Guruh nomi 1–40 ta belgi bo‘lsin. Qayta kiriting."
            ),
            UI.registration_cancel_keyboard(),
        )
        return
    data = await state.get_data()
    register_user(
        message.from_user.id,
        data["first_name"],
        data["last_name"],
        value,
    )
    await _store_prompt(
        message.bot,
        message.chat.id,
        state,
        UI.card("Ro‘yxatdan o‘tish yakunlandi", "Menyudan kerakli bo‘limni tanlang."),
        _main_menu(message.from_user.id),
    )
    await state.clear()


@dp.message(Command("cancel"))
async def cancel_state(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user:
        await message.answer(
            UI.card("Amal bekor qilindi", "Bosh menyudan davom etishingiz mumkin."),
            reply_markup=_main_menu(message.from_user.id),
        )


@dp.message(Command("help"))
async def command_help(message: Message) -> None:
    await message.answer(
        UI.help_text(),
        reply_markup=UI.navigation_keyboard(),
    )


@dp.message(Command("schedule"))
async def command_schedule(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        UI.schedule_text(),
        reply_markup=UI.schedule_keyboard(),
    )


@dp.message(Command("id"))
async def command_id(message: Message) -> None:
    """Telegram ID ni ko‘rsatadi — ADMIN_IDS ga yozish yoki xodim biriktirish uchun."""
    if message.from_user is None:
        return
    await message.answer(
        UI.card(
            "Telegram ID",
            f"<code>{message.from_user.id}</code>\n"
            "Administrator qilish uchun shu raqam <code>.env</code> faylidagi "
            "<code>ADMIN_IDS</code> ga yoziladi.",
        )
    )


def _admin_panel_keyboard() -> InlineKeyboardMarkup:
    return UI.admin_keyboard()


async def _show_admin_panel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        UI.card("Boshqaruv", "Tizim boshqaruvini tanlang."),
        reply_markup=_admin_panel_keyboard(),
    )


@dp.message(Command("admin"))
async def command_admin(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        await message.answer(UI.card("Ruxsat yo‘q", "Bu bo‘lim administratorlar uchun."))
        return
    await _show_admin_panel(message, state)


@dp.callback_query(F.data.startswith("admin:"))
async def admin_action(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q.", show_alert=True)
        return
    action = (callback.data or "").split(":", 1)[1]
    await callback.answer()
    if action == "home":
        await state.clear()
        await _edit_callback(
            callback,
            UI.card("Boshqaruv", "Tizim boshqaruvini tanlang."),
            _admin_panel_keyboard(),
        )
        return
    if action == "stats":
        stats = get_admin_statistics()
        counts = stats["bookings"]
        opening = stats["opening_feedback"]
        lines = [
            UI.value_line("Jami bronlar", counts["total"]),
            UI.value_line("Kutilmoqda", counts["pending"]),
            UI.value_line("Tasdiqlangan", counts["approved"]),
            UI.value_line("Rad etilgan", counts["rejected"]),
            UI.value_line("Yakunlangan", counts["completed"]),
            UI.value_line("Muddati o‘tgan", counts["expired"]),
            UI.value_line("Talaba bekor qilgan", counts["cancelled"]),
            UI.value_line("Fikr-mulohazalar", stats["feedback_count"]),
            "<b>Ko‘p band qilingan xonalar</b>",
        ]
        lines.extend(
            UI.value_line(
                row["room_number"] or row["name"],
                f"{row['booking_count']} bron",
            )
            for row in stats["top_rooms"]
        )

        def delay_summary(value: Optional[float]) -> str:
            return f"{value:.1f} daqiqa" if value is not None else "—"

        unanswered = str(opening["unanswered"])
        if opening["undelivered"]:
            unanswered += f" (shundan {opening['undelivered']} tasiga savol yetmagan)"
        not_opened = str(opening["no"])
        if opening["open_problems"]:
            not_opened += f" (hal qilinmagan: {opening['open_problems']})"
        average = delay_summary(opening["average_delay"])
        if opening["delay_count"]:
            average += f" ({opening['delay_count']} ta qayd bo‘yicha)"
        lines.extend(
            [
                "<b>Xona ochilishi · talabalar javobi</b>",
                UI.value_line("Jami ochish so‘rovlari", opening["total"]),
                UI.value_line("O‘z vaqtida ochilgan", opening["yes"]),
                UI.value_line("O‘z vaqtida ochilmagan", not_opened),
                UI.value_line("Talaba javob bermagan", unanswered),
                UI.value_line("O‘rtacha ochish kechikishi", average),
                UI.value_line("Xodim ochilishni qayd etmagan", opening["not_confirmed"]),
                "<b>Xodimlar bo‘yicha natija</b>",
            ]
        )
        if not stats["staff_opening_stats"]:
            lines.append("Hozircha ma’lumot yo‘q.")
        for row in stats["staff_opening_stats"][:15]:
            staff_result = (
                f"{row['total']} ta so‘rov: {row['yes']} ha · {row['no']} yo‘q · "
                f"{row['unanswered']} javobsiz · o‘rtacha kechikish "
                f"{delay_summary(row['average_delay'])}"
            )
            if row["not_confirmed"]:
                staff_result += f" · {row['not_confirmed']} tasi qayd etilmagan"
            lines.append(UI.value_line(row["staff_name"], staff_result))
        await _edit_callback(
            callback,
            UI.card("Statistika", "\n".join(lines)),
            UI.navigation_keyboard("admin:home"),
        )
        return
    if action == "opening":
        await _show_followups(callback, "p", 0, answered=True)
        return
    if action == "addroom":
        await state.set_state(AdminStates.room_building)
        await _edit_prompt_from_callback(
            callback,
            state,
            UI.card("Xona qo‘shish · 1/5", "Bino nomini yuboring."),
            UI.admin_cancel_keyboard(),
        )
        return
    if action == "block":
        await state.set_state(AdminStates.block_room)
        await _edit_prompt_from_callback(
            callback,
            state,
            UI.card("Xona holati", "Xona raqamini kiriting."),
            UI.admin_cancel_keyboard(),
        )
        return
    if action == "schedule":
        await state.set_state(AdminStates.schedule)
        await _edit_prompt_from_callback(
            callback,
            state,
            UI.card(
                "Dars jadvali",
                "Bitta qatorda yuboring:\n"
                "<code>xona|kun(0–6)|HH:MM|HH:MM|fan</code>",
            ),
            UI.admin_cancel_keyboard(),
        )
        return
    if action == "assign":
        buildings = get_buildings()
        building_text = "\n".join(
            UI.value_line(row["id"], row["name"]) for row in buildings
        ) or "Bazaga avval bino kiriting."
        await state.set_state(AdminStates.assign_staff)
        await _edit_prompt_from_callback(
            callback,
            state,
            UI.card(
                "Xodim biriktirish",
                "Format: <code>telegram_id|bino_id|qavat</code> "
                "(<code>*</code> — butun bino).\n"
                f"<b>Bino IDlari</b>\n{building_text}\n"
                "Xodim avval <code>/start</code> qilgan bo‘lishi kerak.",
            ),
            UI.admin_cancel_keyboard(),
        )
        return
    if action == "pending":
        bookings = get_pending_bookings()
        if not bookings:
            await _edit_callback(
                callback,
                UI.card("Bronlar", "Kutilayotgan bronlar yo‘q."),
                UI.navigation_keyboard("admin:home"),
            )
            return
        booking_cards = []
        for booking in bookings:
            booking_cards.append(
                UI.card(
                    f"Bron · #{booking['id']}",
                    "\n".join(
                        [
                            UI.value_line("Talaba", booking["full_name"] or "—"),
                            UI.value_line(
                                "Xona", booking["room_number"] or booking["room_name"]
                            ),
                            UI.value_line(
                                "Joylashuv",
                                f"{booking['building_name']}, "
                                f"{booking['floor_number']}-qavat",
                            ),
                            UI.value_line(
                                "Vaqt",
                                f"{booking['booking_date']} · "
                                f"{booking['start_time']}–{booking['end_time']}",
                            ),
                        ]
                    ),
                )
            )
        await _edit_callback(
            callback,
            "\n\n".join(booking_cards),
            UI.pending_bookings_keyboard([booking["id"] for booking in bookings]),
        )
        return
    if action == "feedbacks":
        feedbacks = get_feedbacks(limit=6)
        if not feedbacks:
            await _edit_callback(
                callback,
                UI.card("Fikr-mulohazalar", "Hozircha fikr-mulohaza yo‘q."),
                UI.navigation_keyboard("admin:home"),
            )
            return
        cards = []
        for item in feedbacks:
            cards.append(
                UI.card(
                    f"Fikr · #{item['id']}",
                    f"{UI.value_line('Muallif', item['full_name'] or '—')}\n"
                    f"{UI.value_line('Sana', item['created_at'])}\n"
                    f"{UI.safe(item['feedback_text'][:300])}",
                )
            )
        await _edit_callback(
            callback,
            "\n\n".join(cards),
            UI.navigation_keyboard("admin:home"),
        )


@dp.message(AdminStates.room_building, NOT_COMMAND)
async def admin_room_building(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not value or len(value) > 100:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shish · 1/5", "Bino nomini 1–100 ta belgi bilan kiriting."),
            UI.admin_cancel_keyboard(),
        )
        return
    await state.update_data(building_name=value)
    await state.set_state(AdminStates.room_floor)
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Xona qo‘shish · 2/5", "Qavat raqamini kiriting. 0 ham mumkin."),
        UI.admin_cancel_keyboard(),
    )


@dp.message(AdminStates.room_floor, NOT_COMMAND)
async def admin_room_floor(message: Message, state: FSMContext) -> None:
    try:
        floor = int((message.text or "").strip())
        if floor < 0:
            raise ValueError
    except ValueError:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shish · 2/5", "Qavat 0 yoki undan katta butun son bo‘lsin."),
            UI.admin_cancel_keyboard(),
        )
        return
    await state.update_data(floor_number=floor)
    await state.set_state(AdminStates.room_number)
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Xona qo‘shish · 3/5", "Xona raqamini kiriting. Masalan: <code>222</code>."),
        UI.admin_cancel_keyboard(),
    )


@dp.message(AdminStates.room_number, NOT_COMMAND)
async def admin_room_number(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,20}", value):
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shish · 3/5", "Faqat harf, raqam va chiziqcha ishlating."),
            UI.admin_cancel_keyboard(),
        )
        return
    await state.update_data(room_number=value)
    await state.set_state(AdminStates.room_type)
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card(
            "Xona qo‘shish · 4/5",
            "Xona turini kiriting: <code>auditoriya</code>, "
            "<code>laboratoriya</code>, <code>majlis_zali</code>.",
        ),
        UI.admin_cancel_keyboard(),
    )


@dp.message(AdminStates.room_type, NOT_COMMAND)
async def admin_room_type(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{2,40}", value):
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shish · 4/5", "Turda lotin harfi, raqam va _ ishlating."),
            UI.admin_cancel_keyboard(),
        )
        return
    await state.update_data(room_type=value)
    await state.set_state(AdminStates.room_capacity)
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Xona qo‘shish · 5/5", "Sig‘imni kishi sonida kiriting."),
        UI.admin_cancel_keyboard(),
    )


@dp.message(AdminStates.room_capacity, NOT_COMMAND)
async def admin_room_capacity(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    try:
        capacity = int((message.text or "").strip())
        if capacity < 1 or capacity > 1000:
            raise ValueError
    except ValueError:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shish · 5/5", "Sig‘im 1–1000 oralig‘idagi butun son bo‘lsin."),
            UI.admin_cancel_keyboard(),
        )
        return
    data = await state.get_data()
    try:
        room_id = add_room(
            data["building_name"],
            data["floor_number"],
            data["room_number"],
            data["room_type"],
            capacity,
        )
    except ValueError as exc:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona qo‘shilmadi", UI.safe(exc)),
            UI.navigation_keyboard("admin:home"),
        )
        await state.clear()
        return
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Xona qo‘shildi", UI.value_line("ID", room_id)),
        UI.navigation_keyboard("admin:home"),
    )
    await state.clear()


@dp.message(AdminStates.block_room, NOT_COMMAND)
async def admin_block_room(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    room = get_room_by_number((message.text or "").strip())
    if room is None:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona holati", "Raqam topilmadi. Qayta kiriting."),
            UI.admin_cancel_keyboard(),
        )
        return
    success, blocked, result = toggle_room_block(
        room["id"], message.from_user.id, admin_override=_is_admin(message.from_user.id)
    )
    if not success:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona holati", UI.safe(result)),
            UI.admin_cancel_keyboard(),
        )
        return
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card(
            "Xona holati yangilandi",
            f"{UI.value_line('Xona', room['room_number'] or room['name'])}\n"
            f"{'🔴 Bloklangan' if blocked else '🟢 Foydalanish mumkin'}",
        ),
        UI.navigation_keyboard("admin:home"),
    )
    await state.clear()


@dp.message(AdminStates.schedule, NOT_COMMAND)
async def admin_add_schedule(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split("|", 4)
    if len(parts) != 5:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Dars jadvali", "Format: <code>xona|kun|boshlanish|tugash|fan</code>."),
            UI.admin_cancel_keyboard(),
        )
        return
    try:
        schedule_id = add_class_schedule(
            parts[0].strip(),
            int(parts[1].strip()),
            parts[2].strip(),
            parts[3].strip(),
            parts[4].strip(),
        )
    except ValueError as exc:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Jadval kiritilmadi", UI.safe(exc)),
            UI.admin_cancel_keyboard(),
        )
        return
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Jadval qo‘shildi", UI.value_line("ID", schedule_id)),
        UI.navigation_keyboard("admin:home"),
    )
    await state.clear()


@dp.message(AdminStates.assign_staff, NOT_COMMAND)
async def admin_assign_staff(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split("|")
    if len(parts) != 3:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xodim biriktirish", "Format: <code>telegram_id|bino_id|qavat</code> yoki <code>*</code>."),
            UI.admin_cancel_keyboard(),
        )
        return
    try:
        telegram_id = int(parts[0].strip())
        building_id = int(parts[1].strip())
        floor_text = parts[2].strip()
        floor_number = None if floor_text == "*" else int(floor_text)
        assign_staff(telegram_id, building_id, floor_number)
    except ValueError as exc:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Biriktirish bajarilmadi", UI.safe(exc)),
            UI.admin_cancel_keyboard(),
        )
        return
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Xodim biriktirildi", "Mas’ul hudud saqlandi."),
        UI.navigation_keyboard("admin:home"),
    )
    await state.clear()


@dp.message(F.text == "📅 Xona bron qilish")
async def start_booking(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_registered(message.from_user.id):
        await message.answer(UI.card("Ro‘yxatdan o‘tish kerak", "Davom etish uchun /start bosing."))
        return
    await state.clear()
    await state.set_state(BookingStates.room_number)
    sent = await message.answer(
        UI.booking_room_prompt(), reply_markup=UI.navigation_keyboard()
    )
    await state.update_data(prompt_message_id=sent.message_id)


@dp.message(Command("book"))
@dp.message(Command("booking"))
async def command_book(message: Message, state: FSMContext) -> None:
    await start_booking(message, state)


@dp.callback_query(F.data == "menu:book")
async def menu_book(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if not _is_registered(callback.from_user.id):
        await callback.answer("Avval /start orqali ro‘yxatdan o‘ting.", show_alert=True)
        await _edit_callback(
            callback,
            UI.card("Ro‘yxatdan o‘tish kerak", "Davom etish uchun /start bosing."),
            UI.navigation_keyboard(),
        )
        return
    await state.set_state(BookingStates.room_number)
    await callback.answer()
    await _edit_prompt_from_callback(
        callback, state, UI.booking_room_prompt(), UI.navigation_keyboard()
    )


@dp.callback_query(F.data == "book:restart")
async def restart_booking(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BookingStates.room_number)
    await callback.answer()
    await _edit_prompt_from_callback(
        callback, state, UI.booking_room_prompt(), UI.navigation_keyboard()
    )


@dp.message(BookingStates.room_number, NOT_COMMAND)
async def booking_room_number(message: Message, state: FSMContext) -> None:
    room_number = (message.text or "").strip()
    if not room_number or len(room_number) > 20:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Bron qilish · 1/3", "Xona raqamini to‘g‘ri kiriting."),
            UI.navigation_keyboard(),
        )
        return
    room = get_room_by_number(room_number)
    if room is None:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona topilmadi", "Raqamni tekshirib, qayta yuboring."),
            UI.navigation_keyboard(),
        )
        return
    if room["is_blocked"]:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Xona band", "🔴 Xona vaqtincha foydalanish uchun yopiq."),
            UI.navigation_keyboard(),
        )
        return
    canonical_number = room["room_number"] or room["name"]
    await state.update_data(room_number=canonical_number)
    await state.set_state(BookingStates.booking_date)
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.booking_date_prompt(canonical_number),
        UI.booking_date_keyboard(),
    )


@dp.message(BookingStates.booking_date, NOT_COMMAND)
async def booking_date_text(message: Message, state: FSMContext) -> None:
    """Kun tugma bilan tanlanadi; matn yozilsa, so‘rov qayta ko‘rsatiladi."""
    room_number = (await state.get_data()).get("room_number", "")
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card(
            f"{UI.safe(room_number)}-xona · 2/3",
            "Kunni pastdagi tugmalardan tanlang: bugun yoki ertaga.",
        ),
        UI.booking_date_keyboard(),
    )


@dp.callback_query(F.data.startswith("bookdate:"))
async def booking_choose_date(callback: CallbackQuery, state: FSMContext) -> None:
    chosen = (callback.data or "").split(":", 1)[1]
    data = await state.get_data()
    today = config.now().date()
    allowed = {today.isoformat(), (today + timedelta(days=1)).isoformat()}
    if (
        await state.get_state() != BookingStates.booking_date.state
        or "room_number" not in data
        or chosen not in allowed
    ):
        await callback.answer("Bron qilishni qaytadan boshlang: /book", show_alert=True)
        return
    await callback.answer()
    await state.update_data(booking_date=chosen)
    await state.set_state(BookingStates.start_time)
    await _edit_prompt_from_callback(
        callback,
        state,
        UI.booking_time_prompt(data["room_number"], chosen),
        UI.navigation_keyboard("book:restart"),
    )


@dp.message(BookingStates.start_time, NOT_COMMAND)
async def booking_start_time(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    start_time = (message.text or "").strip()
    try:
        parsed = datetime.strptime(start_time, "%H:%M")
        if parsed.strftime("%H:%M") != start_time:
            raise ValueError
    except ValueError:
        room_number = (await state.get_data()).get("room_number", "")
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card(
                f"{UI.safe(room_number)}-xona · 3/3",
                "Vaqtni <code>HH:MM</code> formatida kiriting. Masalan: <code>13:30</code>.",
            ),
            UI.navigation_keyboard("book:restart"),
        )
        return
    data = await state.get_data()
    booking_date = data.get("booking_date") or config.now().date().isoformat()
    booking_id, staff_telegram_id, reason = create_booking(
        message.from_user.id,
        data["room_number"],
        booking_date,
        start_time,
    )
    if booking_id is None:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card(
                "Vaqt band",
                f"{UI.safe(reason)}\nBoshqa vaqt kiriting: <code>HH:MM</code>.",
            ),
            UI.navigation_keyboard("book:restart"),
        )
        return

    booking = get_booking(booking_id)
    if booking is None:
        logger.error("Yaratilgan bron #%s topilmadi", booking_id)
        await state.clear()
        await message.answer(UI.card("Xatolik", "Bron saqlandi, ammo chekni yuklab bo‘lmadi."))
        return
    staff_delivered = await _notify_booking_staff(
        message.bot, booking_id, staff_telegram_id
    )
    receipt = UI.booking_receipt(
        booking_id,
        booking["requester_name"] or "Talaba",
        booking["group_name"] or "—",
        booking["room_number"] or booking["room_name"],
        booking["building_name"],
        booking["floor_number"],
        booking["booking_date"],
        booking["start_time"],
        booking["end_time"],
    )
    if not staff_delivered:
        receipt += "\n\n<b>Eslatma:</b> Mas’ulga xabar yetkazilmadi. Administratorga murojaat qiling."
    await _store_prompt(
        message.bot,
        message.chat.id,
        state,
        receipt,
        _main_menu(message.from_user.id),
    )
    await state.clear()


@dp.message(F.text == "🏫 Bo‘sh xonalarni ko‘rish")
async def browse_rooms(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not get_room_types():
        await message.answer(UI.card("Xonalar", "Hozircha xonalar kiritilmagan."))
        return
    await message.answer(
        UI.card("Xonalarni ko‘rish", "Turini tanlang."),
        reply_markup=_booking_menu_keyboard(),
    )


@dp.message(Command("rooms"))
async def command_rooms(message: Message, state: FSMContext) -> None:
    await browse_rooms(message, state)


@dp.callback_query(F.data.startswith("viewtype:"))
async def browse_choose_date(callback: CallbackQuery) -> None:
    room_type = (callback.data or "").split(":", 1)[1]
    await callback.answer()
    await _edit_callback(
        callback,
        UI.card("Sanani tanlang", UI.safe(_room_type_label(room_type))),
        UI.date_keyboard(room_type),
    )


@dp.callback_query(F.data.startswith("viewdate:"))
async def browse_choose_building(callback: CallbackQuery) -> None:
    _, room_type, booking_date = (callback.data or "").split(":", 2)
    buildings = get_buildings_for_type(room_type)
    if not buildings:
        await callback.answer("Bu turdagi xona topilmadi.", show_alert=True)
        return
    await callback.answer()
    await _edit_callback(
        callback,
        UI.card(
            "Binoni tanlang",
            f"{UI.value_line('Sana', booking_date)}\n"
            "Yoki barcha mos xonalarni ko‘ring.",
        ),
        UI.buildings_keyboard(room_type, booking_date, buildings),
    )


@dp.callback_query(F.data.startswith("viewbuilding:"))
async def browse_choose_floor(callback: CallbackQuery) -> None:
    _, room_type, booking_date, building_text = (callback.data or "").split(":", 3)
    building_id = int(building_text)
    if building_id == 0:
        await callback.answer()
        await _show_rooms(callback, room_type, booking_date, None, None)
        return
    floors = get_floors_for_type(room_type, building_id)
    if not floors:
        await callback.answer("Bu binoda mos qavat topilmadi.", show_alert=True)
        return
    await callback.answer()
    await _edit_callback(
        callback,
        UI.card("Qavatni tanlang", "Barcha qavatlarni ham ko‘rishingiz mumkin."),
        UI.floors_keyboard(room_type, booking_date, building_id, floors),
    )


@dp.callback_query(F.data.startswith("viewfloor:"))
async def browse_rooms_by_floor(callback: CallbackQuery) -> None:
    _, room_type, booking_date, building_text, floor_text = (
        (callback.data or "").split(":", 4)
    )
    await callback.answer()
    await _show_rooms(
        callback,
        room_type,
        booking_date,
        int(building_text),
        int(floor_text) or None,
    )


@dp.callback_query(F.data.startswith("viewrooms:"))
async def browse_rooms_page(callback: CallbackQuery) -> None:
    _, room_type, booking_date, building_text, floor_text, page_text = (
        (callback.data or "").split(":", 5)
    )
    await callback.answer()
    await _show_rooms(
        callback,
        room_type,
        booking_date,
        int(building_text) or None,
        int(floor_text) or None,
        int(page_text),
    )


@dp.message(F.text == "📋 Mening bronlarim")
async def show_my_bookings(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user is None:
        return
    bookings = get_my_bookings(message.from_user.id)
    await message.answer(
        UI.my_bookings_card(bookings, BOOKING_STATUS_LABELS),
        reply_markup=UI.my_bookings_keyboard(bookings),
    )


@dp.message(Command("my"))
@dp.message(Command("mybookings"))
async def command_my_bookings(message: Message, state: FSMContext) -> None:
    await show_my_bookings(message, state)


@dp.callback_query(F.data.startswith("mycancel:"))
async def cancel_my_booking(callback: CallbackQuery) -> None:
    """Talaba boshlanmagan bronini bekor qiladi; mas’ul xodim xabardor qilinadi."""
    booking_id = _callback_id(callback.data)
    if booking_id is None:
        await callback.answer("Bron raqami noto‘g‘ri.", show_alert=True)
        return
    success, result, booking = cancel_booking(booking_id, callback.from_user.id)
    await callback.answer(result, show_alert=not success)
    rows = get_my_bookings(callback.from_user.id)
    await _edit_callback(
        callback,
        UI.my_bookings_card(rows, BOOKING_STATUS_LABELS),
        UI.my_bookings_keyboard(rows),
    )
    if not success or booking is None:
        return
    await _send_to_responsible(
        callback.bot,
        booking["staff_telegram_id"],
        UI.card(
            f"Bron bekor qilindi · #{booking_id}",
            "\n".join(
                [
                    UI.value_line("Talaba", booking["requester_name"] or "Talaba"),
                    UI.value_line("Xona", _room_label(booking)),
                    UI.value_line(
                        "Vaqt",
                        f"{booking['booking_date']} · "
                        f"{booking['start_time']}–{booking['end_time']}",
                    ),
                    "Talaba bronni o‘zi bekor qildi. Xona bu vaqtda bo‘sh.",
                ]
            ),
        ),
    )


@dp.callback_query(F.data.startswith("decision:"))
async def booking_decision(callback: CallbackQuery) -> None:
    _, action, booking_text = (callback.data or "").split(":", 2)
    if action not in {"approve", "reject"}:
        await callback.answer("Noma’lum qaror.", show_alert=True)
        return
    success, result, requester_id = decide_booking(
        int(booking_text),
        callback.from_user.id,
        action == "approve",
        admin_override=_is_admin(callback.from_user.id),
    )
    await callback.answer(result, show_alert=not success)
    if not success or requester_id is None:
        return
    booking = get_booking(int(booking_text))
    if booking is None:
        logger.error("Qaror berilgan bron #%s topilmadi", booking_text)
        return
    if action == "approve":
        response = UI.card(
            "Bron tasdiqlandi",
            "\n".join(
                [
                    UI.value_line(
                        "Xona", booking["room_number"] or booking["room_name"]
                    ),
                    UI.value_line("Sana", booking["booking_date"]),
                    UI.value_line(
                        "Vaqt", f"{booking['start_time']} — {booking['end_time']}"
                    ),
                ]
            ),
        )
    else:
        response = UI.card(
            "Bron rad etildi",
            UI.value_line(
                "Sabab",
                booking["rejection_reason"] or "Mas’ul xodim so‘rovni rad etdi.",
            ),
        )
    await _edit_callback(
        callback,
        UI.card(
            "Qaror saqlandi",
            f"#{UI.safe(booking_text)} · "
            f"{'Tasdiqlandi' if action == 'approve' else 'Rad etildi'}",
        ),
    )
    try:
        await callback.bot.send_message(requester_id, response)
    except TelegramAPIError:
        logger.exception("Bron #%s bo‘yicha talabaga xabar yuborilmadi", booking_text)


NO_ANSWER_TEXT = (
    "Javobingiz qabul qilindi. Mas’ul xodimga xabar yuborildi. "
    "Iltimos, xodim bilan bog‘lanishingizni kuting."
)


@dp.callback_query(F.data.startswith("openfb:"))
async def opening_feedback_answer(callback: CallbackQuery) -> None:
    """Talabaning «Ha» / «Yo‘q» javobi (11.2, 11.3, 11.5)."""
    parts = (callback.data or "").split(":")
    answer = {"yes": "YES", "no": "NO"}.get(parts[1]) if len(parts) == 3 else None
    if answer is None or not parts[2].isdigit():
        await callback.answer("Noma’lum javob.", show_alert=True)
        return
    booking_id = int(parts[2])

    success, result = answer_opening_feedback(booking_id, callback.from_user.id, answer)
    await callback.answer(result, show_alert=not success)
    if not success:
        if result == "Javobingiz avval saqlangan.":
            # eski xabarda tugmalar qolib ketgan bo‘lsa, ularni ham olib tashlaymiz
            await _edit_callback(
                callback,
                UI.card("Javob qayd etilgan", "Bu so‘rovga avval javob bergansiz."),
            )
        elif result == "Javob berish muddati o‘tgan.":
            await _edit_callback(
                callback,
                UI.card(
                    "Muddat o‘tgan",
                    f"Bu so‘rovga javob berish muddati ({FEEDBACK_ANSWER_HOURS} soat) tugagan.",
                ),
            )
        return

    if answer == "YES":
        await _edit_callback(
            callback,
            UI.card("Javob qayd etildi", "Rahmat! Xona o‘z vaqtida ochilgani qayd etildi."),
        )
        return

    # «Yo‘q»: avval tugmalarni olib tashlaymiz, keyin mas’ullarni ogohlantiramiz.
    await _edit_callback(callback, UI.card("Javob qayd etildi", "Javobingiz qabul qilindi."))
    delivered = await _notify_opening_problem(callback.bot, booking_id)
    message = (
        NO_ANSWER_TEXT
        if delivered
        else "Javobingiz qabul qilindi, ammo mas’ul xodimga xabar yetkazilmadi. "
        "Iltimos, administratorga murojaat qiling."
    )
    await _edit_callback(callback, UI.card("Yordam chaqirildi", message))


def _callback_id(data: Optional[str]) -> Optional[int]:
    """'prefix:<id>' ko‘rinishidagi callback_data dan bron raqamini oladi."""
    parts = (data or "").split(":")
    return int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else None


@dp.callback_query(F.data.startswith("openconfirm:"))
async def opening_confirmation(callback: CallbackQuery) -> None:
    """Xodim «Xonani ochdim»ni bosdi: haqiqiy ochish vaqti alohida saqlanadi."""
    booking_id = _callback_id(callback.data)
    if booking_id is None:
        await callback.answer("Bron raqami noto‘g‘ri.", show_alert=True)
        return
    success, result, _, resolved = confirm_booking_opening(
        booking_id,
        callback.from_user.id,
        admin_override=_is_admin(callback.from_user.id),
    )
    await callback.answer(result, show_alert=not success)
    if not success:
        return
    booking = get_booking(booking_id)
    if booking is None:
        logger.error("Ochish tasdiqlangan bron #%s topilmadi", booking_id)
        return
    await _edit_callback(callback, UI.opening_confirmed_card(booking))
    if resolved:
        await _announce_resolution(callback.bot, booking, callback.from_user.id)


@dp.callback_query(F.data.startswith("openresolve:"))
async def opening_resolution(callback: CallbackQuery) -> None:
    """«Yo‘q» murojaatini yopish (11.3: hal etilguncha nazoratda turadi)."""
    booking_id = _callback_id(callback.data)
    if booking_id is None:
        await callback.answer("Bron raqami noto‘g‘ri.", show_alert=True)
        return
    success, result, _ = resolve_opening_problem(
        booking_id,
        callback.from_user.id,
        admin_override=_is_admin(callback.from_user.id),
    )
    await callback.answer(result, show_alert=not success)
    if not success:
        return
    booking = get_booking(booking_id)
    if booking is None:
        logger.error("Yopilgan murojaat bo‘yicha bron #%s topilmadi", booking_id)
        return
    await _edit_callback(
        callback,
        UI.card(
            "Murojaat yopildi",
            "\n".join(
                [
                    UI.value_line("Bron", f"#{booking_id}"),
                    UI.value_line("Xona", _room_label(booking)),
                    UI.value_line("Yopilgan vaqt", UI.clock(booking["opening_resolved_at"])),
                ]
            ),
        ),
    )
    await _announce_resolution(callback.bot, booking, callback.from_user.id)


@dp.message(F.text == "💬 Fikr-mulohaza")
async def start_feedback(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_registered(message.from_user.id):
        await message.answer(UI.card("Ro‘yxatdan o‘tish kerak", "Davom etish uchun /start bosing."))
        return
    await state.clear()
    await state.set_state(FeedbackStates.text)
    sent = await message.answer(
        UI.card("Fikr-mulohaza", "Taklifingizni yuboring. Maksimum 3000 belgi."),
        reply_markup=UI.navigation_keyboard(),
    )
    await state.update_data(prompt_message_id=sent.message_id)


@dp.message(FeedbackStates.text, NOT_COMMAND)
async def save_feedback(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    text = (message.text or "").strip()
    if not text or len(text) > 3000:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Fikr-mulohaza", "Matn 1–3000 belgi bo‘lsin. Qayta yuboring."),
            UI.navigation_keyboard(),
        )
        return
    try:
        feedback_id = add_feedback(message.from_user.id, text)
    except ValueError as exc:
        await _store_prompt(
            message.bot, message.chat.id, state,
            UI.card("Fikr-mulohaza yuborilmadi", UI.safe(exc)),
            UI.navigation_keyboard(),
        )
        return
    await _store_prompt(
        message.bot, message.chat.id, state,
        UI.card("Rahmat", UI.value_line("Qabul qilindi", f"#{feedback_id}")),
        UI.navigation_keyboard(),
    )
    await state.clear()


def _staff_dashboard_view(
    telegram_id: int,
) -> tuple[str, Optional[InlineKeyboardMarkup]]:
    dashboard = get_staff_dashboard(telegram_id)
    if dashboard is None and not _is_admin(telegram_id):
        return UI.card("Ruxsat yo‘q", "Bu bo‘lim mas’ul xodimlar uchun."), None
    lines = []
    if dashboard is not None:
        rooms = dashboard["rooms"]
        staff_rows = dashboard["staff"]
        lines.append(UI.value_line("Boshqariladigan xonalar", len(rooms)))
        for item in staff_rows[:10]:
            floor = (
                f", {item['floor_number']}-qavat"
                if item["floor_number"] is not None
                else ", butun bino"
            )
            lines.append(
                UI.value_line(
                    item["full_name"] or "Xodim",
                    f"{item['building_name']}{floor}",
                )
            )
        return (
            UI.card("Xodim paneli", "\n".join(lines) or "Biriktirilgan xona yo‘q."),
            UI.staff_room_keyboard(rooms[:15]),
        )
    return UI.card("Admin paneli", "Boshqaruv uchun /admin buyrug‘idan foydalaning."), None


async def _send_staff_dashboard(message: Message, telegram_id: int) -> None:
    text, keyboard = _staff_dashboard_view(telegram_id)
    await message.answer(text, reply_markup=keyboard)


@dp.message(Command("staff"))
async def command_staff(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user:
        await _send_staff_dashboard(message, message.from_user.id)


@dp.message(F.text == "🛠 Admin / Xodim paneli")
async def staff_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user:
        if _is_admin(message.from_user.id):
            await message.answer(
                UI.card("Boshqaruv", "Tizim boshqaruvini tanlang."),
                reply_markup=_admin_panel_keyboard(),
            )
        else:
            await _send_staff_dashboard(message, message.from_user.id)


@dp.callback_query(F.data.startswith("menu:"))
async def menu_navigation(callback: CallbackQuery, state: FSMContext) -> None:
    action = (callback.data or "").split(":", 1)[1]
    await callback.answer()
    if action == "home":
        await state.clear()
        user = get_user(callback.from_user.id)
        name = user["first_name"] if user else None
        await _edit_callback(
            callback,
            UI.home_text(name),
            _main_menu(callback.from_user.id),
        )
        return
    if action == "rooms":
        await state.clear()
        types = get_room_types()
        if not types:
            await _edit_callback(
                callback,
                UI.card("Xonalar", "Hozircha xonalar kiritilmagan."),
                UI.navigation_keyboard(),
            )
            return
        await _edit_callback(
            callback,
            UI.card("Xonalarni ko‘rish", "Turini tanlang."),
            UI.room_types_keyboard(types),
        )
        return
    if action == "schedule":
        await state.clear()
        await _edit_callback(
            callback,
            UI.schedule_text(),
            UI.schedule_keyboard(),
        )
        return
    if action == "my":
        await state.clear()
        rows = get_my_bookings(callback.from_user.id)
        await _edit_callback(
            callback,
            UI.my_bookings_card(rows, BOOKING_STATUS_LABELS),
            UI.my_bookings_keyboard(rows),
        )
        return
    if action == "help":
        await state.clear()
        await _edit_callback(
            callback,
            UI.help_text(),
            UI.navigation_keyboard(),
        )
        return
    if action == "feedback":
        if not _is_registered(callback.from_user.id):
            await _edit_callback(
                callback,
                UI.card("Ro‘yxatdan o‘tish kerak", "Davom etish uchun /start bosing."),
                UI.navigation_keyboard(),
            )
            return
        await state.set_state(FeedbackStates.text)
        await _edit_prompt_from_callback(
            callback,
            state,
            UI.card("Fikr-mulohaza", "Taklifingizni yuboring. Maksimum 3000 belgi."),
            UI.navigation_keyboard(),
        )
        return
    if action == "manage":
        await state.clear()
        if _is_admin(callback.from_user.id):
            await _edit_callback(
                callback,
                UI.card("Boshqaruv", "Tizim boshqaruvini tanlang."),
                _admin_panel_keyboard(),
            )
        else:
            text, keyboard = _staff_dashboard_view(callback.from_user.id)
            await _edit_callback(callback, text, keyboard)


@dp.callback_query(F.data.startswith("stafftoggle:"))
async def staff_toggle_room(callback: CallbackQuery) -> None:
    room_id = int((callback.data or "").split(":", 1)[1])
    success, _, result = toggle_room_block(room_id, callback.from_user.id)
    if not success:
        await callback.answer(result, show_alert=True)
        return
    await callback.answer("Xona holati yangilandi.")
    text, keyboard = _staff_dashboard_view(callback.from_user.id)
    await _edit_callback(
        callback,
        text,
        keyboard,
    )


FOLLOWUP_KINDS = {"p": "problems", "u": "unanswered"}


async def _show_followups(
    callback: CallbackQuery,
    kind_code: str,
    page: int,
    answered: bool = False,
    notice: Optional[str] = None,
) -> None:
    """Ochish nazorati: «ochilmagan» (hal qilinmagan) va «javobsiz» ro‘yxatlari."""
    user_id = callback.from_user.id
    is_admin = _is_admin(user_id)
    data = get_opening_followups(
        user_id,
        admin_override=is_admin,
        kind=FOLLOWUP_KINDS.get(kind_code, "problems"),
        page=page,
    )
    if data is None:
        if not answered:
            await callback.answer("Bu bo‘lim mas’ul xodimlar uchun.", show_alert=True)
        return
    if not answered:
        await callback.answer(notice)
    await _edit_callback(
        callback,
        UI.opening_followups_text(data),
        UI.opening_followups_keyboard(data, "admin:home" if is_admin else "menu:manage"),
    )


@dp.callback_query(F.data == "staff:opening")
async def staff_opening_followups(callback: CallbackQuery) -> None:
    await _show_followups(callback, "p", 0)


@dp.callback_query(F.data.startswith("oplist:"))
async def opening_followups_action(callback: CallbackQuery) -> None:
    """oplist:show:<tur>:<sahifa> · oplist:confirm|resolve:<bron>:<tur>:<sahifa>"""
    parts = (callback.data or "").split(":")
    try:
        action = parts[1]
        if action == "show":
            kind_code, page = parts[2], int(parts[3])
            booking_id = 0
        elif action in {"confirm", "resolve"}:
            booking_id, kind_code, page = int(parts[2]), parts[3], int(parts[4])
        else:
            raise ValueError(action)
    except (IndexError, ValueError):
        await callback.answer("Noma’lum amal.", show_alert=True)
        return
    if action == "show":
        await _show_followups(callback, kind_code, page)
        return

    user_id = callback.from_user.id
    is_admin = _is_admin(user_id)
    if action == "confirm":
        success, result, _, resolved = confirm_booking_opening(
            booking_id, user_id, admin_override=is_admin
        )
    else:
        success, result, _ = resolve_opening_problem(
            booking_id, user_id, admin_override=is_admin
        )
        resolved = success
    if not success:
        await callback.answer(result, show_alert=True)
        return
    if resolved:
        booking = get_booking(booking_id)
        if booking is not None:
            await _announce_resolution(callback.bot, booking, user_id)
    await _show_followups(callback, kind_code, page, notice=result)


@dp.callback_query(F.data.startswith("staffschedule:"))
async def staff_room_schedule(callback: CallbackQuery) -> None:
    room_id = int((callback.data or "").split(":", 1)[1])
    dashboard = get_staff_dashboard(callback.from_user.id)
    if dashboard is None or all(
        item["id"] != room_id for item in dashboard["rooms"]
    ):
        await callback.answer("Bu xonani ko‘rish huquqingiz yo‘q.", show_alert=True)
        return
    schedule = get_room_schedule(room_id)
    await callback.answer()
    if not schedule:
        await _edit_callback(
            callback,
            UI.card("Dars jadvali", "Bu xonaga jadval kiritilmagan."),
            UI.navigation_keyboard("menu:manage"),
        )
        return
    text = UI.card(
        "Dars jadvali",
        "\n".join(
            f"{UI.safe(DAY_NAMES[row['day_of_week']])} · "
            f"<b>{UI.safe(row['start_time'])}–{UI.safe(row['end_time'])}</b> · "
            f"{UI.safe(row['subject_title'] or 'Mashg‘ulot')}"
            for row in schedule
        ),
    )
    await _edit_callback(callback, text, UI.navigation_keyboard("menu:manage"))


def _acquire_instance_lock() -> Optional[socket.socket]:
    """Bot shu kompyuterda ikki nusxada ishga tushib ketmasligi uchun qulf.

    Bitta token bilan ikki nusxa ishlasa, Telegram ikkalasini ham uzib turadi
    (Conflict xatosi). Qulf — 127.0.0.1 dagi portni band qilish; jarayon tugashi
    bilan o‘zi bo‘shaydi.
    """
    if os.getenv("UNIROOM_NO_LOCK"):
        return None  # avtomatik sinovlar uchun
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        lock.bind(("127.0.0.1", INSTANCE_LOCK_PORT))
    except OSError as exc:
        lock.close()
        # Port band (Windows’da 10048 yoki 10013) — bot boshqa joyda ishlab turibdi.
        # Boshqa har qanday xato (masalan, xostingda port ochish taqiqlangan) botni
        # to‘xtatmasligi kerak: qulfsiz davom etamiz.
        busy = {errno.EADDRINUSE, 10048, 10013}
        if exc.errno not in busy and getattr(exc, "winerror", None) not in busy:
            logger.warning("Bitta nusxa qulfini o‘rnatib bo‘lmadi (%s) — qulfsiz davom etiladi.", exc)
            return None
        print(
            "Bot shu kompyuterda allaqachon ishlab turibdi (boshqa oynada yoki fonda). "
            "Fondagi botni to‘xtatish: bot-toxtatish.bat",
            file=sys.stderr,
        )
        raise SystemExit(ALREADY_RUNNING_EXIT_CODE) from None
    return lock


def _import_old_database_if_empty(old_database: Optional[Path] = None) -> None:
    """Yangi baza bo‘sh bo‘lsa va yonida eski uniroom.db tursa, undagi xonalar,
    dars jadvali va foydalanuvchilarni bir marta ko‘chirib oladi."""
    legacy_path = os.getenv("UNIROOM_LEGACY_DB", "").strip()
    old_database = old_database or (
        Path(legacy_path) if legacy_path else config.BASE_DIR / "uniroom.db"
    )
    if not old_database.is_file():
        return
    try:
        if not is_empty():
            return  # yangi bazada ma’lumot bor — tegmaymiz
        from migrate_old_db import migrate

        copied = migrate(old_database)
    except (SystemExit, Exception) as exc:  # noqa: BLE001 — ko‘chirish botni to‘xtatmasin
        logger.warning("Eski bazadan (uniroom.db) ko‘chirib bo‘lmadi: %s", exc)
        return
    logger.info(
        "Eski bazadan ko‘chirildi: %s",
        ", ".join(f"{name} — {count}" for name, count in copied.items() if count),
    )


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylida BOT_TOKEN kiriting.")
    instance_lock = _acquire_instance_lock()
    try:
        init_db()
    except DatabaseUnavailable as exc:
        raise SystemExit(f"Baza tayyor emas: {exc}") from exc
    _import_old_database_if_empty()
    logger.info(
        "Baza: %s · vaqt zonasi: %s · hozir: %s",
        config.DB_ENGINE,
        config.TIMEZONE,
        config.now().strftime("%Y-%m-%d %H:%M"),
    )
    if config.DB_ENGINE_IMPLICIT and config.DB_ENGINE == "sqlite":
        logger.warning(
            "DB_ENGINE ko‘rsatilmagan — SQLite ishlatilmoqda (%s). MySQL uchun .env ga "
            "DB_ENGINE=mysql va MYSQL_* qatorlarini qo‘shing (README ga qarang).",
            config.SQLITE_PATH.name,
        )
    if not _admin_ids():
        logger.warning(
            "Administrator belgilanmagan: /admin hech kimga ochilmaydi va bronlarni "
            "tasdiqlaydigan odam bo‘lmaydi. Botga /id yuborib raqamingizni oling va "
            ".env fayliga ADMIN_IDS=<raqam> qatorini qo‘shing."
        )
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    scheduler_task: Optional[asyncio.Task[None]] = None
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Ro‘yxatdan o‘tish / menyu"),
                BotCommand(command="book", description="Xona bron qilish"),
                BotCommand(command="booking", description="Xona bron qilish"),
                BotCommand(command="rooms", description="Xonalarni ko‘rish"),
                BotCommand(command="schedule", description="Dars jadvali"),
                BotCommand(command="my", description="Bronlarim"),
                BotCommand(command="mybookings", description="Mening bronlarim"),
                BotCommand(command="help", description="Yordam va foydalanish"),
                BotCommand(command="id", description="Telegram ID raqamim"),
                BotCommand(command="admin", description="Administrator paneli"),
                BotCommand(command="staff", description="Mas’ul xodim paneli"),
            ]
        )
        scheduler_task = asyncio.create_task(_booking_scheduler(bot))
        await dp.start_polling(bot)
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
        await bot.session.close()
        close_connection()
        if instance_lock is not None:
            instance_lock.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot to‘xtatildi.")
