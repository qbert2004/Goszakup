"""Расписание скана продаж: интервал vs раз в день в sales_scan_at."""

from datetime import datetime, timedelta

from app.config import Settings
from app.sales import loop
from app.window import ASTANA


def test_next_scan_delay_interval():
    s = Settings(sales_scan_interval_minutes=30)
    assert loop._next_scan_delay(s) == 30 * 60


def test_next_scan_delay_daily_at_time():
    s = Settings(sales_scan_interval_minutes=1440, sales_scan_at="09:00")
    d = loop._next_scan_delay(s)
    assert 0 < d <= 24 * 3600  # пауза до ближайших 09:00 по Астане


def test_next_scan_delay_floor():
    s = Settings(sales_scan_interval_minutes=1)  # меньше 5 -> не чаще 5 минут
    assert loop._next_scan_delay(s) == 5 * 60


def test_scan_time_passed_daily():
    s = Settings(sales_scan_interval_minutes=1440, sales_scan_at="09:00")
    base = datetime(2026, 12, 15, 0, 0, tzinfo=ASTANA)
    assert loop._scan_time_passed(s, now=base.replace(hour=10)) is True   # 10:00 > 09:00
    assert loop._scan_time_passed(s, now=base.replace(hour=8)) is False   # 08:00 < 09:00


def test_scan_time_passed_subdaily_always_true():
    # не-суточный режим: ограничения по времени нет
    s = Settings(sales_scan_interval_minutes=30)
    assert loop._scan_time_passed(s) is True
