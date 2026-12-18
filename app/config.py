"""Настройки приложения.

Секреты (токен площадки, токен Telegram-бота) хранятся в config/settings.local.json,
который добавлен в .gitignore и никогда не попадает в репозиторий.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "config" / "settings.local.json"

DEFAULT_SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "1_JNniQTZ_iY-DChZJFrkmIsk3XmB3ahXXbA5PZWSUe0/edit?usp=sharing"
)


@dataclass
class Settings:
    # Токен API goszakup — вставляется через веб-форму, в коде его нет.
    goszakup_token: str = ""

    # Telegram — основной бот (лоты нижнего диапазона: 0 / <= max_applications).
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Telegram — второй поток: лоты верхнего диапазона (>= min_competition,
    # "открытая конкуренция", 3+) уходят в ОТДЕЛЬНЫЙ чат.
    # Достаточно задать competition_chat_id — тогда в него пишет тот же основной
    # бот (он должен состоять в обоих чатах). competition_bot_token нужен, только
    # если хочется именно отдельного бота. Если competition_chat_id не задан —
    # лоты 3+ не шлём (в лог предупреждение), чтобы не смешивать с потоком менеджеров.
    competition_bot_token: str = ""
    competition_chat_id: str = ""

    # БИН-трек: следим за конкретными заказчиками по БИН и шлём в отдельный чат при
    # появлении их тендера (раннее предупреждение). Независимо от ЕНСТРУ-скана.
    # Пусто -> трек выключен. bin_bot_token опционален (пусто = основной бот).
    watch_bins: list[str] = field(default_factory=list)
    bin_chat_id: str = ""
    bin_bot_token: str = ""
    # Минимальная сумма тендера для БИН-алерта, тенге. Своя, чтобы не зависеть от
    # порога основного скана. Общая для обоих БИН-наборов.
    bin_min_amount: float = 2_000_000

    # Второй, ОТДЕЛЬНЫЙ набор БИН: эти заказчики фильтруются по списку ЕНСТРУ
    # («ключевые слова») и шлются в свой чат — независимо от watch_bins (те идут
    # «о наличии», любой тендер). Списки не пересекаются: один БИН — в одном наборе.
    watch_bins_enstru: list[str] = field(default_factory=list)
    bin_enstru_chat_id: str = ""

    # Чат для суточного дайджеста «закрылись с 0 участников»: лоты, которые мы слали
    # как 0 заявок и которые закрылись, так и не собрав ни одной заявки (кандидаты на
    # закупку из одного источника по несостоявшимся). Пусто — фича выключена.
    closed_zero_chat_id: str = ""

    # Источник списка ЕНСТРУ / ключевых слов (легаси-мониторинг)
    sheet_url: str = DEFAULT_SHEET_URL

    # Бот отдела продаж (ТЗ): Google Sheets — рабочая/аналитическая база команды.
    # sheets_key_path — путь к JSON сервис-аккаунта на сервере; sheets_id — ID таблицы.
    # Пусто -> подсистема продаж выключена, легаси-мониторинг работает как есть.
    sheets_key_path: str = ""
    sheets_id: str = ""

    # Бот отдела продаж — Telegram. Отдельный бот (интерактив через поллинг
    # getUpdates: поллить токен может только один процесс). Пусто -> выключено.
    sales_bot_token: str = ""
    sales_chat_id: str = ""        # id группы, напр. -1004291773772
    sales_topic_new: str = ""      # thread_id ветки «Новые лоты»
    sales_topic_failed: str = ""   # «Несостоявшиеся (1-я)»
    sales_topic_repeat: str = ""   # «Повторные»
    sales_topic_plans: str = ""    # «Планы»
    sales_topic_target: str = ""   # «Целевые заказчики» (КП отправлено) — BIN-трек
    sales_topic_current: str = ""  # «Текущие клиенты» — BIN-трек, ВСЕ лоты без фильтра
    sales_topic_miras: str = ""    # «Лоты Мираса» — BIN-трек с личным списком ЕНСТРУ-кодов
    # Фильтровать трек «Потенциальные/Целевые» по нашим кодам (ЕНСТРУ/слова).
    # True -> только профильные лоты целевых БИНов; False -> все их активные лоты.
    sales_target_filtered: bool = True
    # Минимальная сумма лота для трека «Текущие клиенты», тенге. 0 = без порога.
    sales_current_min_sum: float = 3_000_000
    # Окно свежести для ветки «Несостоявшиеся», дней (по itogiDatePublic).
    # Старше — в ветку не шлём (иначе вывалится весь годовой архив провалов). 0 = без окна.
    sales_failed_recent_days: int = 14
    sales_scan_interval_minutes: int = 30
    # Если интервал >= суток — скан раз в день в это время по Астане («ЧЧ:ММ»).
    sales_scan_at: str = "09:00"
    # Итоги дня по статусам лотов — время по Астане («ЧЧ:ММ»).
    sales_summary_at: str = "18:00"

    # Тракт ЕНСТРУ (0 заявок / 3+ / «закрылись с 0») держится на счётчике заявок.
    # Площадка счётчик закрыла (см. отчёт) — тракт можно выключить, оставив БИН-треки.
    # False -> monitor.run, его heartbeat'ы и closed_zero пропускаются.
    enstru_track_enabled: bool = True

    # Минимальный запас до дедлайна, часы. Позже этого срока молчать нельзя —
    # уведомление обязано уйти. ТЗ: "остался ровно 1 день" = 24 часа.
    window_hours_min: int = 24

    # Максимум заявок, при котором лот ещё интересен. 0 = только нулевая
    # конкуренция, как в ТЗ. Больше нуля удобно для проверки системы на живых
    # данных и для режима "низкая конкуренция".
    max_applications: int = 0

    # Второй, верхний диапазон отбора: лоты с числом заявок >= min_competition
    # тоже проходят. Позволяет ловить "0 и 3+", отсекая 1-2: ноль — никто не
    # заметил (лёгкий лот), 3+ — открытые торги, а 1-2 заявки часто означают
    # заранее подобранного поставщика. None = верхний диапазон выключен, работает
    # только max_applications (как раньше). Для "0 и 3+": max_applications=0,
    # min_competition=3.
    min_competition: int | None = None

    # Минимальная плановая сумма лота, тенге. Мелочь на 18-60 тысяч менеджеру
    # неинтересна и только зашумляет чат.
    min_amount: float = 2_000_000

    # Считать запас по рабочим дням. Дедлайны на выходные площадка почти не ставит
    # (сб 18, вс 7 из 3272), поэтому наивные 24 часа для понедельничного лота дают
    # уведомление в воскресенье — менеджер увидит его, когда останется пара часов.
    # С этой поправкой такой лот показывается с утра пятницы. См. app/window.py.
    respect_working_hours: bool = True

    # Как часто опрашивать площадку, минут.
    # Не путать с памятью об отправленном: редкий скан НЕ защищает от повторов
    # (для этого есть store.already_notified), зато рушит обещание "за сутки".
    # Худший запас у менеджера = window_hours_min минус этот интервал: при скане
    # раз в 24ч и запасе 24ч лот может прийти за час до конца приёма.
    poll_interval_minutes: int = 1440

    # Время ежедневного скана по Астане, "ЧЧ:ММ". Работает, когда интервал >= суток.
    # Без него скан привязан к моменту запуска: сервер перезагрузился ночью после
    # сбоя питания — и все сканы навсегда переехали на ночь.
    daily_scan_at: str = "09:00"

    # Слать сводку даже когда ничего не найдено.
    # Это не отчётность, а датчик жизни: при запасе 48ч пустая пятница — норма,
    # поэтому молчание сломанного сервера неотличимо от молчания спокойного дня.
    # Пропала утренняя сводка — значит мониторинг умер, а не лотов нет.
    daily_report: bool = True

    def applications_ok(self, count: int) -> bool:
        """Проходит ли лот по числу поданных заявок.

        Базовое правило — не больше max_applications (0 = только нулевая
        конкуренция). Если задан min_competition, проходят и лоты с числом
        заявок >= min_competition. Так ловится "0 и 3+" с отсечением 1-2:
        ноль — никто не заметил, 3+ — настоящие торги, а 1-2 заявки часто
        означают заранее подобранного поставщика.
        """
        if count <= self.max_applications:
            return True
        if self.min_competition is not None and count >= self.min_competition:
            return True
        return False

    def is_competition(self, count) -> bool:
        """Лот верхнего диапазона (открытая конкуренция) — идёт в отдельный бот.

        True только когда задан min_competition и заявок не меньше него.
        Нижний диапазон (0 / <= max_applications) сюда не попадает.
        """
        return (
            self.min_competition is not None
            and count is not None
            and count >= self.min_competition
        )

    def applications_desc(self) -> str:
        """Человекочитаемое описание правила отбора по числу заявок.

        Для heartbeat и подобных сообщений — чтобы текст совпадал с тем, что
        реально проверяет applications_ok.
        """
        if self.min_competition is None:
            return f"≤ {self.max_applications}"
        if self.max_applications == 0:
            return f"0 или ≥ {self.min_competition}"
        return f"≤ {self.max_applications} или ≥ {self.min_competition}"

    def masked(self) -> dict:
        """Версия для отдачи в браузер: секреты не уходят на клиент в открытом виде."""
        data = asdict(self)
        for key in ("goszakup_token", "telegram_bot_token", "competition_bot_token",
                    "bin_bot_token", "sales_bot_token"):
            data[key] = _mask(data[key])
        return data


def _mask(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "•" * len(secret)
    return f"{secret[:4]}{'•' * 12}{secret[-4:]}"


def load() -> Settings:
    if not SETTINGS_PATH.exists():
        return Settings()
    raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    known = {f.name for f in Settings.__dataclass_fields__.values()}
    return Settings(**{k: v for k, v in raw.items() if k in known})


def save(settings: Settings) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    # На Windows chmod почти ничего не значит, но на POSIX закрываем файл от чужих.
    if os.name != "nt":
        SETTINGS_PATH.chmod(0o600)


def update(**changes) -> Settings:
    """Обновляет только переданные поля. Пустая строка для секрета = 'не менять'."""
    settings = load()
    for key, value in changes.items():
        if value is None:
            continue
        if key in ("goszakup_token", "telegram_bot_token", "competition_bot_token",
                   "bin_bot_token", "sales_bot_token") and isinstance(value, str) and value.strip() == "":
            continue
        setattr(settings, key, value)
    save(settings)
    return settings


def load_or_die() -> Settings:
    """Настройки с проверкой, что монитору есть с чем работать."""
    settings = load()
    missing = [
        label
        for label, value in (
            ("токен площадки", settings.goszakup_token),
            ("токен Telegram-бота", settings.telegram_bot_token),
            ("Chat ID", settings.telegram_chat_id),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Не заполнено: " + ", ".join(missing) + ". Откройте http://127.0.0.1:8765"
        )
    return settings
