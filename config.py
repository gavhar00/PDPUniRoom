"""Sozlamalar: .env faylidan o‘qiladi. Hamma vaqt universitet vaqt zonasida hisoblanadi."""
import os
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _read_optional_int(name: str) -> Optional[int]:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} butun son bo‘lishi kerak.") from exc


def _read_admin_ids() -> set[int]:
    raw_ids = os.getenv("ADMIN_IDS", "").strip()
    if not raw_ids:
        return set()
    try:
        return {int(value.strip()) for value in raw_ids.split(",") if value.strip()}
    except ValueError as exc:
        raise RuntimeError(
            "ADMIN_IDS vergul bilan ajratilgan Telegram ID lar bo‘lsin."
        ) from exc


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = _read_admin_ids()
STAFF_CHAT_ID = _read_optional_int("STAFF_CHAT_ID")

# --- Ma’lumotlar bazasi -------------------------------------------------------
# mysql  — asosiy (topshiriq talabi);
# sqlite — MySQL serversiz tez sinab ko‘rish uchun.
DB_ENGINE = os.getenv("DB_ENGINE", "").strip().lower()
# DB_ENGINE yozilmagan bo‘lsa: MYSQL_* sozlamalari berilgan bo‘lsa MySQL,
# aks holda SQLite tanlanadi (bot ishga tushganda bu haqda ogohlantiradi).
DB_ENGINE_IMPLICIT = not DB_ENGINE
if DB_ENGINE_IMPLICIT:
    _mysql_configured = any(
        os.getenv(name, "").strip()
        for name in ("MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE")
    )
    DB_ENGINE = "mysql" if _mysql_configured else "sqlite"
if DB_ENGINE not in {"mysql", "sqlite"}:
    raise RuntimeError("DB_ENGINE qiymati mysql yoki sqlite bo‘lishi kerak.")

MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1").strip()
MYSQL_PORT = _read_optional_int("MYSQL_PORT") or 3306
MYSQL_USER = os.getenv("MYSQL_USER", "root").strip()
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "uniroom").strip()

_sqlite_path = os.getenv("SQLITE_PATH", "").strip()
SQLITE_PATH = Path(_sqlite_path) if _sqlite_path else BASE_DIR / "uniroom_v2.db"

# --- Vaqt --------------------------------------------------------------------
TIMEZONE = os.getenv("TIMEZONE", "Asia/Tashkent").strip() or "Asia/Tashkent"
TZ: tzinfo
try:
    TZ = ZoneInfo(TIMEZONE)
except ZoneInfoNotFoundError as exc:
    if TIMEZONE != "Asia/Tashkent":
        raise RuntimeError(
            f"TIMEZONE={TIMEZONE} topilmadi. Windows’da `pip install tzdata` kerak."
        ) from exc
    # Windows’da tzdata paketi o‘rnatilmagan bo‘lishi mumkin. Toshkent vaqti
    # yil bo‘yi UTC+5 (yozgi vaqtga o‘tilmaydi), shuning uchun qat’iy surilma yetarli.
    TZ = timezone(timedelta(hours=5), "Asia/Tashkent")


def now() -> datetime:
    """Universitet vaqt zonasidagi hozirgi vaqt (server qayerda turishidan qat’i nazar)."""
    return datetime.now(TZ).replace(tzinfo=None)
