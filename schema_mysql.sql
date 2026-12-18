-- UniRoom · MySQL 8 sxemasi
-- Bot ishga tushganda init_db() shu faylni o‘zi bajaradi (CREATE TABLE IF NOT EXISTS).
-- Qo‘lda yaratish uchun:  mysql -u root -p uniroom < schema_mysql.sql

CREATE TABLE IF NOT EXISTS users (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    telegram_id BIGINT NOT NULL,
    full_name VARCHAR(200) NULL,
    first_name VARCHAR(100) NULL,
    last_name VARCHAR(100) NULL,
    group_name VARCHAR(60) NULL,
    role ENUM('student', 'staff', 'admin') NOT NULL DEFAULT 'student',
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_telegram (telegram_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS buildings (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(120) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_buildings_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS floors (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    building_id INT UNSIGNED NOT NULL,
    floor_number INT NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_floors_building_number (building_id, floor_number),
    CONSTRAINT fk_floors_building FOREIGN KEY (building_id)
        REFERENCES buildings (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rooms (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    building_id INT UNSIGNED NOT NULL,
    floor_id INT UNSIGNED NOT NULL,
    name VARCHAR(120) NOT NULL,
    room_number VARCHAR(20) NOT NULL,
    room_type VARCHAR(40) NOT NULL,
    capacity INT NOT NULL DEFAULT 20,
    is_blocked TINYINT(1) NOT NULL DEFAULT 0,
    PRIMARY KEY (id),
    UNIQUE KEY uq_rooms_building_number (building_id, room_number),
    KEY idx_rooms_type_location (room_type, building_id, floor_id),
    KEY idx_rooms_room_number (room_number),
    CONSTRAINT fk_rooms_building FOREIGN KEY (building_id)
        REFERENCES buildings (id) ON DELETE CASCADE,
    CONSTRAINT fk_rooms_floor FOREIGN KEY (floor_id)
        REFERENCES floors (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS staff (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id INT UNSIGNED NOT NULL,
    building_id INT UNSIGNED NOT NULL,
    floor_id INT UNSIGNED NULL,
    PRIMARY KEY (id),
    KEY idx_staff_location (building_id, floor_id),
    CONSTRAINT fk_staff_user FOREIGN KEY (user_id)
        REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_staff_building FOREIGN KEY (building_id)
        REFERENCES buildings (id) ON DELETE CASCADE,
    CONSTRAINT fk_staff_floor FOREIGN KEY (floor_id)
        REFERENCES floors (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS class_schedule (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    room_id INT UNSIGNED NOT NULL,
    day_of_week TINYINT NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    subject_title VARCHAR(200) NULL,
    PRIMARY KEY (id),
    KEY idx_schedule_room_day_time (room_id, day_of_week, start_time, end_time),
    CONSTRAINT fk_schedule_room FOREIGN KEY (room_id)
        REFERENCES rooms (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Bronlar. 11.6-banddagi beshta maydon alohida belgilangan.
CREATE TABLE IF NOT EXISTS reservations (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    room_id INT UNSIGNED NOT NULL,
    user_id INT UNSIGNED NOT NULL,
    staff_id INT UNSIGNED NULL,
    booking_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    status ENUM('pending', 'approved', 'rejected', 'completed', 'expired', 'cancelled')
        NOT NULL DEFAULT 'pending',
    rejection_reason VARCHAR(500) NULL,
    created_at DATETIME NOT NULL,
    decided_at DATETIME NULL,
    decided_by INT UNSIGNED NULL,
    open_notified_at DATETIME NULL,
    close_notified_at DATETIME NULL,

    -- 11.6: talabaning javobi va xodimning haqiqiy ochish vaqti
    opening_feedback ENUM('YES', 'NO') NULL,   -- talaba javobi (YES, NO, NULL)
    feedback_sent_at DATETIME NULL,            -- bildirishnoma yuborilgan vaqt
    feedback_answered_at DATETIME NULL,        -- talaba javob bergan vaqt
    opening_confirmed_at DATETIME NULL,        -- xodim ochganini tasdiqlagan vaqt
    opening_delay_minutes INT NULL,            -- ochishdagi kechikish (daqiqa)

    -- nazorat uchun xizmat maydonlari
    opening_confirmed_by INT UNSIGNED NULL,    -- kim «Xonani ochdim»ni bosgan
    opening_resolved_at DATETIME NULL,         -- «Yo‘q» muammosi yopilgan vaqt
    opening_resolved_by INT UNSIGNED NULL,
    problem_notified_at DATETIME NULL,         -- «Yo‘q» bo‘yicha oxirgi ogohlantirish
    problem_reminders INT NOT NULL DEFAULT 0,  -- shundan keyingi takroriy eslatmalar soni
    feedback_claimed_at DATETIME NULL,         -- yuborish jarayoni band qilingan
    feedback_attempts INT NOT NULL DEFAULT 0,
    feedback_delivery_failed TINYINT(1) NOT NULL DEFAULT 0,

    PRIMARY KEY (id),
    KEY idx_reservations_room_date (room_id, booking_date, status, start_time, end_time),
    KEY idx_reservations_status_date (status, booking_date, start_time),
    KEY idx_reservations_user (user_id, booking_date),
    KEY idx_reservations_feedback (feedback_sent_at, opening_feedback),
    CONSTRAINT fk_reservations_room FOREIGN KEY (room_id)
        REFERENCES rooms (id) ON DELETE CASCADE,
    CONSTRAINT fk_reservations_user FOREIGN KEY (user_id)
        REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_reservations_staff FOREIGN KEY (staff_id)
        REFERENCES staff (id) ON DELETE SET NULL,
    CONSTRAINT fk_reservations_decided_by FOREIGN KEY (decided_by)
        REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT fk_reservations_confirmed_by FOREIGN KEY (opening_confirmed_by)
        REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT fk_reservations_resolved_by FOREIGN KEY (opening_resolved_by)
        REFERENCES users (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 11.6: «Javoblar alohida OpeningFeedback jadvalida ham yuritilishi mumkin».
-- Har bir bron uchun ko‘pi bilan bitta javob (UNIQUE) — takroriy javobdan
-- baza darajasidagi himoya (11.5).
CREATE TABLE IF NOT EXISTS opening_feedback (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    reservation_id INT UNSIGNED NOT NULL,
    user_id INT UNSIGNED NOT NULL,
    answer ENUM('YES', 'NO') NOT NULL,
    answered_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_opening_feedback_reservation (reservation_id),
    CONSTRAINT fk_opening_feedback_reservation FOREIGN KEY (reservation_id)
        REFERENCES reservations (id) ON DELETE CASCADE,
    CONSTRAINT fk_opening_feedback_user FOREIGN KEY (user_id)
        REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS feedbacks (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id INT UNSIGNED NOT NULL,
    feedback_text TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'new',
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    KEY idx_feedback_created (created_at),
    CONSTRAINT fk_feedbacks_user FOREIGN KEY (user_id)
        REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
