"""Классификация лотов: new / failed / repeat / None."""

from datetime import datetime, timedelta

from app.sales.queries import category, failed_too_old, is_approved_plan, _has_parent
from app.window import ASTANA


def _lot(lot_status=None, status_id=None, parent=None, year=2026,
         end_date="2099-01-01 00:00:00"):
    """Лот: lot_status -> Lots.refLotStatusId (370=не состоялся); status_id -> TrdBuy."""
    return {
        "refLotStatusId": lot_status,
        "TrdBuy": {
            "refBuyStatusId": status_id,
            "parentId": parent,
            "finYear": year,
            "endDate": end_date,
        },
    }


def test_new_lot_receiving_no_parent():
    assert category(_lot(status_id=220), 2026) == "new"


def test_repeat_lot_has_parent():
    assert category(_lot(status_id=220, parent=17900000), 2026) == "repeat"


def test_failed_primary_current_year():
    # лотовый статус 370 = «Закупка не состоялась»
    assert category(_lot(lot_status=370, year=2026), 2026) == "failed"


def test_failed_but_not_current_year_is_none():
    assert category(_lot(lot_status=370, year=2025), 2026) is None


def test_failed_but_has_parent_is_none():
    # несостоявшийся, но вторичный (есть родитель) — не наш «первый» случай
    assert category(_lot(lot_status=370, parent=123, year=2026), 2026) is None


def test_completed_lot_status_is_none():
    # 360 = «Закупка состоялась» — не наш случай
    assert category(_lot(lot_status=360, status_id=350), 2026) is None


def test_failed_too_old():
    now = datetime.now(ASTANA)
    recent = {"itogiDatePublic": (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")}
    old = {"itogiDatePublic": (now - timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")}
    assert failed_too_old(old, 14) is True         # старше окна
    assert failed_too_old(recent, 14) is False     # свежий (2 дня назад)
    assert failed_too_old(old, 0) is False         # окно выключено
    assert failed_too_old({}, 14) is False         # нет даты — не отсекаем


def test_parent_zero_is_not_parent():
    assert _has_parent({"parentId": 0}) is False
    assert _has_parent({"parentId": "0"}) is False
    assert _has_parent({"parentId": 123}) is True


def test_is_approved_plan():
    assert is_approved_plan({"RefPlnPointStatus": {"nameRu": "Утвержден"}})
    assert not is_approved_plan({"RefPlnPointStatus": {"nameRu": "Проект"}})
    assert not is_approved_plan({})
