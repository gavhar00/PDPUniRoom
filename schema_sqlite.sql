-- UniRoom · SQLite sxemasi (DB_ENGINE=sqlite — MySQL serversiz sinab ko‘rish uchun).
-- Tuzilishi schema_mysql.sql bilan bir xil; sana/vaqt matn sifatida saqlanadi:
--   DATE -> 'YYYY-MM-DD', TIME -> 'HH:MM', DATETIME -> 'YYYY-MM-DD HH:MM:SS'

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER NOT NULL UNIQUE,
    full_name TEXT,
    first_name TEXT,
    last_name TEXT,
    group_name TEXT,
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'staff', 'admin')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS buildings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS floors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id INTEGER NOT NULL REFERENCES buildings (id) ON DELETE CASCADE,
    floor_number INTEGER NOT NULL,
    UNIQUE (building_id, floor_number)
);

CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id INTEGER NOT NULL REFERENCES buildings (id) ON DELETE CASCADE,
    floor_id INTEGER NOT NULL REFERENCES floors (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    room_number TEXT NOT NULL,
    room_type TEXT NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 20,
    is_blocked INTEGER NOT NULL DEFAULT 0,
    UNIQUE (building_id, room_number)
);
CREATE INDEX IF NOT EXISTS idx_rooms_type_location ON rooms (room_type, building_id, floor_id);
CREATE INDEX IF NOT EXISTS idx_rooms_room_number ON rooms (room_number);

CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    building_id INTEGER NOT NULL REFERENCES buildings (id) ON DELETE CASCADE,
    floor_id INTEGER REFERENCES floors (id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_staff_location ON staff (building_id, floor_id);

CREATE TABLE IF NOT EXISTS class_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    day_of_week INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    subject_title TEXT
);
CREATE INDEX IF NOT EXISTS idx_schedule_room_day_time
    ON class_schedule (room_id, day_of_week, start_time, end_time);

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    staff_id INTEGER REFERENCES staff (id) ON DELETE SET NULL,
    booking_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'completed', 'expired', 'cancelled')),
    rejection_reason TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by INTEGER REFERENCES users (id) ON DELETE SET NULL,
    open_notified_at TEXT,
    close_notified_at TEXT,

    opening_feedback TEXT CHECK (opening_feedback IN ('YES', 'NO')),
    feedback_sent_at TEXT,
    feedback_answered_at TEXT,
    opening_confirmed_at TEXT,
    opening_delay_minutes INTEGER,

    opening_confirmed_by INTEGER REFERENCES users (id) ON DELETE SET NULL,
    opening_resolved_at TEXT,
    opening_resolved_by INTEGER REFERENCES users (id) ON DELETE SET NULL,
    problem_notified_at TEXT,
    problem_reminders INTEGER NOT NULL DEFAULT 0,
    feedback_claimed_at TEXT,
    feedback_attempts INTEGER NOT NULL DEFAULT 0,
    feedback_delivery_failed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reservations_room_date
    ON reservations (room_id, booking_date, status, start_time, end_time);
CREATE INDEX IF NOT EXISTS idx_reservations_status_date
    ON reservations (status, booking_date, start_time);
CREATE INDEX IF NOT EXISTS idx_reservations_user ON reservations (user_id, booking_date);
CREATE INDEX IF NOT EXISTS idx_reservations_feedback
    ON reservations (feedback_sent_at, opening_feedback);

CREATE TABLE IF NOT EXISTS opening_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_id INTEGER NOT NULL UNIQUE REFERENCES reservations (id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    answer TEXT NOT NULL CHECK (answer IN ('YES', 'NO')),
    answered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedbacks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    feedback_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedbacks (created_at);
