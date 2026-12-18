"""Hamma ssenariyni ishga tushiradi.

    python tests/run.py                      # SQLite (hech narsa sozlash shart emas)
    DB_ENGINE=mysql MYSQL_USER=... MYSQL_PASSWORD=... python tests/run.py
                                             # MySQL: <MYSQL_DATABASE>_test bazasida

Windows (PowerShell):  $env:DB_ENGINE="mysql"; python tests\\run.py
"""
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):  # Windows konsolida o‘zbekcha belgilar va emoji uchun
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import muhit  # noqa: E402
from ssenariylar import SSENARIYLAR  # noqa: E402

logging.getLogger("uniroom").setLevel(logging.CRITICAL)      # kutilgan ogohlantirishlar
logging.getLogger("aiogram").setLevel(logging.CRITICAL)


async def hammasi() -> None:
    for ssenariy in SSENARIYLAR:
        muhit.bazani_tozala()
        muhit.sessiya.jurnal.clear()
        muhit.sessiya.urinishlar.clear()
        print(f"\n################ {ssenariy.__name__} — {ssenariy.__doc__}")
        await ssenariy()
    await muhit.bot.session.close()


if __name__ == "__main__":
    baza = muhit.config.DB_ENGINE
    if baza == "mysql":
        baza += f" ({muhit.config.MYSQL_DATABASE} @ {muhit.config.MYSQL_HOST})"
    print("Baza:", baza)
    asyncio.run(hammasi())
    muhit.database.close_connection()
    otdi = sum(1 for n in muhit.NATIJA if n[1])
    print(f"\nJAMI: {otdi} / {len(muhit.NATIJA)} tekshiruv o‘tdi  [{baza}]")
    for nom, ok, izoh in muhit.NATIJA:
        if not ok:
            print("  O‘TMADI:", nom, "—", izoh)
    sys.exit(0 if otdi == len(muhit.NATIJA) else 1)
