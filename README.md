# PDPUniRoom · UniRoom

UniRoom is a Telegram-based room booking system for universities, enabling students
and staff to check room availability and reserve spaces easily.

Telegram bot: talaba xonani bron qiladi, mas’ul xodim tasdiqlaydi va ochadi,
boshlanishdan 5 daqiqa o‘tgach bot talabadan «xona o‘z vaqtida ochib berildimi?»
deb so‘raydi. Administrator xizmat sifati statistikasini ko‘radi.

Telegram menyulari telefon ekranida qulay bo‘lishi uchun bir ustunli tugmalar
va sahifalangan xona ro‘yxatlaridan foydalanadi.

Python 3.10+, aiogram 3, MySQL 8.

## Ishga tushirish

```
python -m venv venv
venv\Scripts\activate            (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env           (Linux/macOS: cp .env.example .env)
```

`.env` faylini to‘ldiring:

| O‘zgaruvchi | Nima |
|---|---|
| `BOT_TOKEN` | @BotFather bergan token |
| `ADMIN_IDS` | Administratorlarning Telegram ID lari, vergul bilan |
| `STAFF_CHAT_ID` | Ixtiyoriy: xodimlar guruhi ID si |
| `DB_ENGINE` | `mysql` (asosiy) yoki `sqlite` (serversiz sinab ko‘rish). Yozilmasa: `MYSQL_*` berilgan bo‘lsa MySQL, aks holda SQLite tanlanadi va bot bu haqda ogohlantiradi |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` | MySQL ulanishi |
| `TIMEZONE` | Universitet vaqt zonasi, sukut bo‘yicha `Asia/Tashkent` |

Keyin:

```
python main.py
```

Bot birinchi ishga tushganda bazani (`MYSQL_DATABASE`) va jadvallarni o‘zi
yaratadi. Qo‘lda yaratmoqchi bo‘lsangiz: `mysql -u root -p uniroom < schema_mysql.sql`.

MySQL hali o‘rnatilmagan bo‘lsa, botni `DB_ENGINE=sqlite` bilan sinab ko‘rish
mumkin — hamma narsa bir xil ishlaydi, ma’lumot `uniroom_v2.db` fayliga yoziladi.

### Doimiy ishlatish (Windows)

`python main.py` oynasi yopilsa, bot to‘xtaydi. Bot fonda ishlab turishi uchun
`bot-yoqish.bat` ni ikki marta bosing:

- bot oynasiz, fonda ishlaydi;
- to‘xtab qolsa (xato, internet uzilishi), o‘zi qayta ishga tushadi;
- Windows yonganda (tizimga kirilganda) o‘zi ishga tushadi;
- bot yozuvlari `bot.log` fayliga tushadi (hajmi cheklangan).

| Fayl | Vazifasi |
|---|---|
| `bot-yoqish.bat` | Fonda ishga tushiradi va avtomatik ishga tushishni yoqadi |
| `bot-holati.bat` | Ishlayaptimi, oxirgi yozuvlar |
| `bot-toxtatish.bat` | To‘xtatadi (keyingi yonishda yana o‘zi ishga tushadi) |
| `bot-avtoishni-ochirish.bat` | To‘xtatadi va avtomatik ishga tushishni o‘chiradi |

Kodni yoki `.env` ni o‘zgartirgach: `bot-toxtatish.bat`, keyin `bot-yoqish.bat`.
Bot shu kompyuterda faqat bitta nusxada ishlaydi: fonda ishlab turganida
`python main.py` ikkinchi nusxani ochmaydi.

Bot faqat kompyuter yoniq va internetga ulangan paytda ishlaydi. Kompyuter
o‘chiq yoki uyqu rejimida bo‘lsa ham ishlashi uchun botni serverga qo‘yish kerak.

### Serverga qo‘yish (kompyuter o‘chiq bo‘lsa ham ishlashi uchun)

Docker o‘rnatilgan istalgan Linux serverda (VPS) bot va MySQL birga ishga tushadi:

1. `UniRoom` papkasini serverga ko‘chiring.
2. `.env.example` dan `.env` nusxa oling va serverda to‘ldiring:
   ```
   BOT_TOKEN=BotFather-tokeni
   ADMIN_IDS=Telegram-ID
   MYSQL_PASSWORD=uzun-tasodifiy-ilova-paroli
   MYSQL_ROOT_PASSWORD=boshqa-uzun-tasodifiy-root-parol
   ```
   `MYSQL_PASSWORD` va `MYSQL_ROOT_PASSWORD` alohida, kuchli qiymat bo‘lsin.
   Root parol bot konteyneriga berilmaydi. `.env`ni Git’ga yoki Docker image’ga
   qo‘shmang; `.gitignore` va `.dockerignore` maxfiy fayllarni chiqarib tashlaydi.
3. Birinchi marta eski SQLite ma’lumotlarini ko‘chirish kerak bo‘lsa, serverda
   `legacy-import` papkasini yarating va eski `uniroom.db` faylini shu papkaga
   alohida, xavfsiz yo‘l bilan joylang. Baza fayli Git/Docker build context’iga
   kiritilmaydi; konteyner uni faqat o‘qish uchun ko‘radi. Kerak bo‘lmasa papkani
   bo‘sh qoldiring.
4. `docker compose up -d --build`

- Bot va MySQL 8 server qayta yonganda ham o‘zi ishga tushadi.
- `mysql-data` named volume MySQL ma’lumotlarini konteyner yangilanganda va server
  qayta ishga tushganda saqlaydi. `docker compose down -v` ni ishlatmang — u bazani
  ham o‘chiradi.
- Holat: `docker compose ps`; loglar: `docker compose logs --tail=100 -f bot`.
  Yangilash: kodni yangilab, `docker compose up -d --build` bajaring.
- Bot Telegram bilan faqat tashqariga polling ulanishi ochadi; serverda Telegram
  uchun kiruvchi port yoki webhook shart emas.

Docker’siz xostingda (Railway kabi): ishga tushirish buyrug‘i `python main.py`
(`Procfile` da yozilgan), sozlamalar — muhit o‘zgaruvchilari, baza — xostingning
MySQL xizmati. `BOT_TOKEN`, `ADMIN_IDS`, `TIMEZONE`, `MYSQL_HOST`, `MYSQL_PORT`,
`MYSQL_USER`, `MYSQL_PASSWORD` va `MYSQL_DATABASE` ni xostingning secret/env
sozlamalarida kiriting; `.env` faylini repo’ga yuklamang.

Bot bitta token bilan faqat bitta joyda ishlashi kerak. Serverga qo‘ygach,
kompyuterdagi nusxani `bot-avtoishni-ochirish.bat` bilan o‘chiring.

### Birinchi administrator va xodim

1. Botga `/id` yuboring — Telegram ID raqamingizni ko‘rsatadi.
2. Shu raqamni `.env` dagi `ADMIN_IDS` ga yozib, botni qayta ishga tushiring.
3. `/admin` → «Xodim»: `telegram_id|bino_id|qavat` ko‘rinishida mas’ul xodimni
   biriktiring (xodim avval botga `/start` yuborgan bo‘lishi kerak).

Administrator ham, xodim ham bo‘lmasa, bronlarni tasdiqlaydigan odam yo‘q —
so‘rovlar boshlanish vaqtida «muddati o‘tdi» bo‘lib yopiladi.

### Eski bazadan ko‘chirish

Oldingi versiya SQLite faylida (`uniroom.db`) ishlagan. Shu fayl bot papkasida
tursa va yangi baza bo‘sh bo‘lsa, bot birinchi ishga tushganda undagi xonalar,
dars jadvali va foydalanuvchilarni o‘zi ko‘chirib oladi (MySQL’ga o‘tganda ham).

Qo‘lda ko‘chirish (fayl boshqa joyda bo‘lsa):

```
python migrate_old_db.py D:\eski\uniroom.db
```

Eski fayl faqat o‘qiladi. Yangi baza bo‘sh bo‘lishi kerak.

## 11-bo‘lim: xonani ochish vaqtini tasdiqlash

| Band | Qanday bajarilgan | Kodda |
|---|---|---|
| 11.1 | Boshlanishdan 5 daqiqa o‘tgach talabaga «204-xona sizga o‘z vaqtida ochib berildimi?» savoli va ikki tugma yuboriladi. Bot o‘chib yonsa ham so‘rov yo‘qolmaydi va takror ketmaydi. | `main._ask_opening_feedback`, `database.get_due_opening_feedback` |
| 11.2 | «Ha»: javob va vaqti saqlanadi, natija xodim hisobiga yoziladi, so‘rov nazoratdan chiqadi. | `database.answer_opening_feedback` |
| 11.3 | «Yo‘q»: mas’ul xodim va administratorga darhol ogohlantirish. Murojaat xodim «Xonani ochdim» yoki «Hal qilindi»ni bosmaguncha «Ochish nazorati»da turadi; yopilganda talaba xabardor qilinadi. | `main._notify_opening_problem`, `database.resolve_opening_problem` |
| 11.4 | Javob berilmasa `opening_feedback` `NULL` bo‘lib qoladi, hech qachon avtomatik «Ha» bo‘lmaydi. Javobsizlar xodim va administrator uchun alohida, sahifalangan ro‘yxatda. | `database.get_opening_followups` |
| 11.5 | Javob faqat bir marta qabul qilinadi (baza darajasida ham: `UNIQUE`), javobdan keyin ikkala tugma olib tashlanadi. | `database.answer_opening_feedback`, `main.opening_feedback_answer` |
| 11.6 | MySQL, `reservations` jadvali: `opening_feedback`, `feedback_sent_at`, `feedback_answered_at`, `opening_confirmed_at`, `opening_delay_minutes`. Javoblar `opening_feedback` jadvalida ham yuritiladi. | `schema_mysql.sql` |
| 11.7 | `/admin` → «Statistika»: jami ochish so‘rovlari, o‘z vaqtida ochilgan / ochilmagan, javobsiz, har bir xodim bo‘yicha natija, o‘rtacha kechikish. | `database.get_admin_statistics` |

Qo‘shimcha: «Yo‘q» murojaati yopilmasa, har 10 daqiqada (ko‘pi bilan 3 marta)
mas’ul xodim va administratorga eslatiladi; savolga javob 24 soat ichida qabul
qilinadi, undan keyin so‘rov javobsiz bo‘lib qoladi.

Asosiy qoida: bron vaqti (`start_time`) va xodim xonani haqiqatan ochgan vaqt
(`opening_confirmed_at`) alohida saqlanadi. «Xonani ochdim» faqat bron vaqti
ichida qabul qilinadi, shuning uchun kech bosilgan tugma kechikish statistikasini
buzmaydi; qayd etilmagan ochilishlar statistikada alohida ko‘rsatiladi.

## Sinovlar

Bot Telegramsiz, soxta soat bilan sinaladi — token kerak emas:

```
python tests/run.py
```

Sukut bo‘yicha vaqtinchalik SQLite faylida ishlaydi. MySQL’da sinash uchun
`DB_ENGINE=mysql` va `MYSQL_*` qiymatlarini bering (PowerShell:
`$env:DB_ENGINE="mysql"; python tests\run.py`). Sinov har doim nomi `_test`
bilan tugaydigan alohida bazada ishlaydi va asosiy bazaga tegmaydi.

## Fayllar

| Fayl | Vazifasi |
|---|---|
| `main.py` | Bot: buyruqlar, tugmalar, rejalashtiruvchi |
| `database.py` | Ma’lumotlar qatlami (MySQL / SQLite) |
| `ui.py` | Xabar matnlari va klaviaturalar |
| `config.py` | `.env` sozlamalari, vaqt zonasi |
| `schema_mysql.sql`, `schema_sqlite.sql` | Jadvallar |
| `migrate_old_db.py` | Eski `uniroom.db` dan ko‘chirish |
| `seed_test.py` | Namunaviy xonalar |
| `xizmat.py`, `bot-*.bat` | Botni fonda doimiy ishlatish (Windows) |
| `Dockerfile`, `docker-compose.yml`, `Procfile` | Serverga qo‘yish |
| `tests/` | Avtomatik sinovlar |
