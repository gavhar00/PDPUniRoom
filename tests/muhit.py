"""Botni Telegramsiz sinash muhiti.

* Telegram o‘rniga yozib boruvchi soxta sessiya ishlaydi — tarmoqqa chiqilmaydi,
  bot tokeni kerak emas.
* Soat soxta: `Soat.qoy("2026-12-21 13:35:00")` bilan vaqt suriladi.
* Baza: sukut bo‘yicha vaqtinchalik SQLite fayli. MySQL’da sinash uchun
  DB_ENGINE=mysql va MYSQL_* o‘zgaruvchilarini bering — sinov HAR DOIM alohida,
  nomi `_test` bilan tugaydigan bazada ishlaydi (asosiy bazaga tegmaydi).
"""
import asyncio
import itertools
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

LOYIHA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LOYIHA))

# .env dagi haqiqiy qiymatlar sinovga aralashmasin (load_dotenv mavjudini bosmaydi)
os.environ["BOT_TOKEN"] = ""
os.environ["UNIROOM_NO_LOCK"] = "1"   # jonli bot ishlab turgan kompyuterda ham sinov yursin
os.environ["ADMIN_IDS"] = ""
os.environ["STAFF_CHAT_ID"] = ""
os.environ.setdefault("DB_ENGINE", "sqlite")
os.environ["SQLITE_PATH"] = str(Path(tempfile.mkdtemp(prefix="uniroom-sinov-")) / "sinov.db")
_baza = os.environ.get("TEST_MYSQL_DATABASE") or (
    os.environ.get("MYSQL_DATABASE", "uniroom").removesuffix("_test") + "_test"
)
if not _baza.endswith("_test"):
    raise SystemExit("Sinov bazasi nomi _test bilan tugashi shart.")
os.environ["MYSQL_DATABASE"] = _baza

import config  # noqa: E402

haqiqiy_now = config.now  # vaqt zonasi sinovi uchun asl funksiya


class Soat:
    hozir = datetime(2026, 12, 21, 13, 0, 0)  # dushanba

    @classmethod
    def qoy(cls, matn: str) -> None:
        cls.hozir = datetime.strptime(matn, "%Y-%m-%d %H:%M:%S")


config.now = lambda: Soat.hozir

import database  # noqa: E402
import main  # noqa: E402

main.POLL_INTERVAL_SECONDS = 3600

from aiogram import Bot  # noqa: E402
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.client.session.base import BaseSession  # noqa: E402
from aiogram.enums import ParseMode  # noqa: E402
from aiogram.exceptions import TelegramForbiddenError  # noqa: E402
from aiogram.methods import (  # noqa: E402
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
)
from aiogram.types import CallbackQuery, Chat, Message, Update, User  # noqa: E402

JADVALLAR = (
    "opening_feedback", "feedbacks", "reservations", "class_schedule",
    "staff", "rooms", "floors", "buildings", "users",
)


def bazani_tozala() -> None:
    """Har ssenariy toza bazadan boshlanadi."""
    if config.DB_ENGINE == "sqlite":
        Path(config.SQLITE_PATH).unlink(missing_ok=True)
    else:
        database.init_db()
        with database.transaction() as tx:
            tx.run("SET FOREIGN_KEY_CHECKS = 0")
            for jadval in JADVALLAR:
                tx.run(f"DROP TABLE IF EXISTS {jadval}")
            tx.run("SET FOREIGN_KEY_CHECKS = 1")
    database.init_db()


class SoxtaSessiya(BaseSession):
    def __init__(self):
        super().__init__()
        self.jurnal = []       # (tur, chat, xabar_id, matn, klaviatura)
        self.bloklagan = set()  # botni «bloklagan» chatlar
        self.urinishlar = []    # bloklaganlarga yuborishga urinishlar
        self._id = itertools.count(1000)
        self.xabarlar = {}

    async def close(self):
        pass

    async def stream_content(self, *a, **k):
        yield b""

    def _xabar(self, bot, chat_id, mid, matn, kl):
        self.xabarlar[(chat_id, mid)] = (matn, kl)
        return Message(
            message_id=mid,
            date=datetime.now(),
            chat=Chat(id=chat_id, type="private"),
            text=matn,
            reply_markup=kl if kl is not None and hasattr(kl, "inline_keyboard") else None,
        ).as_(bot)

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            if method.chat_id in self.bloklagan:
                self.urinishlar.append((Soat.hozir, method.chat_id))
                raise TelegramForbiddenError(
                    method=method, message="Forbidden: bot was blocked by the user"
                )
            mid = next(self._id)
            self.jurnal.append(("yubor", method.chat_id, mid, method.text, method.reply_markup))
            return self._xabar(bot, method.chat_id, mid, method.text, method.reply_markup)
        if isinstance(method, EditMessageText):
            self.jurnal.append(
                ("tahrir", method.chat_id, method.message_id, method.text, method.reply_markup)
            )
            return self._xabar(
                bot, method.chat_id, method.message_id, method.text, method.reply_markup
            )
        if isinstance(method, EditMessageReplyMarkup):
            matn = self.xabarlar.get((method.chat_id, method.message_id), ("", None))[0]
            self.jurnal.append(
                ("tahrir", method.chat_id, method.message_id, matn, method.reply_markup)
            )
            return self._xabar(bot, method.chat_id, method.message_id, matn, method.reply_markup)
        if isinstance(method, AnswerCallbackQuery):
            self.jurnal.append(("javob", None, None, method.text, method.show_alert))
            return True
        return True


sessiya = SoxtaSessiya()
bot = Bot(
    token="42:SINOV",
    session=sessiya,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
_yangilanish = itertools.count(1)


def tugmalar(kl):
    if kl is None or not hasattr(kl, "inline_keyboard"):
        return []
    return [(t.text, t.callback_data) for qator in kl.inline_keyboard for t in qator]


async def yoz(kimdan: int, matn: str):
    """Foydalanuvchi botga matn yozadi."""
    await main.dp.feed_update(
        bot,
        Update(
            update_id=next(_yangilanish),
            message=Message(
                message_id=next(sessiya._id),
                date=datetime.now(),
                chat=Chat(id=kimdan, type="private"),
                from_user=User(id=kimdan, is_bot=False, first_name="F"),
                text=matn,
            ),
        ),
    )


async def bos(kim: int, chat_id: int, xabar_id: int, data: str):
    """Foydalanuvchi inline tugmani bosadi. Qaytadi: botning javobi (matn, alert)."""
    boshi = len(sessiya.jurnal)
    matn, kl = sessiya.xabarlar.get((chat_id, xabar_id), ("", None))
    await main.dp.feed_update(
        bot,
        Update(
            update_id=next(_yangilanish),
            callback_query=CallbackQuery(
                id=str(next(_yangilanish)),
                from_user=User(id=kim, is_bot=False, first_name="F"),
                chat_instance="s",
                data=data,
                message=Message(
                    message_id=xabar_id,
                    date=datetime.now(),
                    chat=Chat(id=chat_id, type="private"),
                    text=matn or "x",
                    reply_markup=kl if kl is not None and hasattr(kl, "inline_keyboard") else None,
                ),
            ),
        ),
    )
    javoblar = [(j[3], j[4]) for j in sessiya.jurnal[boshi:] if j[0] == "javob"]
    return javoblar[0] if javoblar else (None, None)


async def tik(kutish: float = 0.15):
    """Rejalashtiruvchining bitta aylanishi (bot ichidagi 30 soniyalik siklning bir qadami)."""
    vazifa = asyncio.create_task(main._booking_scheduler(bot))
    await asyncio.sleep(kutish)
    if vazifa.done():
        return ("TOXTADI", repr(vazifa.exception()))
    vazifa.cancel()
    try:
        await vazifa
    except asyncio.CancelledError:
        pass
    return ("ok", None)


def oxirgi(chat_id: int, ichida: str = "", tur: str = "yubor"):
    """chat ga yuborilgan, matnida `ichida` bor oxirgi xabar: (xabar_id, matn, tugmalar)."""
    for j in reversed(sessiya.jurnal):
        if j[0] == tur and j[1] == chat_id and ichida in (j[3] or ""):
            return j[2], j[3], tugmalar(j[4])
    return None


def ekran(chat_id: int):
    """chat dagi eng oxirgi yangilangan xabar (yuborilgan yoki tahrirlangan)."""
    for j in reversed(sessiya.jurnal):
        if j[0] in ("yubor", "tahrir") and j[1] == chat_id:
            return j[2], j[3], tugmalar(j[4])
    return None


def nechta(chat_id: int, ichida: str) -> int:
    return sum(
        1 for j in sessiya.jurnal
        if j[0] == "yubor" and j[1] == chat_id and ichida in (j[3] or "")
    )


def bron(bron_id: int) -> dict:
    with database.transaction(write=False) as tx:
        qator = tx.one("SELECT * FROM reservations WHERE id = %s", (bron_id,))
        return dict(qator) if qator else {}


def oxirgi_bron() -> int:
    with database.transaction(write=False) as tx:
        return tx.one("SELECT MAX(id) AS n FROM reservations")["n"]


NATIJA = []


def tekshir(nom: str, shart, izoh: str = ""):
    NATIJA.append((nom, bool(shart), izoh))
    print(f"  [{'OK ' if shart else 'XATO'}] {nom}" + (f" — {izoh}" if izoh and not shart else ""))
