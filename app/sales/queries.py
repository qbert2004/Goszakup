"""GraphQL-запросы и классификация лотов/планов для Модулей 1/2/3/5.

Классификация по данным, которые API отдаёт нашим токеном (проверено интроспекцией):
  * статус закупки   — TrdBuy.refBuyStatusId / RefBuyStatus.nameRu;
  * повторность      — TrdBuy.parentId (ссылка на родительскую закупку);
  * несостоявшаяся   — статус содержит «не состоял»;
  * планы            — Plans -> PlnPoint (refMonthsId = месяц, refPlnPointStatusId = статус).

Счётчик заявок (TrdApp) НЕ используется — закрыт для токена.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

ASTANA = timezone(timedelta(hours=5))

# Статусы, когда идёт приём: 210 Опубликовано · 220 приём заявок · 240 приём ц/п.
RECEIVING_STATUSES = {210, 220, 240}

# Статус ЛОТА 370 = «Закупка не состоялась», 360 = «Закупка состоялась».
# В статусе ОБЪЯВЛЕНИЯ (TrdBuy.RefBuyStatus) значения «не состоялась» НЕТ — там
# только «Завершено» (350), которое покрывает и состоявшиеся, и нет. Поэтому
# несостоявшиеся ловим по лотовому Lots.refLotStatusId, а не по тексту статуса.
FAILED_LOT_STATUS = 370


def deadline_passed(end_date) -> bool:
    """Приём уже закончился? Пустой дедлайн — считаем, что нет (не отсекаем)."""
    if not end_date:
        return False
    return str(end_date) <= datetime.now(ASTANA).strftime("%Y-%m-%d %H:%M:%S")


def failed_too_old(buy: dict, max_days) -> bool:
    """Несостоявшийся лот старше окна свежести (по itogiDatePublic / endDate)?

    max_days=0/None — окна нет (ничего не отсекаем). Нет даты — не отсекаем.
    Нужно, чтобы в ветку «Несостоявшиеся» шли только свежие провалившиеся закупки
    (под них есть смысл готовиться к перезапуску), а не весь годовой архив.
    """
    if not max_days:
        return False
    d = buy.get("itogiDatePublic") or buy.get("endDate")
    if not d:
        return False
    try:
        dt = datetime.strptime(str(d)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    return dt < (datetime.now(ASTANA) - timedelta(days=max_days)).date()

# Страница объявления. old.goszakup убран; основной домен редиректит на новую
# платформу — ссылку держим здесь одной точкой, чтобы поменять, когда выяснится
# формат URL на zakup.gov.kz.
ANNOUNCE_URL = "https://goszakup.gov.kz/ru/announce/index/{id}"


def announce_link(trd_buy_id) -> str:
    return ANNOUNCE_URL.format(id=trd_buy_id)


# Лоты: всё нужное для карточек и классификации одним запросом.
LOTS_QUERY = """
query ($f: LotsFiltersInput, $limit: Int, $after: Int) {
  Lots(filter: $f, limit: $limit, after: $after) {
    id
    lotNumber
    refLotStatusId
    nameRu
    amount
    customerNameRu
    customerBin
    trdBuyId
    pointList
    enstruList
    TrdBuy {
      id
      numberAnno
      startDate
      endDate
      itogiDatePublic
      refBuyStatusId
      refTradeMethodsId
      parentId
      finYear
      RefTradeMethods { nameRu }
      RefBuyStatus { nameRu }
    }
  }
}
"""

# Пункты планов (Модуль 5). refMonthsId -> меню месяцев, refPlnPointStatusId -> «Утверждён».
PLANS_QUERY = """
query ($f: PlansFiltersInput, $limit: Int, $after: Int) {
  Plans(filter: $f, limit: $limit, after: $after) {
    id
    nameRu
    amount
    subjectNameRu
    subjectBiin
    refEnstruCode
    refMonthsId
    plnPointYear
    refTradeMethodsId
    refPlnPointStatusId
    RefMonths { nameRu }
    RefTradeMethods { nameRu }
    RefPlnPointStatus { nameRu }
  }
}
"""


# Договор по закупке (Модуль 4): победитель, сумма, снижение. Второе место закрыто
# (TrdApp недоступен токену) — колонка остаётся пустой.
CONTRACT_BY_BUY = """
query ($f: ContractFiltersInput, $limit: Int) {
  Contract(filter: $f, limit: $limit) {
    id
    trdBuyId
    contractSum
    faktSum
    supplierBiin
    supplierFio
    signDate
    RefContractStatus { nameRu }
    Supplier { nameRu }
  }
}
"""


def _has_parent(buy: dict) -> bool:
    """Есть ли родительская закупка (признак повторной)."""
    pid = buy.get("parentId")
    return bool(pid) and str(pid) not in ("0", "")


def category(lot: dict, year=None) -> str | None:
    """Категория ЛОТА: new | failed | repeat | None.

      * failed — лот не состоялся (Lots.refLotStatusId=370) и ПЕРВИЧНЫЙ (без родителя
                 у закупки). Свежесть задаётся окном по дате итогов в scan_lots.
      * repeat — идёт приём и есть родительская закупка;
      * new    — идёт приём, родителя нет;
      * None   — не интересен (состоялся, отменён, итоги подведены и т.п.).

    Принимает ВЕСЬ лот (не только TrdBuy): признак «не состоялась» — на уровне лота,
    а повторность/приём — на уровне объявления (TrdBuy). `year` не используется:
    площадка отдаёт finYear СПИСКОМ ([2026]/[2027]/несколько лет), и под конец года
    много свежих провалов с бюджетом следующего года — по году их отсекать нельзя,
    актуальность решает окно свежести (failed_too_old по itogiDatePublic).
    """
    buy = lot.get("TrdBuy") or {}
    if lot.get("refLotStatusId") == FAILED_LOT_STATUS:
        return None if _has_parent(buy) else "failed"
    if buy.get("refBuyStatusId") in RECEIVING_STATUSES:
        if deadline_passed(buy.get("endDate")):
            return None  # приём уже закончился (старый/зависший лот) — не показываем
        return "repeat" if _has_parent(buy) else "new"
    return None


def is_approved_plan(point: dict) -> bool:
    """Утверждён ли пункт плана (статус содержит «утвержд»)."""
    name = ((point.get("RefPlnPointStatus") or {}).get("nameRu") or "").lower()
    return "утвержд" in name
