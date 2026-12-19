"""Sinov ssenariylari. Har biri toza bazadan boshlanadi (run.py ga qarang)."""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone

from muhit import (Soat, bos, bot, bron, database, ekran, haqiqiy_now, main,
                   nechta, oxirgi, oxirgi_bron, sessiya, tekshir, tik, yoz)

TALABA, XODIM, ADMIN, TALABA2, XODIM2 = 111, 222, 999, 333, 444
SAVOL = "sizga o‘z vaqtida ochib berildimi?"
YOQ_MATNI = (
    "Javobingiz qabul qilindi. Mas’ul xodimga xabar yuborildi. "
    "Iltimos, xodim bilan bog‘lanishingizni kuting."
)


def tayyorla(admin: bool = True, xodim: bool = True) -> None:
    main.ADMIN_IDS = {ADMIN} if admin else set()
    sessiya.bloklagan.clear()
    main._event_attempts.clear()
    database.register_user(TALABA, "Ali", "Valiyev", "SE-21")
    database.register_user(TALABA2, "Laylo", "Karimova", "SE-22")
    database.register_user(XODIM, "Sardor", "Xodimov", "xodim")
    database.register_user(XODIM2, "Bekzod", "Navbatchi", "xodim")
    database.register_user(ADMIN, "Bosh", "Admin", "admin")
    for xona in ("204", "205", "206", "207"):
        database.add_room("A-bino", 2, xona, "auditoriya", 30)
    database.add_room("A-bino", 3, "305", "laboratoriya", 20)
    if xodim:
        database.assign_staff(XODIM, 1, 2)


async def bron_qil(kim, xona, vaqt, kun=None):
    """Bot orqali bron qilish: /book -> xona -> kun (tugma) -> vaqt."""
    await yoz(kim, "/book")
    await yoz(kim, xona)
    e = ekran(kim)
    sanalar = [t[1] for t in e[2] if t[1].startswith("bookdate:")]
    if sanalar:  # xona qabul qilindi — kun so‘ralyapti
        await bos(kim, kim, e[0], f"bookdate:{kun}" if kun else sanalar[0])
    await yoz(kim, vaqt)
    return oxirgi_bron()


async def tasdiqla(kim, bron_id):
    x = oxirgi(kim, f"#{bron_id}")
    assert x, f"#{bron_id} bo‘yicha {kim} ga so‘rov kelmagan"
    return await bos(kim, kim, x[0], f"decision:approve:{bron_id}")


def tez_bron(kim, xona, vaqt, tasdiqlovchi=XODIM, admin=False, tasdiq=True):
    """Baza funksiyalari orqali bron + tasdiq (Telegram xabarlarisiz)."""
    bid, _, sabab = database.create_booking(kim, xona, Soat.hozir.strftime("%Y-%m-%d"), vaqt)
    assert bid, sabab
    if tasdiq:
        ok, natija, _ = database.decide_booking(bid, tasdiqlovchi, True, admin_override=admin)
        assert ok, natija
    return bid


def royxat(tur, kim=XODIM, admin=False, sahifa=0):
    return database.get_opening_followups(kim, admin_override=admin, kind=tur, page=sahifa)


def royxatda(bid, tur, kim=XODIM, admin=False):
    """Bron nazorat ro‘yxatining istalgan sahifasida bormi."""
    data = royxat(tur, kim, admin)
    if data is None:
        return False
    for sahifa in range(data["pages"]):
        if any(r["id"] == bid for r in royxat(tur, kim, admin, sahifa)["rows"]):
            return True
    return False


# ---------------------------------------------------------------------------
async def s1_asosiy_oqim():
    """11.1–11.7: topshiriqdagi misol, Ha / Yo‘q / javobsiz, statistika."""
    tayyorla()

    print("\n=== 11.1 · Topshiriqdagi misol: 204-xona, 13:30 ===")
    Soat.qoy("2026-12-21 13:00:00")
    b1 = await bron_qil(TALABA, "204", "13:30")
    q = bron(b1)
    tekshir("bron yaratildi, tugash vaqti 14:50 (1 para = 80 daqiqa)", q.get("end_time") == "14:50")
    tekshir("mas’ul xodimga tasdiqlash so‘rovi bordi", oxirgi(XODIM, f"#{b1}") is not None)
    await tasdiqla(XODIM, b1)
    q = bron(b1)
    tekshir("xodim tasdiqladi; kim va qachon tasdiqlagani yozildi",
            q["status"] == "approved" and q["decided_by"] is not None and q["decided_at"] == "2026-12-21 13:00:00")

    Soat.qoy("2026-12-21 13:30:05"); await tik()
    x = oxirgi(XODIM, "Xonani ochish vaqti")
    tekshir("13:30 da xodimga «Xonani ochish vaqti» + «Xonani ochdim» tugmasi",
            bool(x) and any("openconfirm" in t[1] for t in x[2]))
    Soat.qoy("2026-12-21 13:34:59"); await tik()
    tekshir("13:34:59 da talabadan hali so‘ralmagan", nechta(TALABA, SAVOL) == 0)

    Soat.qoy("2026-12-21 13:35:00"); await tik()
    f = oxirgi(TALABA, SAVOL)
    tekshir("13:35:00 da talabaga savol keldi", f is not None)
    print("     matn:", f[1].replace("\n", " | ") if f else None)
    print("     tugmalar:", f[2] if f else None)
    tekshir("matn: «204-xona sizga o‘z vaqtida ochib berildimi?»",
            bool(f) and f"204-xona</b> {SAVOL}" in f[1])
    tekshir("ikkita tugma: Ha / Yo‘q",
            bool(f) and [t[0] for t in f[2]] == ["✅ Ha, vaqtida ochib berildi", "❌ Yo‘q, ochib berilmadi"])
    tekshir("feedback_sent_at yozildi", bron(b1)["feedback_sent_at"] == "2026-12-21 13:35:00")
    Soat.qoy("2026-12-21 13:35:30"); await tik()
    Soat.qoy("2026-12-21 13:38:00"); await tik()
    tekshir("savol takror yuborilmadi", nechta(TALABA, SAVOL) == 1)

    print("\n=== 11.2 · «Ha» javobi ===")
    Soat.qoy("2026-12-21 13:38:20")
    j = await bos(TALABA2, TALABA, f[0], f"openfb:yes:{b1}")
    tekshir("boshqa talaba javob bera olmaydi", bron(b1)["opening_feedback"] is None and j[1] is True)
    await bos(TALABA, TALABA, f[0], f"openfb:yes:{b1}")
    q = bron(b1)
    tekshir("opening_feedback = YES", q["opening_feedback"] == "YES")
    tekshir("feedback_answered_at saqlandi", q["feedback_answered_at"] == "2026-12-21 13:38:20")
    with database.transaction(write=False) as tx:
        jurnal = tx.all("SELECT reservation_id, answer, answered_at FROM opening_feedback")
    tekshir("javob opening_feedback jadvaliga ham yozildi",
            [(r["reservation_id"], r["answer"]) for r in jurnal] == [(b1, "YES")])
    t = oxirgi(TALABA, "", tur="tahrir")
    tekshir("11.5: javobdan keyin ikkala tugma olib tashlandi", bool(t) and t[0] == f[0] and t[2] == [])
    tekshir("«Ha» dan keyin so‘rov nazorat ro‘yxatlarida yo‘q (muvaffaqiyatli)",
            not royxatda(b1, "problems") and not royxatda(b1, "unanswered"))

    print("\n=== 11.5 · Takroriy javob ===")
    j = await bos(TALABA, TALABA, f[0], f"openfb:no:{b1}")
    tekshir("ikkinchi javob («Yo‘q») rad etildi", bron(b1)["opening_feedback"] == "YES" and j[1] is True)
    tekshir("rad etilgan «Yo‘q» ogohlantirish yubormadi", nechta(XODIM, "xona ochilmadi") == 0)
    with database.transaction(write=False) as tx:
        tekshir("jadvalda ham bitta javob", tx.one("SELECT COUNT(*) AS n FROM opening_feedback")["n"] == 1)

    print("\n=== 11.3 · «Yo‘q» javobi ===")
    Soat.qoy("2026-12-21 14:00:00")
    b2 = await bron_qil(TALABA, "205", "15:30")
    await tasdiqla(XODIM, b2)
    Soat.qoy("2026-12-21 15:30:10"); await tik()
    Soat.qoy("2026-12-21 15:35:10"); await tik()
    f2 = oxirgi(TALABA, f"205-xona</b> {SAVOL}")
    tekshir("savol keldi (205-xona)", f2 is not None)
    Soat.qoy("2026-12-21 15:36:00")
    await bos(TALABA, TALABA, f2[0], f"openfb:no:{b2}")
    q = bron(b2)
    tekshir("opening_feedback = NO, vaqti saqlandi",
            q["opening_feedback"] == "NO" and q["feedback_answered_at"] == "2026-12-21 15:36:00")
    ox, oa = oxirgi(XODIM, "xona ochilmadi"), oxirgi(ADMIN, "xona ochilmadi")
    tekshir("mas’ul xodimga zudlik bilan ogohlantirish", ox is not None)
    tekshir("administratorga ham xabar", oa is not None)
    print("     ogohlantirish:", ox[1].replace("\n", " | ") if ox else None)
    print("     tugmalar:", ox[2] if ox else None)
    t = oxirgi(TALABA, "", tur="tahrir")
    tekshir("talabaga topshiriqdagi matn ko‘rsatildi", YOQ_MATNI in t[1], t[1])
    tekshir("tugmalar olib tashlandi", t[2] == [])
    tekshir("so‘rov nazoratda turibdi (xodim)", royxatda(b2, "problems"))
    tekshir("so‘rov nazoratda turibdi (administrator)", royxatda(b2, "problems", ADMIN, True))

    Soat.qoy("2026-12-21 15:42:00")
    j = await bos(TALABA, TALABA, f2[0], f"openconfirm:{b2}")
    tekshir("talaba o‘zi «ochildi» deb belgilay olmaydi",
            bron(b2)["opening_confirmed_at"] is None and j[1] is True, str(j))
    j = await bos(TALABA, TALABA, f2[0], f"openresolve:{b2}")
    tekshir("talaba murojaatni o‘zi yopa olmaydi",
            bron(b2)["opening_resolved_at"] is None and j[1] is True, str(j))
    await bos(XODIM, XODIM, ox[0], f"openconfirm:{b2}")
    q = bron(b2)
    tekshir("xodim «Xonani ochdim»: opening_confirmed_at alohida saqlandi",
            q["opening_confirmed_at"] == "2026-12-21 15:42:00")
    tekshir("opening_delay_minutes = 12", q["opening_delay_minutes"] == 12, str(q["opening_delay_minutes"]))
    tekshir("kim ochgani saqlandi", q["opening_confirmed_by"] is not None)
    tekshir("muammo yopildi (opening_resolved_at)", q["opening_resolved_at"] == "2026-12-21 15:42:00")
    tekshir("talabaga «Muammo hal qilindi» xabari", oxirgi(TALABA, "Muammo hal qilindi") is not None)
    tekshir("adminga yechim xabari", oxirgi(ADMIN, "Muammo hal qilindi") is not None)
    tekshir("hal bo‘lgach nazoratdan chiqdi", not royxatda(b2, "problems"))
    j = await bos(XODIM, XODIM, ox[0], f"openconfirm:{b2}")
    tekshir("ochishni ikkinchi marta qayd etib bo‘lmaydi",
            bron(b2)["opening_confirmed_at"] == "2026-12-21 15:42:00" and j[1] is True)

    print("\n=== 11.4 · Javob berilmasa ===")
    Soat.qoy("2026-12-22 09:00:00")
    b3 = await bron_qil(TALABA2, "204", "10:30")
    await tasdiqla(XODIM, b3)
    Soat.qoy("2026-12-22 10:30:05"); await tik()
    Soat.qoy("2026-12-22 10:35:05"); await tik()
    tekshir("savol yuborildi", bron(b3)["feedback_sent_at"] == "2026-12-22 10:35:05")
    for v in ("2026-12-22 10:45:00", "2026-12-22 11:50:30", "2026-12-23 08:00:00", "2026-12-29 08:00:00"):
        Soat.qoy(v); await tik()
    q = bron(b3)
    tekshir("bir hafta o‘tsa ham javob NULL (avtomatik «Ha» emas)",
            q["opening_feedback"] is None and q["feedback_answered_at"] is None)
    tekshir("savol qayta yuborilmadi", nechta(TALABA2, SAVOL) == 1)
    tekshir("javobsiz so‘rov xodim ro‘yxatida", royxatda(b3, "unanswered"))
    tekshir("javobsiz so‘rov administrator ro‘yxatida", royxatda(b3, "unanswered", ADMIN, True))
    tekshir("javobsiz so‘rov «ochilmagan» ro‘yxatiga aralashmaydi", not royxatda(b3, "problems"))

    print("\n=== 11.7 · Administrator statistikasi (bot chiqargan matn) ===")
    await yoz(ADMIN, "/admin")
    p = ekran(ADMIN)
    await bos(ADMIN, ADMIN, p[0], "admin:stats")
    s = ekran(ADMIN)
    print("    ", s[1].replace("\n", "\n     "))
    st = database.get_admin_statistics()["opening_feedback"]
    tekshir("jami 3, o‘z vaqtida 1, ochilmagan 1, javobsiz 1",
            (st["total"], st["yes"], st["no"], st["unanswered"]) == (3, 1, 1, 1), str(st))
    tekshir("o‘rtacha kechikish 12.0 (bitta qayd bo‘yicha)",
            st["average_delay"] == 12.0 and st["delay_count"] == 1, str(st))
    tekshir("xodim qayd etmagan ochilishlar alohida ko‘rsatiladi", st["not_confirmed"] == 2, str(st))
    xs = [dict(r) for r in database.get_admin_statistics()["staff_opening_stats"]]
    tekshir("xodim bo‘yicha natija", len(xs) == 1 and xs[0]["staff_name"] == "Sardor Xodimov"
            and (xs[0]["yes"], xs[0]["no"], xs[0]["unanswered"]) == (1, 1, 1), str(xs))
    for kalit in ("Jami ochish so‘rovlari", "O‘z vaqtida ochilgan", "O‘z vaqtida ochilmagan",
                  "Talaba javob bermagan", "O‘rtacha ochish kechikishi", "Xodimlar bo‘yicha natija"):
        tekshir(f"ekranda «{kalit}» bor", kalit in s[1])

    print("\n=== Bot o‘chiq turgan bo‘lsa (qayta ishga tushish) ===")
    Soat.qoy("2026-12-29 09:00:00")
    b4 = await bron_qil(TALABA, "204", "10:30")
    await tasdiqla(XODIM, b4)
    Soat.qoy("2026-12-30 16:00:00"); await tik(); await tik()
    q = bron(b4)
    f4 = oxirgi(TALABA, f"204-xona</b> {SAVOL}")
    tekshir("bot keyin yonsa ham savol yo‘qolmaydi va bir marta yuboriladi",
            q["feedback_sent_at"] == "2026-12-30 16:00:00" and nechta(TALABA, f"204-xona</b> {SAVOL}") == 2)
    tekshir("kechikkan savolda qaysi bron haqida ekani yozilgan",
            bool(f4) and "2026-12-29 · 10:30–11:50" in f4[1], f4[1] if f4 else "")
    tekshir("bron holati yakunlangan", q["status"] == "completed")


# ---------------------------------------------------------------------------
async def s2_chekka_holatlar():
    """Oldingi tekshiruvda topilgan kamchiliklarning har biri."""
    tayyorla()

    print("\n=== A · Xodim 13:31 da «ochdim» degan, talaba 13:36 da «Yo‘q» deydi ===")
    Soat.qoy("2026-12-21 13:00:00")
    a = tez_bron(TALABA, "204", "13:30")
    Soat.qoy("2026-12-21 13:30:05"); await tik()
    eslatma = oxirgi(XODIM, "Xonani ochish vaqti")
    Soat.qoy("2026-12-21 13:31:00")
    await bos(XODIM, XODIM, eslatma[0], f"openconfirm:{a}")
    tekshir("ochish 13:31 da qayd etildi, kechikish 1 daqiqa", bron(a)["opening_delay_minutes"] == 1)
    Soat.qoy("2026-12-21 13:35:05"); await tik()
    f = oxirgi(TALABA, SAVOL)
    Soat.qoy("2026-12-21 13:36:00")
    await bos(TALABA, TALABA, f[0], f"openfb:no:{a}")
    ogoh = oxirgi(XODIM, "xona ochilmadi")
    tekshir("xodimga ogohlantirish bordi", ogoh is not None)
    print("     ogohlantirish:", ogoh[1].split("\n")[-1][:150] if ogoh else None)
    tekshir("ogohlantirishda faqat «Hal qilindi» tugmasi (ochish allaqachon qayd etilgan)",
            bool(ogoh) and [t[1] for t in ogoh[2]] == [f"openresolve:{a}"], str(ogoh[2] if ogoh else None))
    tekshir("«Yo‘q» so‘rovi hal bo‘lguncha nazoratda turadi (11.3)", royxatda(a, "problems"))
    tekshir("administrator ro‘yxatida ham bor", royxatda(a, "problems", ADMIN, True))
    Soat.qoy("2026-12-21 13:41:00")
    j = await bos(XODIM, XODIM, ogoh[0], f"openresolve:{a}")
    q = bron(a)
    tekshir("xodim muammoni yopdi", q["opening_resolved_at"] == "2026-12-21 13:41:00" and j[1] is False, str(j))
    tekshir("ochish vaqti va kechikish o‘zgarmadi",
            q["opening_confirmed_at"] == "2026-12-21 13:31:00" and q["opening_delay_minutes"] == 1)
    tekshir("talabaga «Muammo hal qilindi» xabari bordi", oxirgi(TALABA, "Muammo hal qilindi") is not None)
    tekshir("nazoratdan chiqdi", not royxatda(a, "problems"))
    j = await bos(XODIM, XODIM, ogoh[0], f"openresolve:{a}")
    tekshir("ikkinchi marta yopib bo‘lmaydi", j[1] is True, str(j))

    print("\n=== B · Talaba «Ha» dedi, xodim tugmani ertasi kuni bosmoqchi ===")
    Soat.qoy("2026-12-21 13:45:00")
    b = tez_bron(TALABA2, "205", "14:00")
    Soat.qoy("2026-12-21 14:00:05"); await tik()
    eslatma_b = oxirgi(XODIM, "Xonani ochish vaqti")
    Soat.qoy("2026-12-21 14:05:05"); await tik()
    f = oxirgi(TALABA2, f"205-xona</b> {SAVOL}")
    await bos(TALABA2, TALABA2, f[0], f"openfb:yes:{b}")
    tekshir("«Ha» + xodim bosmagan: hech qaysi nazorat ro‘yxatida yo‘q",
            not royxatda(b, "problems") and not royxatda(b, "unanswered"))
    Soat.qoy("2026-12-22 09:15:00")
    j = await bos(XODIM, XODIM, eslatma_b[0], f"openconfirm:{b}")
    q = bron(b)
    print("     ertasi kuni bosilganda bot javobi:", j)
    tekshir("bron tugagach «ochdim» qabul qilinmaydi (soxta kechikish yozilmaydi)",
            q["opening_confirmed_at"] is None and q["opening_delay_minutes"] is None and j[1] is True)
    st = database.get_admin_statistics()["opening_feedback"]
    tekshir("o‘rtacha kechikish buzilmadi (1.0 daqiqa, 1 ta qayd)",
            st["average_delay"] == 1.0 and st["delay_count"] == 1, str(st))
    tekshir("qayd etilmagan ochilish alohida sanaladi", st["not_confirmed"] == 1, str(st))

    print("\n=== C · Talaba botni bloklagan ===")
    Soat.qoy("2026-12-22 09:20:00")
    c = tez_bron(TALABA2, "206", "10:30")
    Soat.qoy("2026-12-22 10:30:05"); await tik()
    sessiya.bloklagan.add(TALABA2)
    oldin = len(sessiya.urinishlar)
    for v in ("2026-12-22 10:35:05", "2026-12-22 10:35:35", "2026-12-22 10:36:05", "2026-12-22 10:40:00"):
        Soat.qoy(v); await tik()
    q = bron(c)
    urinish = len(sessiya.urinishlar) - oldin
    tekshir("bloklagan talabaga faqat bir marta urinildi", urinish == 1, f"{urinish} marta")
    tekshir("so‘rov «yetkazilmadi» belgisi bilan saqlandi",
            q["feedback_sent_at"] == "2026-12-22 10:35:05" and q["feedback_delivery_failed"] == 1)
    tekshir("javobsizlar ro‘yxatida ko‘rinadi", royxatda(c, "unanswered"))
    st = database.get_admin_statistics()["opening_feedback"]
    tekshir("statistikada javobsiz va «yetmagan» sifatida sanaladi",
            st["unanswered"] == 1 and st["undelivered"] == 1, str(st))
    sessiya.bloklagan.discard(TALABA2)

    print("\n=== D · Qavatga xodim biriktirilmagan (3-qavat, 305-xona) ===")
    Soat.qoy("2026-12-22 11:00:00")
    d = await bron_qil(TALABA, "305", "12:00")
    tekshir("tasdiqlash so‘rovi administratorga bordi", oxirgi(ADMIN, f"#{d}") is not None)
    await tasdiqla(ADMIN, d)
    Soat.qoy("2026-12-22 12:00:05"); await tik()
    tekshir("ochish eslatmasi administratorga bordi", oxirgi(ADMIN, "Xonani ochish vaqti") is not None)
    Soat.qoy("2026-12-22 12:05:05"); await tik()
    f = oxirgi(TALABA, f"305-xona</b> {SAVOL}")
    await bos(TALABA, TALABA, f[0], f"openfb:no:{d}")
    ogoh = oxirgi(ADMIN, "xona ochilmadi")
    tekshir("«Yo‘q»: administratorga ogohlantirish bordi", ogoh is not None and "305" in ogoh[1])
    Soat.qoy("2026-12-22 12:09:00")
    await bos(ADMIN, ADMIN, ogoh[0], f"openconfirm:{d}")
    q = bron(d)
    tekshir("kim tasdiqlagani va kim ochgani bazada saqlandi",
            q["decided_by"] is not None and q["opening_confirmed_by"] is not None)
    xs = {r["staff_name"]: dict(r) for r in database.get_admin_statistics()["staff_opening_stats"]}
    print("     xodimlar kesimi:", {k: (v["total"], v["yes"], v["no"], v["unanswered"]) for k, v in xs.items()})
    tekshir("natija «Biriktirilmagan» emas, xonani ochgan odamga yozildi",
            "Biriktirilmagan" not in xs and xs.get("Bosh Admin", {}).get("no") == 1, str(list(xs)))

    print("\n=== G · Ha va Yo‘q bir vaqtda bosilsa ===")
    Soat.qoy("2026-12-22 13:00:00")
    g = tez_bron(TALABA, "207", "14:00")
    Soat.qoy("2026-12-22 14:05:05"); await tik()
    f = oxirgi(TALABA, f"207-xona</b> {SAVOL}")
    boshi = len(sessiya.jurnal)
    ogoh_oldin = nechta(XODIM, "xona ochilmadi")
    await asyncio.gather(*[bos(TALABA, TALABA, f[0], data) for data in
                           (f"openfb:yes:{g}", f"openfb:no:{g}", f"openfb:yes:{g}", f"openfb:no:{g}")])
    javoblar = [(j[3], j[4]) for j in sessiya.jurnal[boshi:] if j[0] == "javob"]
    tekshir("4 ta bosishdan faqat bittasi qabul qilindi",
            sum(1 for j in javoblar if j[1] is False) == 1 and bron(g)["opening_feedback"] in ("YES", "NO"), str(javoblar))
    tekshir("ogohlantirish ko‘pi bilan bir marta ketdi", nechta(XODIM, "xona ochilmadi") - ogoh_oldin <= 1)
    with database.transaction(write=False) as tx:
        n = tx.one("SELECT COUNT(*) AS n FROM opening_feedback WHERE reservation_id = %s", (g,))["n"]
    tekshir("opening_feedback jadvalida bitta yozuv", n == 1)

    print("\n=== Q · Savol yuborildi, lekin bazaga belgilash paytida xato chiqdi ===")
    Soat.qoy("2026-12-23 09:00:00")
    qb = tez_bron(TALABA, "204", "10:30")
    asl = main.mark_opening_feedback_sent
    chaqiriq = {"n": 0}

    def bir_marta_sinadi(*a, **k):
        chaqiriq["n"] += 1
        if chaqiriq["n"] == 1:
            raise RuntimeError("baza band")
        return asl(*a, **k)

    main.mark_opening_feedback_sent = bir_marta_sinadi
    Soat.qoy("2026-12-23 10:35:05")
    vazifa = asyncio.create_task(main._booking_scheduler(bot))
    await asyncio.sleep(0.1)          # savol ketdi, belgilash birinchi urinishda sindi
    f = oxirgi(TALABA, f"204-xona</b> {SAVOL}")
    oraliq = bron(qb)
    j = await bos(TALABA, TALABA, f[0], f"openfb:yes:{qb}")
    tekshir("belgilanmasidan oldin ham talabaning javobi qabul qilinadi",
            oraliq["feedback_sent_at"] is None and bron(qb)["opening_feedback"] == "YES" and j[1] is False, str(j))
    await asyncio.sleep(1.3)          # bot belgilashga qayta urinadi
    vazifa.cancel()
    try:
        await vazifa
    except asyncio.CancelledError:
        pass
    main.mark_opening_feedback_sent = asl
    for v in ("2026-12-23 10:36:05", "2026-12-23 10:37:10", "2026-12-23 10:40:00"):
        Soat.qoy(v); await tik()
    takror = sum(
        1 for x in sessiya.jurnal
        if x[0] == "yubor" and x[1] == TALABA and f"204-xona</b> {SAVOL}" in x[3] and x[2] >= f[0]
    )
    tekshir("savol ikkinchi marta yuborilmadi", takror == 1, f"{takror} marta")
    tekshir("feedback_sent_at to‘ldirilgan", bron(qb)["feedback_sent_at"] is not None)

    print("\n=== F · Rejalashtiruvchida kutilmagan xato ===")
    Soat.qoy("2026-12-23 11:00:00")
    fb = tez_bron(TALABA2, "205", "12:00")
    asl_kl = main.UI.opening_feedback_keyboard

    def portladi(_):
        raise RuntimeError("kutilmagan xato")

    main.UI.opening_feedback_keyboard = portladi
    main.POLL_INTERVAL_SECONDS = 0.05
    Soat.qoy("2026-12-23 12:05:05")
    vazifa = asyncio.create_task(main._booking_scheduler(bot))
    await asyncio.sleep(0.3)
    tirik_xato_paytida = not vazifa.done()
    main.UI.opening_feedback_keyboard = asl_kl
    await asyncio.sleep(0.4)
    tirik = not vazifa.done()
    vazifa.cancel()
    try:
        await vazifa
    except (asyncio.CancelledError, Exception):
        pass
    main.POLL_INTERVAL_SECONDS = 3600
    tekshir("xatodan keyin sikl to‘xtamadi", tirik_xato_paytida and tirik)
    tekshir("xato o‘tgach savol baribir yuborildi", bron(fb)["feedback_sent_at"] is not None)

    print("\n=== H · Ochishni bron boshlanmasidan ancha oldin qayd etib bo‘lmaydi ===")
    Soat.qoy("2026-12-23 13:00:00")
    h = tez_bron(TALABA, "206", "15:30")
    ok, xabar, _, _ = database.confirm_booking_opening(h, XODIM)
    tekshir("2,5 soat oldin bosilgan «ochdim» rad etiladi", not ok, xabar)
    Soat.qoy("2026-12-23 15:20:00")
    ok, xabar, _, _ = database.confirm_booking_opening(h, XODIM)
    tekshir("10 daqiqa oldin ochilsa qabul qilinadi, kechikish 0",
            ok and bron(h)["opening_delay_minutes"] == 0, xabar)


# ---------------------------------------------------------------------------
async def s3_royxat_va_eslatmalar():
    """Nazorat ro‘yxati sahifalari, bloklagan xodim, muddati o‘tgan so‘rovlar."""
    tayyorla()

    print("\n=== I · Nazorat ro‘yxatida ko‘p so‘rov ===")
    Soat.qoy("2026-12-23 14:10:00")
    with database.transaction() as tx:
        for i in range(14):
            kun = f"2026-11-{i + 1:02d}"
            tx.insert(
                "INSERT INTO reservations (room_id, user_id, staff_id, booking_date, start_time,"
                " end_time, status, created_at, feedback_sent_at)"
                " VALUES (1, 1, 1, %s, '09:00', '10:20', 'completed', %s, %s)",
                (kun, f"{kun} 08:00:00", f"{kun} 09:05:00"),
            )
        yangi_yoq = tx.insert(
            "INSERT INTO reservations (room_id, user_id, staff_id, booking_date, start_time,"
            " end_time, status, created_at, feedback_sent_at, opening_feedback, feedback_answered_at)"
            " VALUES (2, 1, 1, '2026-12-23', '14:00', '15:20', 'approved', '2026-12-23 13:00:00',"
            " '2026-12-23 14:05:00', 'NO', '2026-12-23 14:06:00')"
        )
    await yoz(XODIM, "/staff")
    panel = ekran(XODIM)
    await bos(XODIM, XODIM, panel[0], "staff:opening")
    e = ekran(XODIM)
    print("     1-ekran sarlavhasi:", e[1].split("\n")[0], "|", e[1].split("\n")[1])
    print("     tugmalar:", [t[0] for t in e[2]])
    tekshir("bugungi «Yo‘q» so‘rovi birinchi ekranda ko‘rinadi", f"#{yangi_yoq} " in e[1])
    tekshir("eski javobsizlar unga aralashmaydi", e[1].count("-xona</b>") == 1)
    tekshir("«Ochdim» va «Hal qilindi» tugmalari bor",
            any(t[1].startswith(f"oplist:confirm:{yangi_yoq}") for t in e[2])
            and any(t[1].startswith(f"oplist:resolve:{yangi_yoq}") for t in e[2]))
    tekshir("varaqlarda sonlar ko‘rsatilgan", any("Ochilmagan (1)" in t[0] for t in e[2])
            and any("Javobsiz (14)" in t[0] for t in e[2]))

    await bos(XODIM, XODIM, e[0], "oplist:show:u:0")
    e = ekran(XODIM)
    tekshir("javobsizlar: 5 tadan, 3 sahifa", e[1].count("-xona</b>") == 5 and "1/3-sahifa" in e[1], e[1][:120])
    tekshir("eng yangisi birinchi", "2026-11-14" in e[1] and "2026-11-01" not in e[1])
    tekshir("«Keyingi» tugmasi bor", any(t[1] == "oplist:show:u:1" for t in e[2]))
    await bos(XODIM, XODIM, e[0], "oplist:show:u:2")
    e = ekran(XODIM)
    tekshir("oxirgi sahifada qolgan 4 tasi", e[1].count("-xona</b>") == 4 and "3/3-sahifa" in e[1])
    tekshir("oxirgi sahifada faqat «Oldingi»", any(t[1] == "oplist:show:u:1" for t in e[2])
            and not any(t[1] == "oplist:show:u:3" for t in e[2]))
    await bos(XODIM, XODIM, e[0], "oplist:show:u:99")
    tekshir("mavjud bo‘lmagan sahifa so‘ralsa xato bermaydi", "3/3-sahifa" in ekran(XODIM)[1])

    await bos(XODIM, XODIM, e[0], "oplist:show:p:0")
    e = ekran(XODIM)
    j = await bos(XODIM, XODIM, e[0], f"oplist:resolve:{yangi_yoq}:p:0")
    e = ekran(XODIM)
    tekshir("ro‘yxatdan «Hal qilindi» bosildi: murojaat yopildi",
            bron(yangi_yoq)["opening_resolved_at"] == "2026-12-23 14:10:00", str(j))
    tekshir("ro‘yxat yangilandi: murojaat qolmadi", "Hal qilinmagan murojaat yo‘q." in e[1], e[1][:150])
    tekshir("talabaga xabar bordi", oxirgi(TALABA, "Muammo hal qilindi") is not None)

    j = await bos(TALABA, TALABA, 1, "staff:opening")
    tekshir("talaba nazorat ro‘yxatini ocha olmaydi", j[1] is True, str(j))
    j = await bos(TALABA, TALABA, 1, "oplist:show:p:0")
    tekshir("talaba ro‘yxat sahifalarini ham ocha olmaydi", j[1] is True, str(j))

    await yoz(ADMIN, "/admin")
    await bos(ADMIN, ADMIN, ekran(ADMIN)[0], "admin:opening")
    e = ekran(ADMIN)
    tekshir("administrator ham shu ro‘yxatni ko‘radi", "Ochish nazorati" in e[1])

    print("\n=== R · Talaba tugash vaqtida «Bronlarim» ni ochsa ===")
    Soat.qoy("2026-12-24 13:00:00")
    r = tez_bron(TALABA, "204", "13:30")
    Soat.qoy("2026-12-24 13:30:05"); await tik()
    Soat.qoy("2026-12-24 14:50:05")
    await yoz(TALABA, "/my")
    m = ekran(TALABA)
    tekshir("«Bronlarim»da tugagan bron «Yakunlangan» ko‘rinadi", "🏁 Yakunlangan" in m[1])
    oldin = nechta(XODIM, "Bron tugadi")
    await tik()
    tekshir("xodimga «xonani qabul qilib, qulflang» eslatmasi baribir bordi",
            nechta(XODIM, "Bron tugadi") == oldin + 1)
    tekshir("bron holati bazada ham yakunlandi", bron(r)["status"] == "completed")

    print("\n=== J · Mas’ul xodim botni bloklagan ===")
    Soat.qoy("2026-12-24 15:00:00")
    jb = tez_bron(TALABA, "205", "15:30")
    sessiya.bloklagan.add(XODIM)
    oldin = len(sessiya.urinishlar)
    for v in ("2026-12-24 15:30:05", "2026-12-24 15:30:35", "2026-12-24 16:50:05", "2026-12-24 16:50:35"):
        Soat.qoy(v); await tik()
    q = bron(jb)
    urinish = len(sessiya.urinishlar) - oldin
    tekshir("eslatmalar administratorga yo‘naltirildi",
            oxirgi(ADMIN, f"Vaqt eslatmasi · #{jb}") is not None and nechta(ADMIN, "Bron tugadi") >= 1)
    tekshir("bloklagan xodimga har eslatma uchun bir martadan urinildi", urinish == 2, f"{urinish} marta")
    tekshir("bron tugagach holati «completed»", q["status"] == "completed", q["status"])
    sessiya.bloklagan.discard(XODIM)

    print("\n=== L · Xodim so‘rovga umuman javob bermasa ===")
    Soat.qoy("2026-12-25 09:30:00")
    lb = await bron_qil(TALABA, "206", "10:30")
    tekshir("kutilayotganlar ro‘yxatida bor", any(x["id"] == lb for x in database.get_pending_bookings()))
    Soat.qoy("2026-12-25 10:29:55"); await tik()
    tekshir("boshlanishigacha «Kutilmoqda»", bron(lb)["status"] == "pending")
    Soat.qoy("2026-12-25 10:30:05"); await tik()
    q = bron(lb)
    x = oxirgi(TALABA, f"Bron so‘rovi yopildi · #{lb}")
    tekshir("boshlanish vaqti o‘tgach so‘rov yopildi (expired)", q["status"] == "expired", q["status"])
    tekshir("talabaga bu haqda xabar bordi", x is not None)
    tekshir("kutilayotganlar ro‘yxatidan chiqdi", all(y["id"] != lb for y in database.get_pending_bookings()))
    Soat.qoy("2026-12-25 10:35:05"); await tik()
    tekshir("tasdiqlanmagan bron uchun fikr so‘ralmaydi", bron(lb)["feedback_sent_at"] is None)
    await yoz(TALABA, "/my")
    tekshir("«Bronlarim»da «Muddati o‘tdi» ko‘rinadi", "⌛ Muddati o‘tdi" in ekran(TALABA)[1])
    j = await bos(XODIM, XODIM, oxirgi(XODIM, f"#{lb}")[0], f"decision:approve:{lb}")
    tekshir("yopilgan so‘rovni keyin tasdiqlab bo‘lmaydi", bron(lb)["status"] == "expired" and j[1] is True, str(j))

    print("\n=== E · Administrator ham, xodim ham yo‘q ===")
    main.ADMIN_IDS = set()
    with database.transaction() as tx:
        tx.run("DELETE FROM staff")
        tx.run("UPDATE users SET role = 'student'")
    Soat.qoy("2026-12-26 09:00:00")
    eb = await bron_qil(TALABA, "207", "10:30")
    chek = ekran(TALABA)
    tekshir("chekda mas’ulga xabar yetmagani aytiladi", "Mas’ulga xabar yetkazilmadi" in chek[1])
    await yoz(TALABA, "/admin")
    tekshir("/admin begonaga ochilmaydi", "Ruxsat yo‘q" in ekran(TALABA)[1])
    await yoz(TALABA, "/id")
    tekshir("/id foydalanuvchining Telegram ID sini ko‘rsatadi", f"<code>{TALABA}</code>" in ekran(TALABA)[1])
    Soat.qoy("2026-12-26 10:31:00"); await tik()
    tekshir("so‘rov osilib qolmaydi: yopiladi va talaba xabardor qilinadi",
            bron(eb)["status"] == "expired" and oxirgi(TALABA, f"Bron so‘rovi yopildi · #{eb}") is not None)

    print("\n=== T · Vaqt zonasi ===")
    toshkent = datetime.now(timezone(timedelta(hours=5))).replace(tzinfo=None)  # Toshkent = UTC+5
    tekshir("bot vaqti — Toshkent vaqti", abs((haqiqiy_now() - toshkent).total_seconds()) < 2)
    if hasattr(time, "tzset"):  # Windows’da server vaqt zonasini jarayon ichida almashtirib bo‘lmaydi
        eski = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        time.tzset()
        farq = abs((haqiqiy_now() - datetime.now(timezone(timedelta(hours=5))).replace(tzinfo=None)).total_seconds())
        server_farqi = abs((haqiqiy_now() - datetime.now()).total_seconds())
        if eski is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = eski
        time.tzset()
        tekshir("server UTC da tursa ham bot Toshkent vaqti bilan ishlaydi",
                farq < 2 and abs(server_farqi - 5 * 3600) < 2, f"farq={farq}, serverdan={server_farqi}")

    print("\n=== S · Xodimlar guruhi (STAFF_CHAT_ID) ===")
    GURUH = -1001234567890
    main.ADMIN_IDS = {ADMIN}
    main.STAFF_CHAT_ID = GURUH
    with database.transaction() as tx:
        tx.run("UPDATE users SET role = 'admin' WHERE telegram_id = %s", (ADMIN,))
    Soat.qoy("2026-12-28 09:00:00")
    sb = await bron_qil(TALABA, "305", "10:30")
    x = oxirgi(GURUH, f"#{sb}")
    tekshir("xodim biriktirilmagan xona so‘rovi guruhga bordi", x is not None)
    j = await bos(TALABA2, GURUH, x[0], f"decision:approve:{sb}")
    tekshir("guruhdagi begona odam tasdiqlay olmaydi", bron(sb)["status"] == "pending" and j[1] is True, str(j))
    await bos(ADMIN, GURUH, x[0], f"decision:approve:{sb}")
    tekshir("guruhda administrator tasdiqladi", bron(sb)["status"] == "approved")
    Soat.qoy("2026-12-28 10:30:05"); await tik()
    tekshir("ochish eslatmasi guruhga bordi", oxirgi(GURUH, f"Vaqt eslatmasi · #{sb}") is not None)
    Soat.qoy("2026-12-28 10:35:05"); await tik()
    f = oxirgi(TALABA, f"305-xona</b> {SAVOL}")
    await bos(TALABA, TALABA, f[0], f"openfb:no:{sb}")
    tekshir("«Yo‘q» ogohlantirishi guruhga ham, administratorga ham bordi",
            oxirgi(GURUH, "xona ochilmadi") is not None and oxirgi(ADMIN, "xona ochilmadi") is not None)
    main.STAFF_CHAT_ID = None

    print("\n=== Ishga tushish va to‘xtash ===")
    asl_bot, asl_token, asl_polling = main.Bot, main.BOT_TOKEN, main.dp.start_polling
    holat = {}

    async def soxta_polling(b, **k):
        holat["rejalashtiruvchi"] = any("_booking_scheduler" in repr(t) for t in asyncio.all_tasks())
        await asyncio.sleep(0.05)

    main.Bot = lambda **k: bot
    main.BOT_TOKEN = "42:SINOV"
    main.dp.start_polling = soxta_polling
    try:
        await main.main()
        holat["ok"] = True
    finally:
        main.Bot, main.BOT_TOKEN, main.dp.start_polling = asl_bot, asl_token, asl_polling
    tekshir("main(): baza tayyorlanadi, rejalashtiruvchi ishga tushadi va to‘g‘ri to‘xtaydi",
            holat.get("ok") and holat.get("rejalashtiruvchi")
            and not any("_booking_scheduler" in repr(t) for t in asyncio.all_tasks()))
    tekshir("to‘xtagandan keyin baza ulanishi qayta tiklanadi", database.get_user(TALABA) is not None)


# ---------------------------------------------------------------------------
async def s4_boshqa_bolimlar():
    """11-bo‘limdan tashqari oqimlar: ko‘chirishda hech narsa sinmaganini tekshiradi."""
    main.ADMIN_IDS = {ADMIN}
    sessiya.bloklagan.clear()
    Soat.qoy("2026-12-21 08:00:00")

    print("\n=== Ro‘yxatdan o‘tish ===")
    await yoz(TALABA, "/start")
    tekshir("yangi foydalanuvchidan ism so‘raladi", "1/3" in ekran(TALABA)[1])
    await yoz(TALABA, "Ali"); await yoz(TALABA, "Valiyev"); await yoz(TALABA, "25-408")
    u = database.get_user(TALABA)
    tekshir("foydalanuvchi saqlandi", u and u["full_name"] == "Ali Valiyev" and u["group_name"] == "25-408"
            and u["role"] == "student" and u["created_at"] == "2026-12-21 08:00:00", str(dict(u) if u else None))
    await yoz(TALABA, "/start")
    start_screen = ekran(TALABA)
    home_callbacks = {button[1] for button in start_screen[2]}
    tekshir(
        "qayta /start — PDPUniRoom menyusi",
        "PDPUniRoom" in start_screen[1]
        and {"menu:rooms", "menu:schedule", "menu:book", "menu:my", "menu:help"}
        <= home_callbacks,
        str(home_callbacks),
    )
    await bos(TALABA, TALABA, start_screen[0], "menu:schedule")
    schedule_screen = ekran(TALABA)
    tekshir(
        "Dars jadvali menyusi xonalar bandligiga olib boradi",
        "Dars jadvali" in schedule_screen[1]
        and any(button[1] == "menu:rooms" for button in schedule_screen[2]),
    )
    await bos(TALABA, TALABA, schedule_screen[0], "menu:help")
    help_screen = ekran(TALABA)
    tekshir(
        "Menyu yordamida buyruqlar ko‘rsatiladi",
        all(command in help_screen[1] for command in ("/rooms", "/schedule", "/booking", "/mybookings")),
    )
    await yoz(TALABA, "/schedule")
    tekshir("/schedule buyrug‘i ishlaydi", "Dars jadvali" in ekran(TALABA)[1])
    await yoz(TALABA, "/booking")
    tekshir("/booking amaldagi bron oqimini boshlaydi", "Xona raqamini" in ekran(TALABA)[1])
    await yoz(TALABA, "/cancel")
    await yoz(TALABA, "/mybookings")
    tekshir("/mybookings mavjud bronlar bo‘limini ochadi", "Bronlarim" in ekran(TALABA)[1])
    await yoz(TALABA, "/start")
    for tid, ism in ((XODIM, "Sardor"), (ADMIN, "Bosh")):
        await yoz(tid, "/start"); await yoz(tid, ism); await yoz(tid, "Xodimov"); await yoz(tid, "x")

    print("\n=== Administrator: xona, jadval, xodim ===")
    await yoz(ADMIN, "/admin")
    panel = ekran(ADMIN)
    tekshir("administrator paneli ochildi", any(t[1] == "admin:stats" for t in panel[2]))
    await bos(ADMIN, ADMIN, panel[0], "admin:stats")
    tekshir("bo‘sh bazada statistika xatosiz chiqadi", "Jami ochish so‘rovlari" in ekran(ADMIN)[1])
    await bos(ADMIN, ADMIN, panel[0], "admin:opening")
    tekshir("bo‘sh bazada ochish nazorati xatosiz chiqadi", "Hal qilinmagan murojaat yo‘q." in ekran(ADMIN)[1])
    for xona, tur in (("204", "auditoriya"), ("301", "laboratoriya")):
        await bos(ADMIN, ADMIN, panel[0], "admin:addroom")
        for qiymat in ("A-bino", xona[0], xona, tur, "30"):
            await yoz(ADMIN, qiymat)
        tekshir(f"{xona}-xona qo‘shildi", "Xona qo‘shildi" in ekran(ADMIN)[1], ekran(ADMIN)[1])
    await bos(ADMIN, ADMIN, panel[0], "admin:addroom")
    for qiymat in ("A-bino", "2", "204", "auditoriya", "30"):
        await yoz(ADMIN, qiymat)
    tekshir("takror xona raqami rad etiladi", "allaqachon bor" in ekran(ADMIN)[1])
    await bos(ADMIN, ADMIN, panel[0], "admin:schedule")
    await yoz(ADMIN, "204|0|09:00|10:20|Algoritmlar")
    tekshir("dars jadvali qo‘shildi", "Jadval qo‘shildi" in ekran(ADMIN)[1], ekran(ADMIN)[1])
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:schedule")
    await yoz(ADMIN, "204|0|10:00|11:00|Fizika")
    tekshir("ustma-ust dars rad etiladi", "allaqachon mavjud" in ekran(ADMIN)[1])
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:assign")
    tekshir("xodim biriktirish oynasida binolar ro‘yxati", "A-bino" in ekran(ADMIN)[1])
    await yoz(ADMIN, f"{XODIM}|1|2")
    tekshir("xodim biriktirildi", "Xodim biriktirildi" in ekran(ADMIN)[1] and database.get_user(XODIM)["role"] == "staff")
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:assign")
    await yoz(ADMIN, f"{XODIM}|1|*")
    tekshir("butun binoga biriktirish ham ishlaydi", "Xodim biriktirildi" in ekran(ADMIN)[1])

    print("\n=== Xonalarni ko‘rish ===")
    await yoz(TALABA, "/rooms")
    e = ekran(TALABA)
    tekshir("xona turlari chiqdi", {t[1] for t in e[2]} >= {"viewtype:auditoriya", "viewtype:laboratoriya"}, str(e[2]))
    await bos(TALABA, TALABA, e[0], "viewtype:auditoriya")
    sana = [t[1] for t in ekran(TALABA)[2] if t[1].startswith("viewdate:")]
    tekshir("bugun/ertaga universitet vaqti bo‘yicha", sana and sana[0].endswith("2026-12-21") and sana[1].endswith("2026-12-22"), str(sana))
    await bos(TALABA, TALABA, e[0], sana[0])
    await bos(TALABA, TALABA, e[0], "viewbuilding:auditoriya:2026-12-21:1")
    await bos(TALABA, TALABA, e[0], [t[1] for t in ekran(TALABA)[2] if t[1].startswith("viewfloor:")][0])
    k = ekran(TALABA)[1]
    tekshir("204-xona kartasi: 09:00 da dars, 10:30 bo‘sh",
            "204-xona" in k and "<b>09:00</b> 🔵 Dars bo‘lyapti" in k and "<b>10:30</b> 🟢 Bo‘sh" in k, k[:400])

    print("\n=== Bron: to‘qnashuvlar ===")
    b1 = await bron_qil(TALABA, "204", "09:30")
    tekshir("dars vaqtiga bron qilib bo‘lmaydi", "dars jadvalida" in ekran(TALABA)[1], ekran(TALABA)[1])
    await yoz(TALABA, "10:30")
    b1 = oxirgi_bron()
    tekshir("bo‘sh vaqtga bron saqlandi", b1 and bron(b1)["start_time"] == "10:30" and "Bron so‘rovi" in ekran(TALABA)[1])
    await bron_qil(TALABA, "204", "11:00")
    tekshir("ustma-ust bron rad etiladi", "boshqa bron mavjud" in ekran(TALABA)[1], ekran(TALABA)[1])
    await yoz(TALABA, "/cancel")
    await bron_qil(TALABA, "999", "12:00")
    tekshir("yo‘q xona — tushunarli xabar", "Xona topilmadi" in ekran(TALABA)[1])
    await yoz(TALABA, "/cancel")
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:pending")
    e = ekran(ADMIN)
    tekshir("kutilayotgan bronlar ro‘yxati", f"Bron · #{b1}" in e[1] and any(t[1] == f"decision:reject:{b1}" for t in e[2]))
    await bos(ADMIN, ADMIN, e[0], f"decision:reject:{b1}")
    tekshir("rad etish: holat va sabab saqlandi", bron(b1)["status"] == "rejected" and bron(b1)["rejection_reason"])
    tekshir("talabaga rad etilgani xabari", oxirgi(TALABA, "Bron rad etildi") is not None)
    await yoz(TALABA, "/my")
    tekshir("«Bronlarim»da rad etilgan bron va sababi", "❌ Rad etilgan" in ekran(TALABA)[1] and "Sabab" in ekran(TALABA)[1])

    print("\n=== Xodim paneli, bloklash, fikr-mulohaza ===")
    await yoz(XODIM, "/staff")
    e = ekran(XODIM)
    tekshir("xodim panelida o‘z xonasi", any(t[1] == "stafftoggle:1" for t in e[2]), str(e[2]))
    await bos(XODIM, XODIM, e[0], "stafftoggle:1")
    await yoz(TALABA, "/book"); await yoz(TALABA, "204")
    tekshir("bloklangan xonaga bron qilib bo‘lmaydi", "yopiq" in ekran(TALABA)[1], ekran(TALABA)[1])
    await yoz(TALABA, "/cancel")
    await bos(XODIM, XODIM, e[0], "stafftoggle:1")
    j = await bos(XODIM, XODIM, e[0], "stafftoggle:2")
    tekshir("xodim butun binoga biriktirilgani uchun 301 ni ham boshqaradi", j[1] is not True, str(j))
    j = await bos(TALABA, TALABA, e[0], "stafftoggle:1")
    tekshir("talaba xonani bloklay olmaydi", j[1] is True, str(j))
    await bos(XODIM, XODIM, e[0], "staffschedule:1")
    tekshir("xona dars jadvali ko‘rinadi", "Dushanba" in ekran(XODIM)[1] and "Algoritmlar" in ekran(XODIM)[1])
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:block")
    await yoz(ADMIN, "301")
    with database.transaction(write=False) as tx:
        holat = tx.one("SELECT is_blocked FROM rooms WHERE room_number = '301'")["is_blocked"]
    tekshir("administrator xona holatini o‘zgartiradi (xodim bloklagan 301 ochildi)",
            "🟢 Foydalanish mumkin" in ekran(ADMIN)[1] and holat == 0, ekran(ADMIN)[1])

    await bos(TALABA, TALABA, ekran(TALABA)[0], "menu:feedback")
    await yoz(TALABA, "Proyektor ishlamayapti")
    tekshir("fikr-mulohaza qabul qilindi", "Rahmat" in ekran(TALABA)[1])
    await yoz(ADMIN, "/admin"); panel = ekran(ADMIN)
    await bos(ADMIN, ADMIN, panel[0], "admin:feedbacks")
    tekshir("administrator fikrni ko‘radi", "Proyektor ishlamayapti" in ekran(ADMIN)[1] and "2026-12-21 08:00:00" in ekran(ADMIN)[1])
    await yoz(TALABA, "/help")
    tekshir("/help ishlaydi", "/id" in ekran(TALABA)[1])


# ---------------------------------------------------------------------------
ESKI_SXEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER UNIQUE NOT NULL,
    full_name TEXT, role TEXT NOT NULL DEFAULT 'student',
    created_at TEXT NOT NULL DEFAULT (datetime('now')), first_name TEXT, last_name TEXT, group_name TEXT);
CREATE TABLE buildings (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL);
CREATE TABLE floors (id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL, floor_number INTEGER NOT NULL);
CREATE TABLE rooms (id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL, floor_id INTEGER NOT NULL,
    name TEXT NOT NULL, room_type TEXT NOT NULL, capacity INTEGER NOT NULL DEFAULT 20,
    is_blocked INTEGER NOT NULL DEFAULT 0, room_number TEXT);
CREATE TABLE staff (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, building_id INTEGER NOT NULL, floor_id INTEGER);
CREATE TABLE class_schedule (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, day_of_week INTEGER NOT NULL,
    start_time TEXT NOT NULL, end_time TEXT NOT NULL, subject_title TEXT);
CREATE TABLE bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, user_id INTEGER NOT NULL, staff_id INTEGER,
    booking_date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT (datetime('now')), open_notified_at TEXT, close_notified_at TEXT, rejection_reason TEXT,
    opening_feedback TEXT, feedback_sent_at TEXT, feedback_answered_at TEXT, opening_confirmed_at TEXT,
    opening_delay_minutes INTEGER, feedback_claimed_at TEXT);
CREATE TABLE feedbacks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, feedback_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new', created_at TEXT NOT NULL DEFAULT (datetime('now')));
"""


async def s5_eski_bazadan_kochirish():
    """Eski bot bazasi (uniroom.db, `bookings` jadvali) yangi bazaga avtomatik ko‘chadi."""
    import sqlite3
    import tempfile
    from pathlib import Path

    eski = Path(tempfile.mkdtemp(prefix="uniroom-eski-")) / "uniroom.db"
    conn = sqlite3.connect(eski)
    conn.executescript(ESKI_SXEMA)
    conn.executescript("""
        INSERT INTO users (telegram_id, full_name, role, created_at, first_name, last_name, group_name)
            VALUES (111, 'Ali Valiyev', 'student', '2026-12-01 05:00:00', 'Ali', 'Valiyev', 'SE-21'),
                   (222, 'Sardor Xodimov', 'staff', '2026-12-01 05:10:00', 'Sardor', 'Xodimov', 'x');
        INSERT INTO buildings (name) VALUES ('A-bino');
        INSERT INTO floors (building_id, floor_number) VALUES (1, 1), (1, 2);
        INSERT INTO rooms (building_id, floor_id, name, room_type, capacity, is_blocked, room_number)
            VALUES (1, 1, 'Auditoriya 101', 'auditoriya', 30, 0, NULL),
                   (1, 2, '204', 'auditoriya', 25, 1, '204');
        INSERT INTO staff (user_id, building_id, floor_id) VALUES (2, 1, 2);
        INSERT INTO class_schedule (room_id, day_of_week, start_time, end_time, subject_title)
            VALUES (2, 0, '09:00', '10:20', 'Algoritmlar');
        INSERT INTO bookings (room_id, user_id, staff_id, booking_date, start_time, end_time, status, created_at,
                              opening_feedback, feedback_sent_at, feedback_answered_at, opening_confirmed_at, opening_delay_minutes)
            VALUES (2, 1, 1, '2026-12-10', '13:30', '14:50', 'completed', '2026-12-10 07:00:00',
                    'YES', '2026-12-10T13:35:00', '2026-12-10T13:36:10', '2026-12-10T13:31:00', 1);
        INSERT INTO feedbacks (user_id, feedback_text) VALUES (1, 'Rahmat');
    """)
    conn.commit(); conn.close()

    Soat.qoy("2026-12-21 09:00:00")
    tekshir("yangi baza bo‘sh", database.is_empty())
    main._import_old_database_if_empty(eski)
    tekshir("ko‘chirishdan keyin baza bo‘sh emas", not database.is_empty())
    u = database.get_user(111)
    tekshir("foydalanuvchi ko‘chdi; UTC vaqti Toshkent vaqtiga o‘girildi",
            u and u["full_name"] == "Ali Valiyev" and u["created_at"] == "2026-12-01 10:00:00", str(dict(u) if u else None))
    tekshir("xodim roli saqlandi", database.get_user(222)["role"] == "staff")
    r101, r204 = database.get_room_by_number("101"), database.get_room_by_number("204")
    tekshir("xona raqami nomdan tiklandi («Auditoriya 101» -> 101)", r101 is not None and r101["name"] == "Auditoriya 101")
    tekshir("bloklangan xona holati saqlandi", r204 is not None and r204["is_blocked"] == 1)
    tekshir("dars jadvali ko‘chdi", [dict(x) for x in database.get_room_schedule(r204["id"])]
            == [{"day_of_week": 0, "start_time": "09:00", "end_time": "10:20", "subject_title": "Algoritmlar"}])
    q = bron(1)
    tekshir("eski bron `reservations` ga ko‘chdi, vaqtlar yangi shaklda",
            q.get("status") == "completed" and q["feedback_sent_at"] == "2026-12-10 13:35:00"
            and q["opening_confirmed_at"] == "2026-12-10 13:31:00" and q["opening_delay_minutes"] == 1
            and q["created_at"] == "2026-12-10 12:00:00", str(q))
    with database.transaction(write=False) as tx:
        javoblar = tx.all("SELECT reservation_id, answer, answered_at FROM opening_feedback")
    tekshir("eski javob opening_feedback jadvaliga ham yozildi",
            [dict(x) for x in javoblar] == [{"reservation_id": 1, "answer": "YES", "answered_at": "2026-12-10 13:36:10"}], str(javoblar))
    st = database.get_admin_statistics()
    tekshir("statistika ko‘chirilgan ma’lumotni sanaydi",
            st["opening_feedback"]["yes"] == 1 and st["staff_opening_stats"][0]["staff_name"] == "Sardor Xodimov")
    main._import_old_database_if_empty(eski)
    with database.transaction(write=False) as tx:
        n = tx.one("SELECT COUNT(*) AS n FROM rooms")["n"]
    tekshir("ikkinchi marta ishga tushganda takror ko‘chirmaydi", n == 2)
    database.register_user(555, "Yangi", "Talaba", "g")
    yangi_xona = database.add_room("A-bino", 2, "205", "auditoriya", 30)
    tekshir("ko‘chirishdan keyin yangi yozuvlar to‘g‘ri raqam oladi", yangi_xona == 3 and database.get_user(555)["id"] == 3)
    main.ADMIN_IDS = {ADMIN}
    Soat.qoy("2026-12-21 13:00:00")
    b = tez_bron(111, "205", "13:30", tasdiqlovchi=222)
    Soat.qoy("2026-12-21 13:35:00"); await tik()
    tekshir("ko‘chirilgan bazada bot odatdagidek ishlaydi (savol yuborildi)",
            b == 2 and oxirgi(111, SAVOL) is not None)
    eski.unlink()
    main._import_old_database_if_empty(eski)
    tekshir("eski fayl bo‘lmasa xatosiz o‘tib ketadi", True)


# ---------------------------------------------------------------------------
async def s6_qoshimcha_tuzatishlar():
    """Dialogdagi buyruqlar, ikki bron, ertangi kun, bekor qilish, javob muddati, eslatmalar."""
    main.ADMIN_IDS = {ADMIN}
    sessiya.bloklagan.clear()

    print("\n=== Dialog ichida buyruq yozilsa ===")
    Soat.qoy("2026-12-21 08:00:00")
    await yoz(TALABA, "/start")
    await yoz(TALABA, "/help")
    tekshir("ro‘yxatdan o‘tayotganda /help — yordam, ism emas", "Yordam" in ekran(TALABA)[1], ekran(TALABA)[1][:80])
    await yoz(TALABA, "Ali"); await yoz(TALABA, "Valiyev"); await yoz(TALABA, "SE-21")
    u = database.get_user(TALABA)
    tekshir("ism to‘g‘ri saqlandi", u is not None and u["first_name"] == "Ali" and u["full_name"] == "Ali Valiyev", str(dict(u) if u else None))
    for tid, ism in ((TALABA2, "Laylo"), (XODIM, "Sardor"), (ADMIN, "Bosh")):
        database.register_user(tid, ism, "Familiya", "g")
    for xona in ("204", "205", "206"):
        database.add_room("A-bino", 2, xona, "auditoriya", 30)
    database.assign_staff(XODIM, 1, 2)
    await yoz(TALABA, "/book")
    await yoz(TALABA, "/my")
    tekshir("bron paytida /my — «Bronlarim», xona raqami emas", "Bronlarim" in ekran(TALABA)[1], ekran(TALABA)[1][:80])
    await yoz(TALABA, "204")
    tekshir("/my dan keyin bron dialogi yopilgan (204 javobsiz qoladi)", "Bronlarim" in ekran(TALABA)[1])
    await yoz(ADMIN, "/admin")
    await bos(ADMIN, ADMIN, ekran(ADMIN)[0], "admin:addroom")
    await yoz(ADMIN, "/cancel")
    tekshir("admin formasida /cancel — bekor qiladi, bino nomi emas", "Amal bekor qilindi" in ekran(ADMIN)[1], ekran(ADMIN)[1][:80])

    print("\n=== Bir talaba bir vaqtga ikki xona ===")
    b1 = await bron_qil(TALABA, "204", "13:30")
    tekshir("birinchi bron saqlandi", b1 and bron(b1)["start_time"] == "13:30")
    await bron_qil(TALABA, "205", "14:00")
    tekshir("ustma-ust vaqtga ikkinchi xona rad etiladi",
            oxirgi_bron() == b1 and "Sizda bu vaqtda boshqa bron bor" in ekran(TALABA)[1] and "204-xona" in ekran(TALABA)[1], ekran(TALABA)[1])
    await yoz(TALABA, "15:30")
    b2 = oxirgi_bron()
    tekshir("boshqa vaqtga bron qilish mumkin", b2 != b1 and bron(b2)["start_time"] == "15:30")
    b3 = await bron_qil(TALABA2, "205", "13:30")
    tekshir("boshqa talaba o‘sha vaqtga boshqa xonani oladi", b3 not in (b1, b2) and bron(b3)["status"] == "pending")

    print("\n=== Ertangi kunga bron ===")
    await yoz(TALABA2, "/book"); await yoz(TALABA2, "206")
    e = ekran(TALABA2)
    tekshir("xonadan keyin kun so‘raladi: bugun / ertaga",
            [t[1] for t in e[2] if t[1].startswith("bookdate:")] == ["bookdate:2026-12-21", "bookdate:2026-12-22"], str(e[2]))
    await yoz(TALABA2, "ertaga")
    tekshir("matn yozilsa kun qayta so‘raladi", "tugmalardan tanlang" in ekran(TALABA2)[1])
    j = await bos(TALABA2, TALABA2, ekran(TALABA2)[0], "bookdate:2026-12-30")
    tekshir("ro‘yxatda yo‘q sana qabul qilinmaydi", j[1] is True, str(j))
    await bos(TALABA2, TALABA2, ekran(TALABA2)[0], "bookdate:2026-12-22")
    tekshir("vaqt so‘rovida tanlangan sana ko‘rinadi", "2026-12-22" in ekran(TALABA2)[1])
    await yoz(TALABA2, "09:00")
    be = oxirgi_bron()
    tekshir("bron ertangi sanaga saqlandi", bron(be)["booking_date"] == "2026-12-22" and bron(be)["start_time"] == "09:00")
    await tasdiqla(XODIM, be)
    j = await bos(TALABA, TALABA, ekran(TALABA)[0], "bookdate:2026-12-21")
    tekshir("dialogdan tashqarida bosilgan eski sana tugmasi ishlamaydi", j[1] is True, str(j))
    Soat.qoy("2026-12-21 09:05:00"); await tik()
    tekshir("ertangi bron uchun bugun savol yuborilmaydi", bron(be)["feedback_sent_at"] is None)
    Soat.qoy("2026-12-22 09:05:00"); await tik()
    tekshir("ertasi kuni boshlanishdan 5 daqiqa o‘tgach savol keladi",
            bron(be)["feedback_sent_at"] == "2026-12-22 09:05:00" and oxirgi(TALABA2, f"206-xona</b> {SAVOL}") is not None)

    print("\n=== Talaba bronni bekor qiladi ===")
    Soat.qoy("2026-12-22 10:00:00")
    bc = await bron_qil(TALABA, "204", "13:30")
    await yoz(TALABA, "/my")
    e = ekran(TALABA)
    tekshir("«Bronlarim»da boshlanmagan bron uchun «Bekor qilish» tugmasi", any(t[1] == f"mycancel:{bc}" for t in e[2]), str(e[2]))
    tekshir("o‘tgan bronlar uchun tugma yo‘q", not any(t[1] in (f"mycancel:{b1}", f"mycancel:{b2}") for t in e[2]))
    j = await bos(TALABA2, TALABA2, 1, f"mycancel:{bc}")
    tekshir("boshqa talaba birovning bronini bekor qila olmaydi", bron(bc)["status"] == "pending" and j[1] is True, str(j))
    oldin = nechta(XODIM, "Bron bekor qilindi")
    await bos(TALABA, TALABA, e[0], f"mycancel:{bc}")
    q = bron(bc)
    tekshir("bron bekor qilindi", q["status"] == "cancelled" and q["rejection_reason"] == database.CANCELLED_REASON, str(q["status"]))
    tekshir("ro‘yxat yangilandi: «Bekor qilingan»", "🚫 Bekor qilingan" in ekran(TALABA)[1])
    tekshir("mas’ul xodim xabardor qilindi", nechta(XODIM, "Bron bekor qilindi") == oldin + 1)
    bd = await bron_qil(TALABA2, "204", "13:30")
    tekshir("bo‘shagan vaqtni boshqa talaba oladi", bd != bc and bron(bd)["status"] == "pending")
    j = await bos(XODIM, XODIM, oxirgi(XODIM, f"Bron so‘rovi · #{bc}")[0], f"decision:approve:{bc}")
    tekshir("bekor qilingan bronni xodim tasdiqlay olmaydi", bron(bc)["status"] == "cancelled" and j[1] is True, str(j))
    await tasdiqla(XODIM, bd)
    Soat.qoy("2026-12-22 13:20:00")
    await yoz(TALABA2, "/my")
    await bos(TALABA2, TALABA2, ekran(TALABA2)[0], f"mycancel:{bd}")
    tekshir("tasdiqlangan bronni ham boshlanishidan oldin bekor qilish mumkin", bron(bd)["status"] == "cancelled")
    Soat.qoy("2026-12-22 13:30:05"); await tik()
    Soat.qoy("2026-12-22 13:35:05"); await tik()
    tekshir("bekor qilingan bron uchun eslatma ham, savol ham yuborilmaydi",
            bron(bd)["open_notified_at"] is None and bron(bd)["feedback_sent_at"] is None)
    Soat.qoy("2026-12-22 14:00:00")
    bf = tez_bron(TALABA, "205", "14:30")
    Soat.qoy("2026-12-22 14:31:00")
    ok, xabar, _ = database.cancel_booking(bf, TALABA)
    tekshir("boshlangan bronni bekor qilib bo‘lmaydi", not ok and bron(bf)["status"] == "approved", xabar)
    st = database.get_admin_statistics()["bookings"]
    tekshir("statistikada bekor qilinganlar alohida", st["cancelled"] == 2, str(st))

    print("\n=== Javob berish muddati va kech «Yo‘q» ===")
    Soat.qoy("2026-12-22 14:35:05"); await tik()
    f = oxirgi(TALABA, f"205-xona</b> {SAVOL}")
    Soat.qoy("2026-12-22 16:10:00")      # bron 15:50 da tugagan, javob 24 soat ichida
    await bos(TALABA, TALABA, f[0], f"openfb:no:{bf}")
    ogoh = oxirgi(XODIM, "xona ochilmadi")
    tekshir("bron tugagach berilgan «Yo‘q» qabul qilinadi", bron(bf)["opening_feedback"] == "NO")
    tekshir("ogohlantirish «Zudlik bilan» emas, «Kechikkan murojaat»",
            bool(ogoh) and "Kechikkan murojaat" in ogoh[1] and "Zudlik bilan" not in ogoh[1], ogoh[1][:80] if ogoh else "")
    tekshir("unda faqat «Hal qilindi» tugmasi", bool(ogoh) and [t[1] for t in ogoh[2]] == [f"openresolve:{bf}"])
    await bos(XODIM, XODIM, ogoh[0], f"openresolve:{bf}")

    Soat.qoy("2026-12-23 09:00:00")
    bg = tez_bron(TALABA, "204", "10:30")
    bg2 = tez_bron(TALABA2, "205", "10:30")
    Soat.qoy("2026-12-23 10:35:00"); await tik()
    f = oxirgi(TALABA, f"204-xona</b> {SAVOL}")
    f2 = oxirgi(TALABA2, f"205-xona</b> {SAVOL}")
    Soat.qoy("2026-12-24 10:34:00")
    await bos(TALABA2, TALABA2, f2[0], f"openfb:yes:{bg2}")
    tekshir("23 soat 59 daqiqada hali javob berish mumkin", bron(bg2)["opening_feedback"] == "YES")
    Soat.qoy("2026-12-24 10:36:00")
    oldin = nechta(XODIM, "xona ochilmadi")
    j = await bos(TALABA, TALABA, f[0], f"openfb:no:{bg}")
    q = bron(bg)
    tekshir("24 soatdan keyin javob qabul qilinmaydi, so‘rov javobsiz qoladi",
            q["opening_feedback"] is None and j == ("Javob berish muddati o‘tgan.", True), str(j))
    t = oxirgi(TALABA, "", tur="tahrir")
    tekshir("muddati o‘tgan xabardan tugmalar olib tashlandi", t[0] == f[0] and t[2] == [] and "Muddat o‘tgan" in t[1])
    tekshir("kech bosilgan tugma xodimni bezovta qilmaydi", nechta(XODIM, "xona ochilmadi") == oldin)
    tekshir("javobsizlar ro‘yxatida qoladi", royxatda(bg, "unanswered"))

    print("\n=== Yopilmagan «Yo‘q» bo‘yicha takroriy eslatma ===")
    Soat.qoy("2026-12-25 13:00:00")
    bh = tez_bron(TALABA, "206", "13:30")
    Soat.qoy("2026-12-25 13:35:00"); await tik()
    f = oxirgi(TALABA, f"206-xona</b> {SAVOL}")
    Soat.qoy("2026-12-25 13:36:00")
    await bos(TALABA, TALABA, f[0], f"openfb:no:{bh}")
    tekshir("ogohlantirish vaqti yozildi", bron(bh)["problem_notified_at"] == "2026-12-25 13:36:00")
    eslatma = f"Eslatma · murojaat hali yopilmagan · #{bh}"
    Soat.qoy("2026-12-25 13:45:30"); await tik()
    tekshir("9 daqiqada hali eslatma yo‘q", nechta(XODIM, eslatma) == 0)
    Soat.qoy("2026-12-25 13:46:00"); await tik(); await tik()
    x = oxirgi(XODIM, eslatma)
    tekshir("10 daqiqadan keyin xodimga eslatma (bir marta)", nechta(XODIM, eslatma) == 1)
    tekshir("administratorga ham eslatma", nechta(ADMIN, eslatma) == 1)
    tekshir("eslatmada «Xonani ochdim» va «Hal qilindi» tugmalari",
            bool(x) and [t[1] for t in x[2]] == [f"openconfirm:{bh}", f"openresolve:{bh}"], str(x[2] if x else None))
    for v in ("2026-12-25 13:56:00", "2026-12-25 14:06:00", "2026-12-25 14:16:00", "2026-12-25 14:40:00"):
        Soat.qoy(v); await tik()
    tekshir("eslatmalar soni cheklangan: jami 3 ta", nechta(XODIM, eslatma) == 3 and bron(bh)["problem_reminders"] == 3,
            f"{nechta(XODIM, eslatma)} ta")
    tekshir("murojaat hamon nazoratda", royxatda(bh, "problems"))
    bi = tez_bron(TALABA2, "204", "15:30")
    Soat.qoy("2026-12-25 15:35:00"); await tik()
    f = oxirgi(TALABA2, f"204-xona</b> {SAVOL}")
    Soat.qoy("2026-12-25 15:36:00")
    await bos(TALABA2, TALABA2, f[0], f"openfb:no:{bi}")
    Soat.qoy("2026-12-25 15:40:00")
    await bos(XODIM, XODIM, oxirgi(XODIM, "xona ochilmadi")[0], f"openconfirm:{bi}")
    Soat.qoy("2026-12-25 15:50:00"); await tik()
    tekshir("yopilgan murojaat bo‘yicha eslatma yuborilmaydi",
            nechta(XODIM, f"Eslatma · murojaat hali yopilmagan · #{bi}") == 0)


async def s7_sxemani_yangilash():
    """Oldingi versiyada yaratilgan baza yangi sxemaga o‘zi keltiriladi."""
    tayyorla()
    Soat.qoy("2026-12-21 13:00:00")
    b = tez_bron(TALABA, "204", "13:30")
    Soat.qoy("2026-12-21 13:35:00"); await tik()
    database.answer_opening_feedback(b, TALABA, "YES")

    # Bazani oldingi versiya holatiga qaytaramiz: ikki ustunsiz, «cancelled» holatisiz.
    eski_holatlar = "'pending', 'approved', 'rejected', 'completed', 'expired'"
    if database.config.DB_ENGINE == "sqlite":
        import sqlite3
        conn = sqlite3.connect(database.config.SQLITE_PATH, isolation_level=None)
        yangi_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'reservations'").fetchone()[0]
        eski_sql = (yangi_sql.replace(", 'cancelled'", "")
                    .replace("    problem_notified_at TEXT,\n", "")
                    .replace("    problem_reminders INTEGER NOT NULL DEFAULT 0,\n", "")
                    .replace("CREATE TABLE reservations", "CREATE TABLE reservations_eski", 1))
        assert "cancelled" not in eski_sql and "problem_" not in eski_sql
        ustunlar = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(reservations)") if not r[1].startswith("problem_"))
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        conn.execute(eski_sql)
        conn.execute(f"INSERT INTO reservations_eski ({ustunlar}) SELECT {ustunlar} FROM reservations")
        conn.execute("DROP TABLE reservations")
        conn.execute("ALTER TABLE reservations_eski RENAME TO reservations")
        conn.execute("COMMIT")
        conn.close()
    else:
        with database.transaction() as tx:
            tx.run("ALTER TABLE reservations DROP COLUMN problem_notified_at, DROP COLUMN problem_reminders")
            tx.run(f"ALTER TABLE reservations MODIFY status ENUM({eski_holatlar}) NOT NULL DEFAULT 'pending'")

    def ustunlar_bor():
        with database.transaction(write=False) as tx:
            return {"problem_notified_at", "problem_reminders"} <= set(tx.one("SELECT * FROM reservations LIMIT 1"))

    tekshir("eski holat tiklandi: yangi ustunlar yo‘q", not ustunlar_bor())
    try:
        with database.transaction() as tx:
            tx.run("UPDATE reservations SET status = 'cancelled' WHERE id = %s", (b,))
        eski_rad = False
    except Exception:
        eski_rad = True
    tekshir("eski bazada «cancelled» holati qabul qilinmaydi", eski_rad)

    database.init_db()      # bot ishga tushganda aynan shu chaqiriladi
    tekshir("init_db dan keyin yangi ustunlar bor", ustunlar_bor())
    q = bron(b)
    tekshir("mavjud bron va uning javobi saqlanib qoldi",
            q["opening_feedback"] == "YES" and q["feedback_sent_at"] == "2026-12-21 13:35:00"
            and q["start_time"] == "13:30" and q["problem_reminders"] == 0, str(q))
    with database.transaction(write=False) as tx:
        javob = tx.one("SELECT reservation_id, answer FROM opening_feedback")
    tekshir("opening_feedback yozuvi bronga bog‘langan holda qoldi",
            javob is not None and (javob["reservation_id"], javob["answer"]) == (b, "YES"))
    Soat.qoy("2026-12-21 15:00:00")
    b2 = tez_bron(TALABA2, "205", "16:00")
    ok, xabar, _ = database.cancel_booking(b2, TALABA2)
    tekshir("yangilangan bazada bekor qilish ishlaydi", ok and bron(b2)["status"] == "cancelled", xabar)
    tekshir("yangi bron raqami davom etadi", b2 == b + 1)
    if database.config.DB_ENGINE == "sqlite":
        import sqlite3
        conn = sqlite3.connect(database.config.SQLITE_PATH)
        buzilgan = conn.execute("PRAGMA foreign_key_check").fetchall()
        indekslar = {r[1] for r in conn.execute("PRAGMA index_list(reservations)")}
        conn.close()
        tekshir("tashqi kalitlar butun", buzilgan == [], str(buzilgan))
        tekshir("indekslar qayta yaratildi", {"idx_reservations_room_date", "idx_reservations_feedback"} <= indekslar, str(indekslar))
    database.init_db()
    tekshir("init_db ni takror chaqirish zararsiz", bron(b)["opening_feedback"] == "YES" and bron(b2)["status"] == "cancelled")


SSENARIYLAR = (
    s1_asosiy_oqim, s2_chekka_holatlar, s3_royxat_va_eslatmalar, s4_boshqa_bolimlar,
    s5_eski_bazadan_kochirish, s6_qoshimcha_tuzatishlar, s7_sxemani_yangilash,
)
