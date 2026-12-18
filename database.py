"""UniRoom ma’lumotlar qatlami.

Asosiy baza — MySQL (DB_ENGINE=mysql). DB_ENGINE=sqlite — MySQL serversiz sinab
ko‘rish uchun; ikkalasida ham jadvallar va so‘rovlar bir xil.

Qoidalar:
* so‘rovlar `%s` belgisi bilan yoziladi (SQLite uchun avtomatik `?` ga o‘giriladi);
* vaqt bilan bog‘liq hamma hisob Python’da, `config.now()` asosida bajariladi —
  baza serverining soati va vaqt zonasiga bog‘liq emas;
* o‘qilgan qatorlarda sana/vaqt matn ko‘rinishida qaytadi:
  DATE -> 'YYYY-MM-DD', TIME -> 'HH:MM', DATETIME -> 'YYYY-MM-DD HH:MM:SS'.
"""
import atexit
import logging
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Iterator, Optional, Sequence

import config

logger = logging.getLogger("uniroom.db")

BOOKING_DURATION_MINUTES = 80
FEEDBACK_DELAY_MINUTES = 5          # 11.1: boshlanishdan 5 daqiqa o‘tgach so‘raladi
FEEDBACK_CLAIM_STALE_MINUTES = 2
FEEDBACK_MAX_ATTEMPTS = 10
OPENING_EARLY_MINUTES = 15          # xodim boshlanishdan shuncha oldin ham qayd eta oladi
FEEDBACK_ANSWER_HOURS = 24          # savolga shu muddat ichida javob berish mumkin
PROBLEM_REMINDER_MINUTES = 10       # «Yo‘q» yopilmasa, shuncha vaqtdan keyin eslatiladi
PROBLEM_MAX_REMINDERS = 3
FOLLOWUP_PAGE_SIZE = 5
DT_FORMAT = "%Y-%m-%d %H:%M:%S"

EXPIRED_REASON = "Mas’ul xodim so‘rovni vaqtida ko‘rib chiqmadi."
CANCELLED_REASON = "Talaba bronni o‘zi bekor qildi."
RESERVATION_STATUSES = ("pending", "approved", "rejected", "completed", "expired", "cancelled")


class DatabaseUnavailable(RuntimeError):
    """Bazaga ulanib bo‘lmadi (sozlama yoki server muammosi)."""


# ---------------------------------------------------------------------------
# Ulanish va tranzaksiya
# ---------------------------------------------------------------------------
def _plain(value: Any) -> Any:
    """MySQL/SQLite qiymatlarini bir xil ko‘rinishga keltiradi."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime):
        return value.strftime(DT_FORMAT)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, timedelta):  # MySQL TIME ustuni
        total = int(value.total_seconds())
        return f"{total // 3600:02d}:{total % 3600 // 60:02d}"
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8")
    return value


class Row(dict):
    """Ustun nomi (row["id"]) yoki tartib raqami (row[0]) bilan o‘qiladigan qator."""

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        plain = tuple(_plain(value) for value in values)
        super().__init__(zip(columns, plain))
        self._values = plain

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


class Tx:
    """Bitta tranzaksiya ichidagi so‘rovlar."""

    def __init__(self, conn: Any, engine: str) -> None:
        self._conn = conn
        self._engine = engine

    def _sql(self, sql: str) -> str:
        if self._engine == "sqlite":
            return sql.replace(" FOR UPDATE", "").replace("%s", "?")
        return sql

    def _execute(self, sql: str, params: Sequence[Any]) -> Any:
        cursor = self._conn.cursor()
        values = tuple(params)
        if self._engine == "sqlite":
            cursor.execute(self._sql(sql), values)
        else:
            # parametrsiz so‘rovda None beramiz: PyMySQL matnni formatlamaydi
            cursor.execute(sql, values or None)
        return cursor

    def all(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        cursor = self._execute(sql, params)
        try:
            columns = [item[0] for item in cursor.description]
            return [Row(columns, values) for values in cursor.fetchall()]
        finally:
            cursor.close()

    def one(self, sql: str, params: Sequence[Any] = ()) -> Optional[Row]:
        cursor = self._execute(sql, params)
        try:
            values = cursor.fetchone()
            if values is None:
                return None
            return Row([item[0] for item in cursor.description], values)
        finally:
            cursor.close()

    def run(self, sql: str, params: Sequence[Any] = ()) -> int:
        """UPDATE/DELETE: shartga mos kelgan qatorlar soni."""
        cursor = self._execute(sql, params)
        try:
            return cursor.rowcount
        finally:
            cursor.close()

    def insert(self, sql: str, params: Sequence[Any] = ()) -> int:
        cursor = self._execute(sql, params)
        try:
            return int(cursor.lastrowid)
        finally:
            cursor.close()


_mysql_connection: Any = None


def _mysql_connect(with_database: bool = True) -> Any:
    import pymysql
    from pymysql.constants import CLIENT

    return pymysql.connect(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DATABASE if with_database else None,
        charset="utf8mb4",
        autocommit=False,
        # rowcount «o‘zgargan» emas, «shartga mos kelgan» qatorlar sonini bersin
        client_flag=CLIENT.FOUND_ROWS,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
    )


def _mysql() -> Any:
    """Doimiy MySQL ulanishi; uzilgan bo‘lsa qayta ulanadi."""
    global _mysql_connection
    import pymysql

    try:
        if _mysql_connection is None or not _mysql_connection.open:
            try:
                _mysql_connection = _mysql_connect()
            except pymysql.OperationalError as exc:
                if exc.args and exc.args[0] == 1049:  # Unknown database
                    _create_mysql_database()
                    _mysql_connection = _mysql_connect()
                else:
                    raise
        else:
            _mysql_connection.ping(reconnect=True)
    except pymysql.MySQLError as exc:
        _mysql_connection = None
        raise DatabaseUnavailable(
            "MySQL ga ulanib bo‘lmadi "
            f"({config.MYSQL_USER}@{config.MYSQL_HOST}:{config.MYSQL_PORT}/"
            f"{config.MYSQL_DATABASE}): {exc}. .env dagi MYSQL_* qiymatlarini "
            "tekshiring yoki sinov uchun DB_ENGINE=sqlite qo‘ying."
        ) from exc
    return _mysql_connection


def _create_mysql_database() -> None:
    # «$» ham ruxsat: ba’zi xostinglarda baza nomi foydalanuvchi$baza ko‘rinishida
    if not re.fullmatch(r"[A-Za-z0-9_$]{1,64}", config.MYSQL_DATABASE):
        raise DatabaseUnavailable(
            "MYSQL_DATABASE faqat lotin harfi, raqam, _ va $ dan iborat bo‘lsin."
        )
    conn = _mysql_connect(with_database=False)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{config.MYSQL_DATABASE}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
    finally:
        conn.close()


def close_connection() -> None:
    global _mysql_connection
    if _mysql_connection is not None:
        try:
            _mysql_connection.close()
        except Exception:  # noqa: BLE001 — yopishdagi xato ahamiyatsiz
            pass
        _mysql_connection = None


atexit.register(close_connection)


@contextmanager
def transaction(write: bool = True) -> Iterator[Tx]:
    """Tranzaksiya: blok xatosiz tugasa commit, aks holda rollback."""
    global _mysql_connection
    if config.DB_ENGINE == "sqlite":
        conn = sqlite3.connect(config.SQLITE_PATH, timeout=15, isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield Tx(conn, "sqlite")
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass  # tranzaksiya allaqachon bekor bo‘lgan
                raise
        finally:
            conn.close()
        return

    conn = _mysql()
    conn.begin()
    try:
        yield Tx(conn, "mysql")
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 — ulanish uzilgan: keyingi safar qayta ulanamiz
            _mysql_connection = None
        raise


def is_empty() -> bool:
    """Bazada hali hech qanday ma’lumot yo‘qmi (yangi o‘rnatilgan holat)."""
    with transaction(write=False) as tx:
        return not any(
            tx.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
            for table in ("users", "buildings", "rooms", "reservations")
        )


def _schema_statements() -> list[str]:
    schema_file = config.BASE_DIR / f"schema_{config.DB_ENGINE}.sql"
    script = re.sub(r"--[^\n]*", "", schema_file.read_text(encoding="utf-8"))
    return [part.strip() for part in script.split(";") if part.strip()]


def init_db() -> None:
    """Jadvallarni yaratadi (mavjud bo‘lsa tegmaydi) va eski bazani yangi
    sxemaga keltiradi (yetishmayotgan ustunlar, yangi bron holati)."""
    with transaction() as tx:
        for statement in _schema_statements():
            tx.run(statement)
    if config.DB_ENGINE == "sqlite":
        _upgrade_sqlite()
    else:
        _upgrade_mysql()


# Oldingi versiyada yaratilgan bazalarga qo‘shiladigan ustunlar.
_ADDED_COLUMNS = {
    "mysql": {
        "problem_notified_at": "DATETIME NULL",
        "problem_reminders": "INT NOT NULL DEFAULT 0",
    },
    "sqlite": {
        "problem_notified_at": "TEXT",
        "problem_reminders": "INTEGER NOT NULL DEFAULT 0",
    },
}


def _upgrade_mysql() -> None:
    with transaction() as tx:
        columns = {
            row["name"]: str(row["type"])
            for row in tx.all(
                """
                SELECT COLUMN_NAME AS name, COLUMN_TYPE AS type
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'reservations'
                """
            )
        }
        for name, definition in _ADDED_COLUMNS["mysql"].items():
            if name not in columns:
                tx.run(f"ALTER TABLE reservations ADD COLUMN {name} {definition}")
        if "'cancelled'" not in columns.get("status", "'cancelled'"):
            values = ", ".join(f"'{status}'" for status in RESERVATION_STATUSES)
            tx.run(
                f"ALTER TABLE reservations MODIFY status ENUM({values}) "
                "NOT NULL DEFAULT 'pending'"
            )


def _upgrade_sqlite() -> None:
    conn = sqlite3.connect(config.SQLITE_PATH, timeout=15, isolation_level=None)
    try:
        existing = {row[1] for row in conn.execute('PRAGMA table_info("reservations")')}
        for name, definition in _ADDED_COLUMNS["sqlite"].items():
            if name not in existing:
                conn.execute(f"ALTER TABLE reservations ADD COLUMN {name} {definition}")
        table_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'reservations'"
        ).fetchone()[0]
        if "'cancelled'" not in table_sql:
            _rebuild_sqlite_reservations(conn)
    finally:
        conn.close()


def _rebuild_sqlite_reservations(conn: sqlite3.Connection) -> None:
    """SQLite’da CHECK cheklovini o‘zgartirib bo‘lmaydi: jadval yangi ta’rif bilan
    qayta yaratiladi va ma’lumot ko‘chiriladi (SQLite hujjatidagi tartib bo‘yicha)."""
    statements = _schema_statements()
    create = next(
        s for s in statements if s.startswith("CREATE TABLE IF NOT EXISTS reservations")
    )
    indexes = [
        s for s in statements if s.startswith("CREATE INDEX") and "ON reservations" in s
    ]
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DROP TABLE IF EXISTS reservations_new")
            conn.execute(
                create.replace(
                    "CREATE TABLE IF NOT EXISTS reservations",
                    "CREATE TABLE reservations_new",
                    1,
                )
            )
            old_columns = [row[1] for row in conn.execute('PRAGMA table_info("reservations")')]
            new_columns = {
                row[1] for row in conn.execute('PRAGMA table_info("reservations_new")')
            }
            common = ", ".join(name for name in old_columns if name in new_columns)
            conn.execute(
                f"INSERT INTO reservations_new ({common}) SELECT {common} FROM reservations"
            )
            conn.execute("DROP TABLE reservations")
            conn.execute("ALTER TABLE reservations_new RENAME TO reservations")
            for statement in indexes:
                conn.execute(statement)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


# ---------------------------------------------------------------------------
# Yordamchi funksiyalar
# ---------------------------------------------------------------------------
def _fmt(value: datetime) -> str:
    return value.strftime(DT_FORMAT)


def _parse_datetime(booking_date: str, start_time: str) -> datetime:
    try:
        parsed_date = datetime.strptime(booking_date, "%Y-%m-%d").date()
        parsed_time = datetime.strptime(start_time, "%H:%M").time()
    except ValueError as exc:
        raise ValueError("Sana YYYY-MM-DD va vaqt HH:MM formatida bo‘lishi kerak.") from exc
    if parsed_date.isoformat() != booking_date or parsed_time.strftime("%H:%M") != start_time:
        raise ValueError("Sana YYYY-MM-DD va vaqt HH:MM formatida bo‘lishi kerak.")
    start_datetime = datetime.combine(parsed_date, parsed_time)
    if (start_datetime + timedelta(minutes=BOOKING_DURATION_MINUTES)).date() != parsed_date:
        raise ValueError("80 daqiqalik bron yarim tundan oldin tugashi kerak.")
    return start_datetime


def calculate_end_time(
    start_time_str: str, minutes: int = BOOKING_DURATION_MINUTES
) -> str:
    start = datetime.strptime(start_time_str, "%H:%M")
    return (start + timedelta(minutes=minutes)).strftime("%H:%M")


def _is_slot_available(
    tx: Tx,
    room_id: int,
    booking_date: str,
    start_time: str,
    exclude_booking_id: Optional[int] = None,
) -> tuple[bool, str]:
    try:
        start_datetime = _parse_datetime(booking_date, start_time)
    except ValueError as exc:
        return False, str(exc)
    if start_datetime <= config.now():
        return False, "Bu vaqt o‘tib ketgan."
    end_time = calculate_end_time(start_time)

    room = tx.one("SELECT is_blocked FROM rooms WHERE id = %s", (room_id,))
    if room is None:
        return False, "Xona topilmadi."
    if room["is_blocked"]:
        return False, "Xona band: foydalanish uchun bloklangan."

    class_row = tx.one(
        """
        SELECT start_time, end_time
        FROM class_schedule
        WHERE room_id = %s AND day_of_week = %s
          AND start_time < %s AND end_time > %s
        LIMIT 1
        """,
        (room_id, start_datetime.weekday(), end_time, start_time),
    )
    if class_row:
        return (
            False,
            "Bu vaqtda dars jadvalida mashg‘ulot bor "
            f"({class_row['start_time']}-{class_row['end_time']}).",
        )

    sql = """
        SELECT start_time, end_time FROM reservations
        WHERE room_id = %s AND booking_date = %s
          AND status IN ('pending', 'approved')
          AND start_time < %s AND end_time > %s
    """
    params: list[Any] = [room_id, booking_date, end_time, start_time]
    if exclude_booking_id is not None:
        sql += " AND id != %s"
        params.append(exclude_booking_id)
    booking = tx.one(sql + " LIMIT 1", params)
    if booking:
        return (
            False,
            "Bu vaqtda boshqa bron mavjud "
            f"({booking['start_time']}-{booking['end_time']}).",
        )
    return True, f"Bo‘sh ({start_time}–{end_time}, 80 daqiqa)."


def is_slot_available(
    room_id: int, booking_date: str, start_time: str
) -> tuple[bool, str]:
    with transaction(write=False) as tx:
        return _is_slot_available(tx, room_id, booking_date, start_time)


def _actor(
    tx: Tx,
    telegram_id: int,
    building_id: int,
    floor_id: Optional[int],
    admin_override: bool,
) -> tuple[Optional[int], bool]:
    """Amalni bajarayotgan odam: (users.id yoki None, shu xonaga huquqi bormi)."""
    user = tx.one("SELECT id, role FROM users WHERE telegram_id = %s", (telegram_id,))
    user_id = user["id"] if user else None
    if admin_override or (user is not None and user["role"] == "admin"):
        return user_id, True
    if user is None:
        return None, False
    is_room_staff = (
        tx.one(
            """
            SELECT 1 FROM staff
            WHERE user_id = %s AND building_id = %s
              AND (floor_id = %s OR floor_id IS NULL)
            LIMIT 1
            """,
            (user_id, building_id, floor_id),
        )
        is not None
    )
    return user_id, is_room_staff


# ---------------------------------------------------------------------------
# Foydalanuvchilar va xonalar
# ---------------------------------------------------------------------------
def register_user(
    telegram_id: int, first_name: str, last_name: str, group_name: str
) -> None:
    first_name, last_name, group_name = first_name.strip(), last_name.strip(), group_name.strip()
    full_name = f"{first_name} {last_name}".strip()
    with transaction() as tx:
        existing = tx.one(
            "SELECT id FROM users WHERE telegram_id = %s FOR UPDATE", (telegram_id,)
        )
        if existing:
            tx.run(
                """
                UPDATE users
                SET full_name = %s, first_name = %s, last_name = %s, group_name = %s
                WHERE id = %s
                """,
                (full_name, first_name, last_name, group_name, existing["id"]),
            )
        else:
            tx.insert(
                """
                INSERT INTO users
                    (telegram_id, full_name, first_name, last_name, group_name, role, created_at)
                VALUES (%s, %s, %s, %s, %s, 'student', %s)
                """,
                (telegram_id, full_name, first_name, last_name, group_name, _fmt(config.now())),
            )


def get_user(telegram_id: int) -> Optional[Row]:
    with transaction(write=False) as tx:
        return tx.one("SELECT * FROM users WHERE telegram_id = %s", (telegram_id,))


def get_room_types() -> list[str]:
    with transaction(write=False) as tx:
        return [
            row["room_type"]
            for row in tx.all("SELECT DISTINCT room_type FROM rooms ORDER BY room_type")
        ]


def get_buildings_for_type(room_type: str) -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT DISTINCT b.id, b.name
            FROM buildings b JOIN rooms r ON r.building_id = b.id
            WHERE r.room_type = %s
            ORDER BY b.name
            """,
            (room_type,),
        )


def get_floors_for_type(room_type: str, building_id: int) -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT DISTINCT f.id, f.floor_number
            FROM floors f JOIN rooms r ON r.floor_id = f.id
            WHERE r.room_type = %s AND r.building_id = %s
            ORDER BY f.floor_number
            """,
            (room_type, building_id),
        )


def get_rooms_for_filter(
    room_type: str,
    building_id: Optional[int] = None,
    floor_id: Optional[int] = None,
) -> list[Row]:
    sql = """
        SELECT r.id, r.name, r.room_number, r.capacity, r.is_blocked,
               r.room_type, b.name AS building_name, f.floor_number
        FROM rooms r
        JOIN buildings b ON b.id = r.building_id
        JOIN floors f ON f.id = r.floor_id
        WHERE r.room_type = %s
    """
    params: list[Any] = [room_type]
    if building_id is not None:
        sql += " AND r.building_id = %s"
        params.append(building_id)
    if floor_id is not None:
        sql += " AND r.floor_id = %s"
        params.append(floor_id)
    sql += " ORDER BY b.name, f.floor_number, r.name"
    with transaction(write=False) as tx:
        return tx.all(sql, params)


def get_room_by_number(room_number: str) -> Optional[Row]:
    value = room_number.strip()
    with transaction(write=False) as tx:
        return tx.one(
            """
            SELECT r.id, r.name, r.room_number, r.room_type, r.capacity,
                   r.is_blocked, r.building_id, r.floor_id,
                   b.name AS building_name, f.floor_number
            FROM rooms r
            JOIN buildings b ON b.id = r.building_id
            JOIN floors f ON f.id = r.floor_id
            WHERE r.room_number = %s OR r.name = %s
            ORDER BY CASE WHEN r.room_number = %s THEN 0 ELSE 1 END, r.id
            LIMIT 1
            """,
            (value, value, value),
        )


# ---------------------------------------------------------------------------
# Bron
# ---------------------------------------------------------------------------
def create_booking(
    telegram_id: int, room_number: str, booking_date: str, start_time: str
) -> tuple[Optional[int], Optional[int], str]:
    try:
        start_datetime = _parse_datetime(booking_date, start_time)
    except ValueError as exc:
        return None, None, str(exc)
    if start_datetime <= config.now():
        return None, None, "O‘tgan vaqtga bron qilib bo‘lmaydi."

    number = room_number.strip()
    end_time = calculate_end_time(start_time)
    with transaction() as tx:
        # Foydalanuvchi qatori qulflanadi: bir talabaning ikki so‘rovi ketma-ket ko‘riladi.
        user = tx.one(
            "SELECT id FROM users WHERE telegram_id = %s FOR UPDATE", (telegram_id,)
        )
        if user is None:
            return None, None, "Avval /start orqali ro‘yxatdan o‘ting."
        found = tx.one(
            """
            SELECT id FROM rooms WHERE room_number = %s OR name = %s
            ORDER BY CASE WHEN room_number = %s THEN 0 ELSE 1 END, id
            LIMIT 1
            """,
            (number, number, number),
        )
        if found is None:
            return None, None, "Bunday xona raqami topilmadi."
        # Xona qatorini qulflaymiz: bir xonaga ikki so‘rov bir vaqtda yozilmaydi.
        room = tx.one(
            "SELECT id, building_id, floor_id FROM rooms WHERE id = %s FOR UPDATE",
            (found["id"],),
        )

        available, reason = _is_slot_available(tx, room["id"], booking_date, start_time)
        if not available:
            return None, None, reason

        own = tx.one(
            """
            SELECT bk.start_time, bk.end_time, r.room_number, r.name
            FROM reservations bk JOIN rooms r ON r.id = bk.room_id
            WHERE bk.user_id = %s AND bk.booking_date = %s
              AND bk.status IN ('pending', 'approved')
              AND bk.start_time < %s AND bk.end_time > %s
            LIMIT 1
            """,
            (user["id"], booking_date, end_time, start_time),
        )
        if own:
            return (
                None,
                None,
                "Sizda bu vaqtda boshqa bron bor "
                f"({own['room_number'] or own['name']}-xona, "
                f"{own['start_time']}–{own['end_time']}).",
            )

        staff = tx.one(
            """
            SELECT s.id AS staff_id, u.telegram_id
            FROM staff s JOIN users u ON u.id = s.user_id
            WHERE s.building_id = %s
              AND (s.floor_id = %s OR s.floor_id IS NULL)
            ORDER BY CASE WHEN s.floor_id = %s THEN 0 ELSE 1 END, s.id
            LIMIT 1
            """,
            (room["building_id"], room["floor_id"], room["floor_id"]),
        )
        booking_id = tx.insert(
            """
            INSERT INTO reservations
                (room_id, user_id, staff_id, booking_date, start_time, end_time,
                 status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s)
            """,
            (
                room["id"],
                user["id"],
                staff["staff_id"] if staff else None,
                booking_date,
                start_time,
                end_time,
                _fmt(config.now()),
            ),
        )
        return booking_id, staff["telegram_id"] if staff else None, "Bron saqlandi."


def get_booking(booking_id: int) -> Optional[Row]:
    with transaction(write=False) as tx:
        return tx.one(
            """
            SELECT bk.*, u.telegram_id AS requester_telegram_id,
                   u.full_name AS requester_name, u.group_name,
                   r.name AS room_name,
                   r.room_number, b.name AS building_name, f.floor_number,
                   staff_user.telegram_id AS staff_telegram_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            JOIN buildings b ON b.id = r.building_id
            JOIN floors f ON f.id = r.floor_id
            LEFT JOIN staff s ON s.id = bk.staff_id
            LEFT JOIN users staff_user ON staff_user.id = s.user_id
            WHERE bk.id = %s
            """,
            (booking_id,),
        )


def decide_booking(
    booking_id: int,
    telegram_id: int,
    approve: bool,
    admin_override: bool = False,
    rejection_reason: Optional[str] = None,
) -> tuple[bool, str, Optional[int]]:
    with transaction() as tx:
        head = tx.one("SELECT room_id FROM reservations WHERE id = %s", (booking_id,))
        if head is None:
            return False, "Bron topilmadi.", None
        tx.one("SELECT id FROM rooms WHERE id = %s FOR UPDATE", (head["room_id"],))
        booking = tx.one(
            """
            SELECT bk.id, bk.status, bk.staff_id, bk.room_id, bk.booking_date,
                   bk.start_time, u.telegram_id AS requester_telegram_id
            FROM reservations bk JOIN users u ON u.id = bk.user_id
            WHERE bk.id = %s FOR UPDATE
            """,
            (booking_id,),
        )
        if booking is None:
            return False, "Bron topilmadi.", None
        if booking["status"] != "pending":
            return False, "Bu bron avval ko‘rib chiqilgan.", None

        user = tx.one("SELECT id, role FROM users WHERE telegram_id = %s", (telegram_id,))
        is_admin = admin_override or (user is not None and user["role"] == "admin")
        assigned_staff = tx.one(
            """
            SELECT 1 FROM staff s JOIN users u ON u.id = s.user_id
            WHERE s.id = %s AND u.telegram_id = %s
            """,
            (booking["staff_id"], telegram_id),
        )
        unassigned_staff = (
            booking["staff_id"] is None and user is not None and user["role"] == "staff"
        )
        if not is_admin and assigned_staff is None and not unassigned_staff:
            return False, "Bu bronni ko‘rib chiqish huquqingiz yo‘q.", None

        if approve:
            available, reason = _is_slot_available(
                tx,
                booking["room_id"],
                booking["booking_date"],
                booking["start_time"],
                exclude_booking_id=booking_id,
            )
            if not available:
                return False, f"Bronni tasdiqlab bo‘lmaydi: {reason}", None
            status, response, rejection_reason = "approved", "Bron tasdiqlandi.", None
        else:
            status, response = "rejected", "Bron rad etildi."
            rejection_reason = (
                rejection_reason or "Mas’ul xodim so‘rovni rad etdi."
            ).strip()[:500]
        tx.run(
            """
            UPDATE reservations
            SET status = %s, rejection_reason = %s, decided_at = %s, decided_by = %s
            WHERE id = %s AND status = 'pending'
            """,
            (
                status,
                rejection_reason,
                _fmt(config.now()),
                user["id"] if user else None,
                booking_id,
            ),
        )
        return True, response, booking["requester_telegram_id"]


def get_my_bookings(telegram_id: int) -> list[Row]:
    """Talabaning bronlari. Holatni o‘zgartirmaydi — faqat ko‘rsatish uchun:
    tugagan, lekin hali yopilmagan bron «completed» bo‘lib ko‘rinadi."""
    current = config.now()
    today, current_time = current.strftime("%Y-%m-%d"), current.strftime("%H:%M")
    with transaction(write=False) as tx:
        rows = tx.all(
            """
            SELECT bk.id, bk.booking_date, bk.start_time, bk.end_time, bk.status,
                   bk.rejection_reason, r.name AS room_name, r.room_number,
                   b.name AS building_name, f.floor_number
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            JOIN buildings b ON b.id = r.building_id
            JOIN floors f ON f.id = r.floor_id
            WHERE u.telegram_id = %s
            ORDER BY bk.booking_date DESC, bk.start_time DESC, bk.id DESC
            LIMIT 20
            """,
            (telegram_id,),
        )
    for row in rows:
        ended = row["booking_date"] < today or (
            row["booking_date"] == today and row["end_time"] <= current_time
        )
        if row["status"] == "approved" and ended:
            row["status"] = "completed"
        started = row["booking_date"] < today or (
            row["booking_date"] == today and row["start_time"] <= current_time
        )
        row["can_cancel"] = row["status"] in {"pending", "approved"} and not started
    return rows


def cancel_booking(booking_id: int, telegram_id: int) -> tuple[bool, str, Optional[Row]]:
    """Talaba o‘z bronini boshlanishidan oldin bekor qiladi. Xona vaqti bo‘shaydi."""
    with transaction() as tx:
        booking = tx.one(
            """
            SELECT bk.id, bk.status, bk.booking_date, bk.start_time, bk.end_time,
                   u.telegram_id AS requester_telegram_id, u.full_name AS requester_name,
                   r.name AS room_name, r.room_number,
                   staff_user.telegram_id AS staff_telegram_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            LEFT JOIN staff s ON s.id = bk.staff_id
            LEFT JOIN users staff_user ON staff_user.id = s.user_id
            WHERE bk.id = %s FOR UPDATE
            """,
            (booking_id,),
        )
        if booking is None or booking["requester_telegram_id"] != telegram_id:
            return False, "Bron topilmadi.", None
        if booking["status"] not in {"pending", "approved"}:
            return False, "Bu bronni bekor qilib bo‘lmaydi.", None
        starts_at = datetime.strptime(
            f"{booking['booking_date']} {booking['start_time']}", "%Y-%m-%d %H:%M"
        )
        if starts_at <= config.now():
            return False, "Bron vaqti boshlangan — bekor qilib bo‘lmaydi.", None
        tx.run(
            """
            UPDATE reservations SET status = 'cancelled', rejection_reason = %s
            WHERE id = %s AND status IN ('pending', 'approved')
            """,
            (CANCELLED_REASON, booking_id),
        )
        return True, "Bron bekor qilindi.", booking


def get_pending_bookings() -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT bk.id, bk.booking_date, bk.start_time, bk.end_time,
                   bk.status, u.full_name, r.name AS room_name, r.room_number,
                   b.name AS building_name, f.floor_number, bk.staff_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            JOIN buildings b ON b.id = r.building_id
            JOIN floors f ON f.id = r.floor_id
            WHERE bk.status = 'pending'
            ORDER BY bk.booking_date, bk.start_time, bk.id
            LIMIT 10
            """
        )


def expire_pending_bookings(now: Optional[datetime] = None) -> list[Row]:
    """Boshlanish vaqti o‘tgan, lekin ko‘rib chiqilmagan so‘rovlarni yopadi."""
    current = now or config.now()
    today, current_time = current.strftime("%Y-%m-%d"), current.strftime("%H:%M")
    with transaction() as tx:
        rows = tx.all(
            """
            SELECT bk.id, bk.booking_date, bk.start_time, bk.end_time,
                   u.telegram_id AS requester_id, r.name AS room_name, r.room_number
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            WHERE bk.status = 'pending'
              AND (bk.booking_date < %s
                   OR (bk.booking_date = %s AND bk.start_time <= %s))
            ORDER BY bk.id
            """,
            (today, today, current_time),
        )
        for row in rows:
            tx.run(
                """
                UPDATE reservations SET status = 'expired', rejection_reason = %s
                WHERE id = %s AND status = 'pending'
                """,
                (EXPIRED_REASON, row["id"]),
            )
        return rows


# ---------------------------------------------------------------------------
# 11-bo‘lim: xona ochilishi bo‘yicha talaba javobi
# ---------------------------------------------------------------------------
def answer_opening_feedback(
    booking_id: int, telegram_id: int, answer: str
) -> tuple[bool, str]:
    """Talabaning «Ha»/«Yo‘q» javobi. Faqat bir marta qabul qilinadi (11.5)."""
    if answer not in {"YES", "NO"}:
        raise ValueError("Javob YES yoki NO bo‘lishi kerak.")
    with transaction() as tx:
        booking = tx.one(
            """
            SELECT bk.id, bk.user_id, bk.opening_feedback, bk.feedback_sent_at,
                   bk.feedback_claimed_at, u.telegram_id AS requester_telegram_id
            FROM reservations bk JOIN users u ON u.id = bk.user_id
            WHERE bk.id = %s FOR UPDATE
            """,
            (booking_id,),
        )
        if booking is None:
            return False, "Bron topilmadi."
        if booking["requester_telegram_id"] != telegram_id:
            return False, "Bu so‘rov sizga tegishli emas."
        if booking["opening_feedback"] is not None:
            return False, "Javobingiz avval saqlangan."
        if booking["feedback_sent_at"] is None and booking["feedback_claimed_at"] is None:
            return False, "Javob so‘rovi hali yuborilmagan."
        asked_at = datetime.strptime(
            booking["feedback_sent_at"] or booking["feedback_claimed_at"], DT_FORMAT
        )
        if config.now() - asked_at > timedelta(hours=FEEDBACK_ANSWER_HOURS):
            # Muddat o‘tdi: so‘rov javobsiz bo‘lib qoladi (11.4), «Ha» deb belgilanmaydi.
            return False, "Javob berish muddati o‘tgan."

        stamp = _fmt(config.now())
        # Diqqat: MySQL SET ifodalarini chapdan o‘ngga hisoblaydi, shuning uchun
        # feedback_sent_at feedback_claimed_at tozalanishidan OLDIN yoziladi.
        changed = tx.run(
            """
            UPDATE reservations
            SET opening_feedback = %s,
                feedback_answered_at = %s,
                feedback_sent_at = COALESCE(feedback_sent_at, feedback_claimed_at, %s),
                feedback_claimed_at = NULL
            WHERE id = %s AND opening_feedback IS NULL
            """,
            (answer, stamp, stamp, booking_id),
        )
        if changed != 1:
            return False, "Javobingiz avval saqlangan."
        tx.insert(
            """
            INSERT INTO opening_feedback (reservation_id, user_id, answer, answered_at)
            VALUES (%s, %s, %s, %s)
            """,
            (booking_id, booking["user_id"], answer, stamp),
        )
        return True, "Javobingiz qabul qilindi."


def confirm_booking_opening(
    booking_id: int, telegram_id: int, admin_override: bool = False
) -> tuple[bool, str, Optional[int], bool]:
    """Xodim «Xonani ochdim»ni bosdi: haqiqiy ochish vaqti va kechikish yoziladi.

    Faqat bron vaqti ichida (boshlanishdan 15 daqiqa oldindan tugashigacha)
    qabul qilinadi — keyin bosilgan tugma kechikish statistikasini buzmasin.
    Qaytaradi: (muvaffaqiyat, xabar, talaba telegram_id, «Yo‘q» muammosi yopildimi).
    """
    with transaction() as tx:
        booking = tx.one(
            """
            SELECT bk.id, bk.status, bk.booking_date, bk.start_time, bk.end_time,
                   bk.opening_confirmed_at, bk.opening_feedback, bk.opening_resolved_at,
                   u.telegram_id AS requester_telegram_id, r.building_id, r.floor_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            WHERE bk.id = %s FOR UPDATE
            """,
            (booking_id,),
        )
        if booking is None:
            return False, "Bron topilmadi.", None, False
        if booking["status"] not in {"approved", "completed"}:
            return False, "Faqat tasdiqlangan bron uchun ochishni qayd etish mumkin.", None, False
        if booking["opening_confirmed_at"] is not None:
            return False, "Xona ochilgani avval qayd etilgan.", None, False

        user_id, allowed = _actor(
            tx, telegram_id, booking["building_id"], booking["floor_id"], admin_override
        )
        if not allowed:
            return False, "Bu xonani ochilgan deb belgilash huquqingiz yo‘q.", None, False

        opened_at = config.now()
        scheduled_at = datetime.strptime(
            f"{booking['booking_date']} {booking['start_time']}", "%Y-%m-%d %H:%M"
        )
        ends_at = datetime.strptime(
            f"{booking['booking_date']} {booking['end_time']}", "%Y-%m-%d %H:%M"
        )
        if opened_at < scheduled_at - timedelta(minutes=OPENING_EARLY_MINUTES):
            return False, "Bron vaqti hali boshlanmagan.", None, False
        if opened_at > ends_at:
            return (
                False,
                "Bron vaqti tugagan: ochilish vaqtini endi qayd etib bo‘lmaydi.",
                None,
                False,
            )

        delay_minutes = max(0, int((opened_at - scheduled_at).total_seconds() // 60))
        stamp = _fmt(opened_at)
        tx.run(
            """
            UPDATE reservations
            SET opening_confirmed_at = %s, opening_delay_minutes = %s,
                opening_confirmed_by = %s
            WHERE id = %s AND opening_confirmed_at IS NULL
            """,
            (stamp, delay_minutes, user_id, booking_id),
        )
        resolved = (
            booking["opening_feedback"] == "NO" and booking["opening_resolved_at"] is None
        )
        if resolved:
            tx.run(
                """
                UPDATE reservations
                SET opening_resolved_at = %s, opening_resolved_by = %s
                WHERE id = %s AND opening_resolved_at IS NULL
                """,
                (stamp, user_id, booking_id),
            )
        return True, "Xona ochilgani qayd etildi.", booking["requester_telegram_id"], resolved


def resolve_opening_problem(
    booking_id: int, telegram_id: int, admin_override: bool = False
) -> tuple[bool, str, Optional[int]]:
    """«Yo‘q» javobidan keyingi muammoni yopadi (11.3: hal bo‘lguncha nazoratda)."""
    with transaction() as tx:
        booking = tx.one(
            """
            SELECT bk.id, bk.opening_feedback, bk.opening_resolved_at,
                   u.telegram_id AS requester_telegram_id, r.building_id, r.floor_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            WHERE bk.id = %s FOR UPDATE
            """,
            (booking_id,),
        )
        if booking is None:
            return False, "Bron topilmadi.", None
        if booking["opening_feedback"] != "NO":
            return False, "Bu bron bo‘yicha ochilmagan degan murojaat yo‘q.", None
        if booking["opening_resolved_at"] is not None:
            return False, "Muammo avval yopilgan.", None
        user_id, allowed = _actor(
            tx, telegram_id, booking["building_id"], booking["floor_id"], admin_override
        )
        if not allowed:
            return False, "Bu murojaatni yopish huquqingiz yo‘q.", None
        tx.run(
            """
            UPDATE reservations
            SET opening_resolved_at = %s, opening_resolved_by = %s
            WHERE id = %s AND opening_resolved_at IS NULL
            """,
            (_fmt(config.now()), user_id, booking_id),
        )
        return True, "Muammo hal qilindi deb belgilandi.", booking["requester_telegram_id"]


def mark_problem_notified(booking_id: int) -> None:
    """«Yo‘q» bo‘yicha ogohlantirish yuborilgan vaqtni yozadi (eslatma hisobi uchun)."""
    with transaction() as tx:
        tx.run(
            "UPDATE reservations SET problem_notified_at = %s WHERE id = %s",
            (_fmt(config.now()), booking_id),
        )


def get_due_problem_reminders(now: Optional[datetime] = None) -> list[Row]:
    """Yopilmagan «Yo‘q» murojaatlari: oxirgi ogohlantirishdan 10 daqiqa o‘tgan,
    eslatmalar soni chegaradan oshmagan (11.3: hal etilguncha nazoratda turadi)."""
    current = now or config.now()
    threshold = _fmt(current - timedelta(minutes=PROBLEM_REMINDER_MINUTES))
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT bk.id, bk.booking_date, bk.start_time, bk.end_time,
                   bk.feedback_answered_at, bk.problem_reminders, bk.opening_confirmed_at,
                   u.full_name AS requester_name, r.name AS room_name, r.room_number,
                   staff_user.telegram_id AS staff_telegram_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            LEFT JOIN staff s ON s.id = bk.staff_id
            LEFT JOIN users staff_user ON staff_user.id = s.user_id
            WHERE bk.opening_feedback = 'NO' AND bk.opening_resolved_at IS NULL
              AND bk.problem_reminders < %s
              AND COALESCE(bk.problem_notified_at, bk.feedback_answered_at) <= %s
            ORDER BY bk.id
            """,
            (PROBLEM_MAX_REMINDERS, threshold),
        )


def mark_problem_reminded(booking_id: int) -> None:
    with transaction() as tx:
        tx.run(
            """
            UPDATE reservations
            SET problem_reminders = problem_reminders + 1, problem_notified_at = %s
            WHERE id = %s
            """,
            (_fmt(config.now()), booking_id),
        )


_FOLLOWUP_FILTERS = {
    # talaba «Yo‘q» degan va hali yopilmagan murojaatlar
    "problems": "bk.opening_feedback = 'NO' AND bk.opening_resolved_at IS NULL",
    # savol yuborilgan, talaba javob bermagan (11.4)
    "unanswered": "bk.feedback_sent_at IS NOT NULL AND bk.opening_feedback IS NULL",
}


def get_opening_followups(
    telegram_id: int,
    admin_override: bool = False,
    kind: str = "problems",
    page: int = 0,
    page_size: int = FOLLOWUP_PAGE_SIZE,
) -> Optional[dict[str, Any]]:
    """Ochish nazorati ro‘yxati (sahifalab). Huquq bo‘lmasa None.

    Xodim faqat o‘z hududidagi xonalarni, administrator hammasini ko‘radi.
    """
    if kind not in _FOLLOWUP_FILTERS:
        raise ValueError("Noma’lum ro‘yxat turi.")
    with transaction(write=False) as tx:
        user = tx.one("SELECT id, role FROM users WHERE telegram_id = %s", (telegram_id,))
        is_admin = admin_override or (user is not None and user["role"] == "admin")
        if not is_admin:
            if user is None:
                return None
            if tx.one("SELECT 1 FROM staff WHERE user_id = %s LIMIT 1", (user["id"],)) is None:
                return None

        scope_sql, scope_params = "", []
        if not is_admin:
            scope_sql = """
              AND EXISTS (
                  SELECT 1 FROM staff assigned
                  WHERE assigned.user_id = %s
                    AND assigned.building_id = r.building_id
                    AND (assigned.floor_id = r.floor_id OR assigned.floor_id IS NULL)
                    AND (bk.staff_id IS NULL OR bk.staff_id = assigned.id)
              )
            """
            scope_params = [user["id"]]

        base = "FROM reservations bk JOIN rooms r ON r.id = bk.room_id WHERE "
        counts = {
            name: tx.one(
                f"SELECT COUNT(*) AS n {base}{condition}{scope_sql}", scope_params
            )["n"]
            for name, condition in _FOLLOWUP_FILTERS.items()
        }
        pages = max(1, -(-counts[kind] // page_size))
        page = min(max(page, 0), pages - 1)
        rows = tx.all(
            f"""
            SELECT bk.id, bk.status, bk.booking_date, bk.start_time, bk.end_time,
                   bk.opening_feedback, bk.feedback_sent_at, bk.feedback_answered_at,
                   bk.opening_confirmed_at, bk.opening_delay_minutes,
                   bk.feedback_delivery_failed,
                   u.full_name AS requester_name, u.group_name,
                   r.room_number, r.name AS room_name, b.name AS building_name,
                   f.floor_number, staff_user.full_name AS staff_name
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            JOIN buildings b ON b.id = r.building_id
            JOIN floors f ON f.id = r.floor_id
            LEFT JOIN staff s ON s.id = bk.staff_id
            LEFT JOIN users staff_user ON staff_user.id = s.user_id
            WHERE {_FOLLOWUP_FILTERS[kind]}{scope_sql}
            ORDER BY bk.booking_date DESC, bk.start_time DESC, bk.id DESC
            LIMIT %s OFFSET %s
            """,
            [*scope_params, page_size, page * page_size],
        )

    current = config.now()
    for row in rows:
        starts = datetime.strptime(
            f"{row['booking_date']} {row['start_time']}", "%Y-%m-%d %H:%M"
        )
        ends = datetime.strptime(
            f"{row['booking_date']} {row['end_time']}", "%Y-%m-%d %H:%M"
        )
        row["can_confirm"] = (
            row["opening_confirmed_at"] is None
            and starts - timedelta(minutes=OPENING_EARLY_MINUTES) <= current <= ends
        )
    return {"kind": kind, "page": page, "pages": pages, "rows": rows, "counts": counts}


def get_due_opening_feedback(now: Optional[datetime] = None) -> list[Row]:
    """Boshlanishidan 5 daqiqa o‘tgan, hali so‘ralmagan bronlar (11.1)."""
    current = now or config.now()
    due = current - timedelta(minutes=FEEDBACK_DELAY_MINUTES)
    due_date, due_time = due.strftime("%Y-%m-%d"), due.strftime("%H:%M:%S")
    stale_claim = _fmt(current - timedelta(minutes=FEEDBACK_CLAIM_STALE_MINUTES))
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT bk.id, bk.booking_date, bk.start_time, bk.end_time,
                   u.telegram_id AS requester_id, u.full_name AS requester_name,
                   r.room_number, r.name AS room_name, b.name AS building_name,
                   staff_user.telegram_id AS staff_telegram_id
            FROM reservations bk
            JOIN users u ON u.id = bk.user_id
            JOIN rooms r ON r.id = bk.room_id
            JOIN buildings b ON b.id = r.building_id
            LEFT JOIN staff s ON s.id = bk.staff_id
            LEFT JOIN users staff_user ON staff_user.id = s.user_id
            WHERE bk.status IN ('approved', 'completed')
              AND bk.feedback_sent_at IS NULL
              AND bk.opening_feedback IS NULL
              AND (bk.booking_date < %s
                   OR (bk.booking_date = %s AND bk.start_time <= %s))
              AND (bk.feedback_claimed_at IS NULL OR bk.feedback_claimed_at <= %s)
            ORDER BY bk.booking_date, bk.start_time, bk.id
            """,
            (due_date, due_date, due_time, stale_claim),
        )


def claim_opening_feedback(
    booking_id: int, now: Optional[datetime] = None
) -> Optional[str]:
    """Savol yuborishni band qiladi (ikki marta yuborilmasligi uchun)."""
    current = now or config.now()
    due = current - timedelta(minutes=FEEDBACK_DELAY_MINUTES)
    due_date, due_time = due.strftime("%Y-%m-%d"), due.strftime("%H:%M:%S")
    claimed_at = _fmt(current)
    stale_claim = _fmt(current - timedelta(minutes=FEEDBACK_CLAIM_STALE_MINUTES))
    with transaction() as tx:
        changed = tx.run(
            """
            UPDATE reservations
            SET feedback_claimed_at = %s
            WHERE id = %s AND status IN ('approved', 'completed')
              AND feedback_sent_at IS NULL
              AND opening_feedback IS NULL
              AND (booking_date < %s OR (booking_date = %s AND start_time <= %s))
              AND (feedback_claimed_at IS NULL OR feedback_claimed_at <= %s)
            """,
            (claimed_at, booking_id, due_date, due_date, due_time, stale_claim),
        )
        return claimed_at if changed == 1 else None


def mark_opening_feedback_sent(booking_id: int, claimed_at: str) -> bool:
    with transaction() as tx:
        changed = tx.run(
            """
            UPDATE reservations
            SET feedback_sent_at = %s, feedback_claimed_at = NULL
            WHERE id = %s AND feedback_sent_at IS NULL AND feedback_claimed_at = %s
            """,
            (_fmt(config.now()), booking_id, claimed_at),
        )
        return changed == 1


def release_opening_feedback_claim(booking_id: int, claimed_at: str) -> int:
    """Yuborish o‘xshamadi: bandlikni bo‘shatadi. Qaytaradi: jami urinishlar soni."""
    with transaction() as tx:
        tx.run(
            """
            UPDATE reservations
            SET feedback_claimed_at = NULL, feedback_attempts = feedback_attempts + 1
            WHERE id = %s AND feedback_sent_at IS NULL AND feedback_claimed_at = %s
            """,
            (booking_id, claimed_at),
        )
        row = tx.one(
            "SELECT feedback_attempts FROM reservations WHERE id = %s", (booking_id,)
        )
        return row["feedback_attempts"] if row else 0


def mark_opening_feedback_failed(booking_id: int) -> None:
    """Savolni yetkazib bo‘lmadi (masalan, talaba botni bloklagan).

    So‘rov yo‘qolib ketmaydi: javobsiz sifatida ro‘yxat va statistikada turadi.
    """
    with transaction() as tx:
        tx.run(
            """
            UPDATE reservations
            SET feedback_sent_at = %s, feedback_claimed_at = NULL,
                feedback_delivery_failed = 1
            WHERE id = %s AND feedback_sent_at IS NULL
            """,
            (_fmt(config.now()), booking_id),
        )


# ---------------------------------------------------------------------------
# Vaqt eslatmalari (ochish / yopish)
# ---------------------------------------------------------------------------
_EVENT_SELECT = """
    SELECT bk.id, %s AS event_type, bk.booking_date,
           bk.start_time, bk.end_time, u.telegram_id AS requester_id,
           u.full_name AS requester_name, r.name AS room_name,
           r.room_number, b.name AS building_name,
           staff_user.telegram_id AS staff_telegram_id
    FROM reservations bk
    JOIN users u ON u.id = bk.user_id
    JOIN rooms r ON r.id = bk.room_id
    JOIN buildings b ON b.id = r.building_id
    LEFT JOIN staff s ON s.id = bk.staff_id
    LEFT JOIN users staff_user ON staff_user.id = s.user_id
"""


def get_due_booking_events(now: Optional[datetime] = None) -> list[Row]:
    current = now or config.now()
    today, current_time = current.strftime("%Y-%m-%d"), current.strftime("%H:%M:%S")
    with transaction(write=False) as tx:
        opening = tx.all(
            _EVENT_SELECT
            + """
            WHERE bk.status = 'approved' AND bk.open_notified_at IS NULL
              AND bk.booking_date = %s AND bk.start_time <= %s AND bk.end_time > %s
            ORDER BY bk.start_time, bk.id
            """,
            ("open", today, current_time, current_time),
        )
        closing = tx.all(
            _EVENT_SELECT
            + """
            WHERE bk.status = 'approved' AND bk.close_notified_at IS NULL
              AND (bk.booking_date < %s
                   OR (bk.booking_date = %s AND bk.end_time <= %s))
            ORDER BY bk.booking_date, bk.end_time, bk.id
            """,
            ("close", today, today, current_time),
        )
        return opening + closing


def mark_booking_event_sent(booking_id: int, event_type: str) -> None:
    if event_type not in {"open", "close"}:
        raise ValueError("Noma’lum bron hodisasi.")
    column = "open_notified_at" if event_type == "open" else "close_notified_at"
    with transaction() as tx:
        tx.run(
            f"UPDATE reservations SET {column} = %s WHERE id = %s AND {column} IS NULL",
            (_fmt(config.now()), booking_id),
        )
        if event_type == "close":
            tx.run(
                "UPDATE reservations SET status = 'completed' WHERE id = %s AND status = 'approved'",
                (booking_id,),
            )


# ---------------------------------------------------------------------------
# Xodim va administrator
# ---------------------------------------------------------------------------
def get_staff_dashboard(telegram_id: int) -> Optional[dict[str, Any]]:
    with transaction(write=False) as tx:
        user = tx.one("SELECT id, role FROM users WHERE telegram_id = %s", (telegram_id,))
        if user is None:
            return None
        is_admin = user["role"] == "admin"
        assigned_count = tx.one(
            "SELECT COUNT(*) AS n FROM staff WHERE user_id = %s", (user["id"],)
        )["n"]
        if not is_admin and not assigned_count:
            return None

        if is_admin:
            rooms = tx.all(
                """
                SELECT r.id, r.name, r.room_number, r.is_blocked,
                       b.name AS building_name, f.floor_number
                FROM rooms r
                JOIN buildings b ON b.id = r.building_id
                JOIN floors f ON f.id = r.floor_id
                ORDER BY b.name, f.floor_number, r.name
                """
            )
            staff_rows = tx.all(
                """
                SELECT u.full_name, b.name AS building_name, f.floor_number
                FROM staff s JOIN users u ON u.id = s.user_id
                JOIN buildings b ON b.id = s.building_id
                LEFT JOIN floors f ON f.id = s.floor_id
                ORDER BY b.name, f.floor_number, u.full_name
                """
            )
        else:
            rooms = tx.all(
                """
                SELECT DISTINCT r.id, r.name, r.room_number, r.is_blocked,
                       b.name AS building_name, f.floor_number
                FROM rooms r
                JOIN buildings b ON b.id = r.building_id
                JOIN floors f ON f.id = r.floor_id
                JOIN staff s ON s.building_id = r.building_id
                  AND (s.floor_id = r.floor_id OR s.floor_id IS NULL)
                WHERE s.user_id = %s
                ORDER BY b.name, f.floor_number, r.name
                """,
                (user["id"],),
            )
            staff_rows = tx.all(
                """
                SELECT DISTINCT u.full_name, b.name AS building_name, f.floor_number
                FROM staff s JOIN users u ON u.id = s.user_id
                JOIN buildings b ON b.id = s.building_id
                LEFT JOIN floors f ON f.id = s.floor_id
                WHERE s.building_id IN (
                    SELECT building_id FROM staff WHERE user_id = %s
                )
                ORDER BY b.name, f.floor_number, u.full_name
                """,
                (user["id"],),
            )
        return {"is_admin": is_admin, "rooms": rooms, "staff": staff_rows}


def toggle_room_block(
    room_id: int, telegram_id: int, admin_override: bool = False
) -> tuple[bool, Optional[bool], str]:
    with transaction() as tx:
        room = tx.one(
            "SELECT building_id, floor_id, is_blocked FROM rooms WHERE id = %s FOR UPDATE",
            (room_id,),
        )
        if room is None:
            return False, None, "Xona topilmadi."
        _, allowed = _actor(
            tx, telegram_id, room["building_id"], room["floor_id"], admin_override
        )
        if not allowed:
            return False, None, "Bu xonani boshqarish huquqingiz yo‘q."
        new_state = not bool(room["is_blocked"])
        tx.run("UPDATE rooms SET is_blocked = %s WHERE id = %s", (int(new_state), room_id))
        return True, new_state, "Xona holati yangilandi."


def add_room(
    building_name: str,
    floor_number: int,
    room_number: str,
    room_type: str,
    capacity: int,
) -> int:
    if floor_number < 0 or capacity < 1:
        raise ValueError("Qavat yoki sig‘im qiymati noto‘g‘ri.")
    building_name = building_name.strip()
    room_number = room_number.strip()
    room_type = room_type.strip()
    if not building_name or not room_number or not room_type:
        raise ValueError("Bino, xona raqami va xona turi bo‘sh bo‘lmasin.")
    with transaction() as tx:
        building = tx.one(
            "SELECT id FROM buildings WHERE name = %s FOR UPDATE", (building_name,)
        )
        building_id = (
            building["id"]
            if building
            else tx.insert("INSERT INTO buildings (name) VALUES (%s)", (building_name,))
        )
        floor = tx.one(
            "SELECT id FROM floors WHERE building_id = %s AND floor_number = %s",
            (building_id, floor_number),
        )
        floor_id = (
            floor["id"]
            if floor
            else tx.insert(
                "INSERT INTO floors (building_id, floor_number) VALUES (%s, %s)",
                (building_id, floor_number),
            )
        )
        existing = tx.one(
            "SELECT id FROM rooms WHERE building_id = %s AND room_number = %s",
            (building_id, room_number),
        )
        if existing:
            raise ValueError("Bu binoda shu raqamli xona allaqachon bor.")
        return tx.insert(
            """
            INSERT INTO rooms
                (building_id, floor_id, name, room_number, room_type, capacity)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (building_id, floor_id, room_number, room_number, room_type, capacity),
        )


def add_class_schedule(
    room_number: str,
    day_of_week: int,
    start_time: str,
    end_time: str,
    subject_title: str,
) -> int:
    if day_of_week < 0 or day_of_week > 6:
        raise ValueError("Hafta kuni 0 (Dushanba) dan 6 (Yakshanba) gacha bo‘lsin.")
    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")
    except ValueError as exc:
        raise ValueError("Vaqt HH:MM formatida bo‘lishi kerak.") from exc
    if start.strftime("%H:%M") != start_time or end.strftime("%H:%M") != end_time:
        raise ValueError("Vaqt HH:MM formatida bo‘lishi kerak.")
    if end <= start:
        raise ValueError("Dars tugash vaqti boshlanishdan keyin bo‘lishi kerak.")
    number = room_number.strip()
    with transaction() as tx:
        room = tx.one(
            "SELECT id FROM rooms WHERE room_number = %s OR name = %s LIMIT 1",
            (number, number),
        )
        if room is None:
            raise ValueError("Xona raqami topilmadi.")
        conflict = tx.one(
            """
            SELECT 1 FROM class_schedule
            WHERE room_id = %s AND day_of_week = %s
              AND start_time < %s AND end_time > %s LIMIT 1
            """,
            (room["id"], day_of_week, end_time, start_time),
        )
        if conflict:
            raise ValueError("Bu vaqt oralig‘ida dars jadvali allaqachon mavjud.")
        return tx.insert(
            """
            INSERT INTO class_schedule
                (room_id, day_of_week, start_time, end_time, subject_title)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (room["id"], day_of_week, start_time, end_time, subject_title.strip()[:200]),
        )


def assign_staff(
    telegram_id: int, building_id: int, floor_number: Optional[int]
) -> None:
    with transaction() as tx:
        user = tx.one("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
        building = tx.one("SELECT id FROM buildings WHERE id = %s", (building_id,))
        if user is None or building is None:
            raise ValueError("Xodim /start qilgan va bino bazada mavjud bo‘lishi kerak.")
        floor_id = None
        if floor_number is not None:
            floor = tx.one(
                "SELECT id FROM floors WHERE building_id = %s AND floor_number = %s",
                (building_id, floor_number),
            )
            if floor is None:
                raise ValueError("Ko‘rsatilgan qavat bu binoda topilmadi.")
            floor_id = floor["id"]
        if floor_id is None:
            exists = tx.one(
                "SELECT 1 FROM staff WHERE user_id = %s AND building_id = %s AND floor_id IS NULL",
                (user["id"], building_id),
            )
        else:
            exists = tx.one(
                "SELECT 1 FROM staff WHERE user_id = %s AND building_id = %s AND floor_id = %s",
                (user["id"], building_id, floor_id),
            )
        if not exists:
            tx.insert(
                "INSERT INTO staff (user_id, building_id, floor_id) VALUES (%s, %s, %s)",
                (user["id"], building_id, floor_id),
            )
        tx.run(
            "UPDATE users SET role = 'staff' WHERE id = %s AND role = 'student'",
            (user["id"],),
        )


def get_buildings() -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all("SELECT id, name FROM buildings ORDER BY name")


def get_room_schedule(room_id: int) -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT day_of_week, start_time, end_time, subject_title
            FROM class_schedule WHERE room_id = %s
            ORDER BY day_of_week, start_time
            """,
            (room_id,),
        )


def add_feedback(telegram_id: int, text: str) -> int:
    with transaction() as tx:
        user = tx.one("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
        if user is None:
            raise ValueError("Avval /start orqali ro‘yxatdan o‘ting.")
        return tx.insert(
            "INSERT INTO feedbacks (user_id, feedback_text, created_at) VALUES (%s, %s, %s)",
            (user["id"], text.strip(), _fmt(config.now())),
        )


def get_feedbacks(limit: int = 20) -> list[Row]:
    with transaction(write=False) as tx:
        return tx.all(
            """
            SELECT fb.id, fb.feedback_text, fb.status, fb.created_at,
                   u.full_name, u.telegram_id
            FROM feedbacks fb JOIN users u ON u.id = fb.user_id
            ORDER BY fb.created_at DESC, fb.id DESC
            LIMIT %s
            """,
            (limit,),
        )


def get_admin_telegram_ids() -> set[int]:
    with transaction(write=False) as tx:
        return {
            row["telegram_id"]
            for row in tx.all("SELECT telegram_id FROM users WHERE role = 'admin'")
        }


def get_admin_statistics() -> dict[str, Any]:
    """11.7: administrator statistikasi.

    «Ochish so‘rovi» — talabaga savol yuborilgan bron. Xodim natijasi shu xonaga
    biriktirilgan mas’ulga yoziladi; biriktirilmagan bo‘lsa — xonani ochgan,
    u ham bo‘lmasa — bronni tasdiqlagan odamga.
    """
    with transaction(write=False) as tx:
        counts = tx.one(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END) AS approved,
                   SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) AS rejected,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN status = 'expired' THEN 1 ELSE 0 END) AS expired,
                   SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled
            FROM reservations
            """
        )
        top_rooms = tx.all(
            """
            SELECT r.room_number, r.name, COUNT(*) AS booking_count
            FROM reservations bk JOIN rooms r ON r.id = bk.room_id
            GROUP BY r.id, r.room_number, r.name
            ORDER BY booking_count DESC, r.name
            LIMIT 5
            """
        )
        feedback_count = tx.one("SELECT COUNT(*) AS n FROM feedbacks")["n"]
        opening = tx.one(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN opening_feedback = 'YES' THEN 1 ELSE 0 END) AS yes,
                   SUM(CASE WHEN opening_feedback = 'NO' THEN 1 ELSE 0 END) AS no,
                   SUM(CASE WHEN opening_feedback IS NULL THEN 1 ELSE 0 END) AS unanswered,
                   SUM(CASE WHEN opening_feedback IS NULL
                             AND feedback_delivery_failed = 1 THEN 1 ELSE 0 END) AS undelivered,
                   SUM(CASE WHEN opening_feedback = 'NO'
                             AND opening_resolved_at IS NULL THEN 1 ELSE 0 END) AS open_problems,
                   SUM(CASE WHEN opening_confirmed_at IS NULL THEN 1 ELSE 0 END) AS not_confirmed,
                   COUNT(opening_delay_minutes) AS delay_count,
                   AVG(opening_delay_minutes) AS average_delay
            FROM reservations
            WHERE feedback_sent_at IS NOT NULL
            """
        )
        staff_stats = tx.all(
            """
            SELECT COALESCE(u.full_name, 'Biriktirilmagan') AS staff_name,
                   COUNT(*) AS total,
                   SUM(CASE WHEN t.opening_feedback = 'YES' THEN 1 ELSE 0 END) AS yes,
                   SUM(CASE WHEN t.opening_feedback = 'NO' THEN 1 ELSE 0 END) AS no,
                   SUM(CASE WHEN t.opening_feedback IS NULL THEN 1 ELSE 0 END) AS unanswered,
                   SUM(CASE WHEN t.opening_confirmed_at IS NULL THEN 1 ELSE 0 END) AS not_confirmed,
                   AVG(t.opening_delay_minutes) AS average_delay
            FROM (
                SELECT bk.opening_feedback, bk.opening_confirmed_at,
                       bk.opening_delay_minutes,
                       COALESCE(s.user_id, bk.opening_confirmed_by, bk.decided_by)
                           AS responsible_id
                FROM reservations bk
                LEFT JOIN staff s ON s.id = bk.staff_id
                WHERE bk.feedback_sent_at IS NOT NULL
            ) t
            LEFT JOIN users u ON u.id = t.responsible_id
            GROUP BY t.responsible_id, u.full_name
            ORDER BY total DESC, staff_name
            """
        )

    for row in [opening, *staff_stats]:
        if row["average_delay"] is not None:
            row["average_delay"] = float(row["average_delay"])
        for key in ("yes", "no", "unanswered", "not_confirmed"):
            row[key] = row[key] or 0
    for key in ("undelivered", "open_problems"):
        opening[key] = opening[key] or 0
    return {
        "bookings": {key: value or 0 for key, value in counts.items()},
        "top_rooms": top_rooms,
        "feedback_count": feedback_count,
        "opening_feedback": dict(opening),
        "staff_opening_stats": staff_stats,
    }


if __name__ == "__main__":
    init_db()
    print(f"UniRoom ma’lumotlar bazasi tayyor ({config.DB_ENGINE}).")
