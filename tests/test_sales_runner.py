"""Рантайм: рассылка карточек, кнопки (take/pick/skip/assign), напоминания."""

from datetime import datetime, timedelta

import pytest

from app.sales import runner, store
from app.window import ASTANA


class FakeTG:
    def __init__(self):
        self.sent = []
        self.edits = []
        self.answers = []
        self._mid = 100

    def send_message(self, chat_id, text, thread_id=None, reply_markup=None, reply_to=None):
        self._mid += 1
        self.sent.append({"chat_id": chat_id, "text": text, "thread_id": thread_id,
                          "reply_to": reply_to, "kb": reply_markup})
        return {"message_id": self._mid}

    def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"message_id": message_id, "text": text, "kb": reply_markup})
        return {}

    def answer_callback_query(self, cb_id, text=None):
        self.answers.append(text)
        return {}


class FakeWB:
    def __init__(self):
        self.funnel = []
        self.updates = []

    def append_funnel(self, rows):
        self.funnel += rows

    def set_funnel_responsible(self, marker, manager, status):
        self.updates.append((marker, manager, status))
        return True


FUTURE = (datetime.now(ASTANA) + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")


def _card(lot_id, name="Сервер", end_raw=FUTURE):
    return {
        "lot_id": lot_id, "trd_buy_id": 1000 + lot_id, "url": "http://x",
        "anno": str(1000 + lot_id), "lot_number": f"{lot_id}-ЗЦП1", "customer": "ТОО",
        "customer_bin": "1", "name": name, "enstru": "265", "amount": 5_000_000,
        "method": "ЗЦП", "end_date": "01.12.2026 09:00", "end_date_raw": end_raw,
    }


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "sales.db"))


def test_dispatch_sends_records_dedups(db):
    tg, wb = FakeTG(), FakeWB()
    results = {"new": [_card(1), _card(2)], "failed": [], "repeat": []}
    n = runner.dispatch(results, tg, wb, "-100g", {"new": 839})
    assert n == 2
    assert len(tg.sent) == 2 and tg.sent[0]["thread_id"] == 839
    assert len(wb.funnel) == 2
    assert store.already_sent(1) and store.already_sent(2)
    # повторная рассылка тех же лотов — дедуп
    assert runner.dispatch(results, tg, wb, "-100g", {"new": 839}) == 0


def test_dispatch_target_category(db):
    tg, wb = FakeTG(), FakeWB()
    n = runner.dispatch({"target": [_card(90)], "new": [], "failed": [], "repeat": []},
                        tg, wb, "-100g", {"target": 843})
    assert n == 1 and tg.sent[0]["thread_id"] == 843
    assert "ЦЕЛЕВОЙ ЗАКАЗЧИК" in tg.sent[0]["text"]


def test_callback_take(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(5)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:5", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    card = store.get_card(5)
    assert card["status"] == "Взят в работу" and card["manager"] == "@ivan"
    assert "@ivan" in tg.edits[-1]["text"] and "Взят в работу" in tg.edits[-1]["text"]
    assert wb.updates[-1] == (card["marker"], "@ivan", "Взят в работу")
    assert tg.answers[-1] == "Взято в работу"
    # после взятия — клавиатура со «Статус ▾»
    assert tg.edits[-1]["kb"]["inline_keyboard"][0][0]["callback_data"] == "ss:5"


def test_callback_assign_pick(db):
    tg, wb = FakeTG(), FakeWB()
    managers = [{"name": "A", "username": "a"}, {"name": "B", "username": "b"}]
    runner.dispatch({"new": [_card(6)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    # открыть меню «Назначить» -> клавиатура со списком
    runner.handle_callback({"id": "c", "data": "a:6", "from": {}}, tg, wb, managers)
    assert any(btn[0]["callback_data"] == "b:6" for btn in tg.edits[-1]["kb"]["inline_keyboard"])
    # выбрать второго менеджера
    runner.handle_callback({"id": "c", "data": "p:6:1", "from": {}}, tg, wb, managers)
    assert store.get_card(6)["manager"] == "@b"


def test_callback_skip(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(8)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "s:8", "from": {"id": 2, "first_name": "Пётр"}}, tg, wb, [])
    card = store.get_card(8)
    assert card["status"] == "Не наш / Скип" and card["manager"] == "Пётр"
    assert "Не наш / Скип" in tg.edits[-1]["text"]


def test_callback_status_change_by_owner(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(30)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:30", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    # ответственный меняет статус на «Заявка подана» (индекс 4)
    runner.handle_callback({"id": "c", "data": "st:30:4", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    card = store.get_card(30)
    assert card["status"] == "Заявка подана"
    assert "Заявка подана" in tg.edits[-1]["text"]
    assert wb.updates[-1] == (card["marker"], "@ivan", "Заявка подана")


def test_status_change_denied_for_non_owner(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(31)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:31", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    before = store.get_card(31)["status"]
    # чужой пытается сменить статус
    runner.handle_callback({"id": "c", "data": "st:31:4", "from": {"id": 2, "username": "petr"}}, tg, wb, [])
    assert store.get_card(31)["status"] == before             # не изменился
    assert "не ваш лот" in (tg.answers[-1] or "").lower()


def test_assignments_text_and_my_command(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(40), _card(41)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:40", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    runner.handle_callback({"id": "c", "data": "st:40:1", "from": {"id": 1, "username": "ivan"}}, tg, wb, [])
    txt = runner.assignments_text()
    assert "@ivan" in txt and "Запрошены цены" in txt and "40-ЗЦП1" in txt
    # /my только по себе
    runner.handle_message({"text": "/my", "chat": {"id": -100}, "from": {"id": 1, "username": "ivan"}}, tg)
    assert any("@ivan" in s["text"] for s in tg.sent)


def test_assignments_live_and_terminal_grace(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch(
        {"new": [_card(50), _card(51), _card(52, end_raw="2000-01-01 09:00:00")], "failed": [], "repeat": []},
        tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:50", "from": {"username": "ivan"}}, tg, wb, [])  # живой, в работе
    runner.handle_callback({"id": "c", "data": "s:51", "from": {"username": "ivan"}}, tg, wb, [])   # свежий скип
    runner.handle_callback({"id": "c", "data": "t:52", "from": {"username": "ivan"}}, tg, wb, [])    # дедлайн прошёл
    txt = runner.assignments_text()
    assert "50-ЗЦП1" in txt        # живой в работе — виден
    assert "51-ЗЦП1" in txt        # свежий скип — 24ч грейс, виден
    assert "52-ЗЦП1" not in txt    # мёртв по дедлайну — выпал
    assert any(c["lot_id"] == 52 for c in store.assigned_cards(include_closed=True))


def test_terminal_hidden_after_24h(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(53)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "s:53", "from": {"username": "ivan"}}, tg, wb, [])
    old = (datetime.now(ASTANA) - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    with store.connect() as c:
        c.execute("UPDATE sales_cards SET status_at=? WHERE lot_id=53", (old,))
    assert all(x["lot_id"] != 53 for x in store.assigned_cards())  # скип старше суток — выпал


def test_menu_free_and_my(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(60), _card(61)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    runner.handle_callback({"id": "c", "data": "t:60", "from": {"username": "ivan"}}, tg, wb, [])  # 60 -> @ivan
    # store: 61 без ответственного, 60 — с
    free = store.unassigned_cards()
    assert any(c["lot_id"] == 61 for c in free) and all(c["lot_id"] != 60 for c in free)
    # кнопка меню «Без ответственного»
    cbq = {"id": "m", "data": "mn:free", "message": {"chat": {"id": -100}, "message_id": 7}, "from": {"username": "x"}}
    runner.handle_callback(cbq, tg, wb, [])
    assert "61-ЗЦП1" in tg.edits[-1]["text"] and "60-ЗЦП1" not in tg.edits[-1]["text"]
    assert tg.edits[-1]["kb"]["inline_keyboard"][0][0]["callback_data"] == "mn:mine"  # меню на месте
    # кнопка «Мои лоты» для @ivan
    cbq2 = {"id": "m2", "data": "mn:mine", "message": {"chat": {"id": -100}, "message_id": 7}, "from": {"username": "ivan"}}
    runner.handle_callback(cbq2, tg, wb, [])
    assert "60-ЗЦП1" in tg.edits[-1]["text"]
    # /menu шлёт клавиатуру
    runner.handle_message({"text": "/menu", "chat": {"id": -100}, "from": {"username": "ivan"}}, tg)
    assert tg.sent[-1]["kb"]["inline_keyboard"][0][0]["callback_data"] == "mn:mine"


def test_daily_summary(db):
    tg, wb = FakeTG(), FakeWB()
    # repeat-лот автоназначается (статус «Взят в работу»), поэтому только new-лоты «Не назначен»
    runner.dispatch({"new": [_card(70), _card(71)], "repeat": [_card(72)], "failed": []},
                    tg, wb, "-100g", {"new": 839, "repeat": 841})
    runner.handle_callback({"id": "c", "data": "t:70", "from": {"username": "ivan"}}, tg, wb, [])
    txt = runner.daily_summary_text()
    assert "Итоги дня" in txt and "лотов 3" in txt
    assert "повторные 1" in txt
    # 71 — Не назначен; 70 (взят ivan) и 72 (автоназначен) — Взят в работу
    assert "Не назначен: 1" in txt and "Взят в работу: 2" in txt


def test_dispatch_repeat_auto_assign_round_robin(db):
    tg, wb = FakeTG(), FakeWB()
    managers = [
        {"name": "Мирас", "username": "miras", "user_id": "1"},
        {"name": "Жибек", "username": "zhibek", "user_id": "2"},
        {"name": "Арман", "username": "arman", "user_id": "3"},
    ]
    results = {"new": [], "failed": [],
               "repeat": [_card(80), _card(81), _card(82), _card(83)]}
    runner.dispatch(results, tg, wb, "-100g", {"repeat": 841}, managers=managers)
    # по кругу: Мирас -> Жибек -> Арман -> снова Мирас
    assert store.get_card(80)["manager"] == "@miras"
    assert store.get_card(81)["manager"] == "@zhibek"
    assert store.get_card(82)["manager"] == "@arman"
    assert store.get_card(83)["manager"] == "@miras"
    # у каждого — рабочий статус и клавиатура «Статус ▾» (назначен)
    assert store.get_card(80)["status"] == "Взят в работу"
    assert tg.sent[0]["kb"]["inline_keyboard"][0][0]["callback_data"] == "ss:80"
    # в воронку ушёл ответственный, а не «Не назначен»
    assert wb.funnel[0][-1] != "Не назначен" or "@miras" in str(wb.funnel[0])


def test_dispatch_repeat_rotation_persists(db):
    tg, wb = FakeTG(), FakeWB()
    managers = [{"name": n, "username": n.lower()} for n in ("Мирас", "Жибек", "Арман")]
    runner.dispatch({"repeat": [_card(90)], "new": [], "failed": []},
                    tg, wb, "-100g", {"repeat": 841}, managers=managers)
    # следующий проход (новый вызов) продолжает ротацию, а не начинает с нуля
    runner.dispatch({"repeat": [_card(91)], "new": [], "failed": []},
                    tg, wb, "-100g", {"repeat": 841}, managers=managers)
    assert store.get_card(90)["manager"] == "@мирас"
    assert store.get_card(91)["manager"] == "@жибек"


def test_purge_old_cards(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(60, end_raw="2000-01-01 09:00:00")], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    assert store.already_sent(60)
    assert store.purge_old_cards("2020-01-01 00:00:00") == 1
    assert not store.already_sent(60)


def test_callback_stale_card(db):
    tg, wb = FakeTG(), FakeWB()
    runner.handle_callback({"id": "c", "data": "t:999", "from": {}}, tg, wb, [])
    assert tg.answers[-1] == "Карточка устарела"
    assert not tg.edits


def test_send_reminders(db):
    tg, wb = FakeTG(), FakeWB()
    soon = (datetime.now(ASTANA) + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
    runner.dispatch({"new": [_card(7, end_raw=soon)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    store.set_status(7, "@ivan", "В работе")
    assert runner.send_reminders(tg) == 1
    assert any("24 часа" in s["text"] for s in tg.sent)
    # второй раз — уже напомнили
    assert runner.send_reminders(tg) == 0


def test_seed_marks_without_sending(db):
    wb = FakeWB()
    results = {"new": [_card(10), _card(11)], "failed": [], "repeat": []}
    n = runner.seed(results, wb, "-100g", {"new": 839})
    assert n == 2
    assert store.already_sent(10) and store.already_sent(11)
    assert len(wb.funnel) == 2            # в Воронку легли
    # после посева рассылка тех же лотов ничего не шлёт
    tg = FakeTG()
    assert runner.dispatch(results, tg, wb, "-100g", {"new": 839}) == 0
    assert tg.sent == []


def test_reminder_skips_unassigned(db):
    tg, wb = FakeTG(), FakeWB()
    soon = (datetime.now(ASTANA) + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
    runner.dispatch({"new": [_card(9, end_raw=soon)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    # статус «Не назначен» -> напоминания быть не должно
    assert runner.send_reminders(tg) == 0


def test_notify_changes_on_deadline_shift(db):
    tg, wb = FakeTG(), FakeWB()
    runner.dispatch({"new": [_card(20)], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    moved = _card(20, end_raw="2026-12-05 18:00:00")
    moved["end_date"] = "05.12.2026 18:00"
    assert runner.notify_changes({"new": [moved], "failed": [], "repeat": []}, tg) == 1
    assert any("Изменились сроки" in s["text"] and s["reply_to"] for s in tg.sent)
    # повторно — дедлайн уже обновлён, reply не дублируется
    assert runner.notify_changes({"new": [moved], "failed": [], "repeat": []}, tg) == 0


def test_notify_changes_skips_unchanged(db):
    tg, wb = FakeTG(), FakeWB()
    c = _card(21)
    runner.dispatch({"new": [c], "failed": [], "repeat": []}, tg, wb, "-100g", {"new": 839})
    assert runner.notify_changes({"new": [c], "failed": [], "repeat": []}, tg) == 0
