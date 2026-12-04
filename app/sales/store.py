"""Техническая память бота продаж (SQLite): отправленные карточки и их состояние.

Отдельная таблица в общей базе monitor.db. Нужна, чтобы:
  * не отправлять один лот дважды (дедуп при регулярном опросе);
  * знать message_id карточки — для редактирования при назначении менеджера и
    для reply-напоминания за 24 часа до дедлайна;
  * хранить назначенного ответственного/статус и отметку об уже посланном напоминании.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from ..store import DB_PATH  # та же база, что у легаси-мониторинга
from .statuses import CLOSED, SKIP

ASTANA = timezone(timedelta(hours=5))

SCHEMA = """
CREATE TABLE IF NOT EXISTS sales_cards (
    lot_id     INTEGER PRIMARY KEY,
    category   TEXT,
    chat_id    TEXT,
    thread_id  TEXT,
    message_id INTEGER,
    marker     TEXT,         -- «№ объявления · лот» для поиска строки в Воронке
    name       TEXT,
    end_date   TEXT,         -- дедлайн приёма (формат площадки) для напоминания
    manager    TEXT DEFAULT '',
    status     TEXT DEFAULT 'Не назначен',
    status_at  TEXT,          -- когда статус менялся (для «терминальный виден 24ч»)
    reminded   INTEGER DEFAULT 0,
    data_json  TEXT,          -- полные данные карточки для перерисовки
    sent_at    TEXT NOT NULL
);

-- Лоты, уже записанные в «База_Сделок» (Модуль 4) — чтобы ночной сбор не дублировал.
CREATE TABLE IF NOT EXISTS sales_deals (
    lot_id     INTEGER PRIMARY KEY,
    written_at TEXT NOT NULL
);

-- Свод планов по месяцам (Модуль 5) — для меню «Планы» в Telegram.
CREATE TABLE IF NOT EXISTS sales_plan_months (
    year     INTEGER,
    month_id INTEGER,
    name     TEXT,
    cnt      INTEGER,
    total    REAL,
    PRIMARY KEY (year, month_id)
);

-- Простое ключ-значение (id закреплённого меню планов и т.п.).
CREATE TABLE IF NOT EXISTS sales_meta (
    k TEXT PRIMARY KEY,
    v TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _now_astana() -> str:
    return datetime.now(ASTANA).strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        # Миграция для уже существующих баз: добавить status_at, если его нет.
        try:
            conn.execute("ALTER TABLE sales_cards ADD COLUMN status_at TEXT")
        except sqlite3.OperationalError:
            pass  # колонка уже есть
        yield conn
        conn.commit()
    finally:
        conn.close()


def already_sent(lot_id) -> bool:
    with connect() as c:
        return c.execute("SELECT 1 FROM sales_cards WHERE lot_id=?", (lot_id,)).fetchone() is not None


def record_card(card: dict, category: str, chat_id, thread_id, message_id: int,
                manager: str = "", status: str = "Не назначен") -> None:
    """Запомнить отправленную карточку. manager/status — для автоназначения (повторные)."""
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO sales_cards"
            " (lot_id, category, chat_id, thread_id, message_id, marker, name, end_date,"
            "  manager, status, status_at, reminded, data_json, sent_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                card.get("lot_id"), category, str(chat_id), str(thread_id) if thread_id else "",
                message_id,
                f'{card.get("anno", "")} · лот {card.get("lot_number", "")}',
                card.get("name"), card.get("end_date_raw"),
                manager, status, _now_astana(), 0,
                json.dumps(card, ensure_ascii=False), _now(),
            ),
        )


def get_card(lot_id) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM sales_cards WHERE lot_id=?", (lot_id,)).fetchone()
        return dict(row) if row else None


def assigned_cards(include_closed: bool = False) -> list[dict]:
    """Карточки с ответственным для /my, /list.

    По умолчанию — только «живые»: приём ещё идёт (end_date в будущем) И статус не
    терминальный ИЛИ терминальный, но сменён меньше суток назад (Скип/проигран/занят/
    не маржа видны ещё 24 часа, потом выпадают). include_closed=True — вообще все.
    """
    now = datetime.now(ASTANA)
    now_s = now.strftime("%Y-%m-%d %H:%M:%S")
    cutoff24 = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    terminal = [SKIP, *sorted(CLOSED)]
    with connect() as c:
        if include_closed:
            rows = c.execute(
                "SELECT * FROM sales_cards WHERE manager != '' ORDER BY manager, sent_at"
            ).fetchall()
        else:
            ph = ",".join("?" * len(terminal))
            rows = c.execute(
                "SELECT * FROM sales_cards WHERE manager != '' "
                "AND (end_date IS NULL OR end_date > ?) "          # жив по дедлайну
                f"AND (status NOT IN ({ph}) OR status_at > ?) "    # терминальный — ещё 24ч
                "ORDER BY manager, sent_at",
                [now_s, *terminal, cutoff24],
            ).fetchall()
        return [dict(r) for r in rows]


def cards_today() -> list[dict]:
    """Карточки, отправленные сегодня (по Астане) — для итогов дня."""
    now = datetime.now(ASTANA)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start.astimezone(timezone.utc).isoformat(timespec="seconds")
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM sales_cards WHERE sent_at >= ? ORDER BY status", (start_utc,)
        ).fetchall()
        return [dict(r) for r in rows]


def unassigned_cards() -> list[dict]:
    """Живые карточки без ответственного (приём ещё идёт)."""
    now_s = datetime.now(ASTANA).strftime("%Y-%m-%d %H:%M:%S")
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM sales_cards WHERE manager='' AND (end_date IS NULL OR end_date > ?)"
            " ORDER BY sent_at",
            (now_s,),
        ).fetchall()
        return [dict(r) for r in rows]


def purge_old_cards(cutoff: str) -> int:
    """Удалить карточки, чей приём закончился раньше cutoff (формат площадки). Возвращает число."""
    with connect() as c:
        return c.execute(
            "DELETE FROM sales_cards WHERE end_date IS NOT NULL AND end_date < ?", (cutoff,)
        ).rowcount


def set_status(lot_id, manager: str, status: str) -> None:
    with connect() as c:
        c.execute(
            "UPDATE sales_cards SET manager=?, status=?, status_at=? WHERE lot_id=?",
            (manager, status, _now_astana(), lot_id),
        )


def due_for_reminder(now_str: str, plus24_str: str) -> list[dict]:
    """Карточки «В работе», у которых до дедлайна <= 24ч и напоминание ещё не слали."""
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM sales_cards WHERE status='В работе' AND reminded=0"
            " AND end_date IS NOT NULL AND end_date > ? AND end_date <= ?",
            (now_str, plus24_str),
        ).fetchall()
        return [dict(r) for r in rows]


def mark_reminded(lot_id) -> None:
    with connect() as c:
        c.execute("UPDATE sales_cards SET reminded=1 WHERE lot_id=?", (lot_id,))


def update_deadline(lot_id, end_date) -> None:
    """Обновить дедлайн карточки и сбросить флаг напоминания (сроки сдвинулись)."""
    with connect() as c:
        c.execute("UPDATE sales_cards SET end_date=?, reminded=0 WHERE lot_id=?", (end_date, lot_id))


def deal_written(lot_id) -> bool:
    with connect() as c:
        return c.execute("SELECT 1 FROM sales_deals WHERE lot_id=?", (lot_id,)).fetchone() is not None


def mark_deal(lot_id) -> None:
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO sales_deals (lot_id, written_at) VALUES (?, ?)", (lot_id, _now()))


def deal_seen_ids() -> set:
    with connect() as c:
        return {r[0] for r in c.execute("SELECT lot_id FROM sales_deals").fetchall()}


def save_plan_months(year: int, by_month: dict) -> None:
    """Перезаписать свод планов по месяцам за год. by_month: {month_id: {count,sum,name}}."""
    with connect() as c:
        c.execute("DELETE FROM sales_plan_months WHERE year=?", (year,))
        for m, info in by_month.items():
            c.execute(
                "INSERT INTO sales_plan_months (year, month_id, name, cnt, total) VALUES (?,?,?,?,?)",
                (year, m, info.get("name") or "", info.get("count", 0), info.get("sum", 0.0)),
            )


def get_plan_month(month_id: int) -> dict | None:
    """Свод за месяц, агрегированный по всем собранным годам (текущий + следующий)."""
    with connect() as c:
        row = c.execute(
            "SELECT SUM(cnt) AS cnt, SUM(total) AS total FROM sales_plan_months WHERE month_id=?",
            (month_id,),
        ).fetchone()
        if row is None or row["cnt"] is None:
            return None
        return {"cnt": row["cnt"], "total": row["total"] or 0.0}


def set_meta(k: str, v: str) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO sales_meta (k, v) VALUES (?, ?)", (k, str(v)))


def get_meta(k: str) -> str | None:
    with connect() as c:
        row = c.execute("SELECT v FROM sales_meta WHERE k=?", (k,)).fetchone()
        return row[0] if row else None
