"""Builds the Excel files of the search articles into static/public.

Run from apps/server: .venv/bin/python scripts/build_article_spreadsheets.py src/twobrain_rec_server/public/static/public
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

HEAD = ["№", "Дата", "Основание", "Поручение", "Ответственный", "Срок", "Новый срок", "Исполнено", "Состояние", "Дней до срока"]
WIDTHS = [5, 12, 30, 48, 20, 12, 12, 12, 24, 14]
FIRST = 4  # first data row: B1 holds the report date, row 3 the header
DUE = "IF(G{r}<>\"\",G{r},F{r})"
STATE = (
    "=IF(D{r}=\"\",\"\",IF(H{r}=\"\",IF($B$1>" + DUE + ",\"просрочено\",\"в работе\"),"
    "IF(H{r}>" + DUE + ",\"исполнено с опозданием\",IF(G{r}<>\"\",\"исполнено с продлением\",\"исполнено в срок\"))))"
)
DAYS = "=IF(OR(D{r}=\"\",H{r}<>\"\"),\"\"," + DUE + "-$B$1)"
STATES = ["исполнено в срок", "исполнено с продлением", "исполнено с опозданием", "просрочено", "в работе"]

D = date
EXAMPLE = [
    (D(2026, 12, 14), "Протокол № 12, п. 1", "Подготовить рекламную кампанию для Казани", "Захаров А. Н.", D(2027, 1, 16), None, D(2027, 1, 15)),
    (D(2026, 12, 14), "Протокол № 12, п. 2", "Подготовить сценарии ответов о сроках доставки", "Ильина М. Р.", D(2027, 1, 15), None, D(2027, 1, 12)),
    (D(2026, 12, 21), "Протокол № 13, п. 2", "Сверить остатки на складе партнёра", "Орлов П. С.", D(2026, 12, 28), D(2027, 1, 11), D(2027, 1, 11)),
    (D(2026, 12, 24), "Протокол № 31, п. 1.2", "Представить на подпись договор с курьерской службой", "Орлов П. С.", D(2026, 12, 29), None, D(2026, 12, 29)),
    (D(2026, 12, 24), "Протокол № 31, п. 2.2", "Включить бюджет рекламы в платёжный календарь", "Фролова Н. В.", D(2026, 12, 28), None, D(2026, 12, 30)),
    (D(2027, 1, 14), "Резолюция на письме от 13.01.2027 № 12", "Подготовить предложения по ставке хранения возвратов", "Орлов П. С.", D(2027, 1, 18), D(2027, 1, 25), D(2027, 1, 25)),
    (D(2027, 1, 19), "Устное, подтверждено письмом", "Передать в поддержку схему зон хранения", "Тимофеева О. Л.", D(2027, 1, 22), None, None),
    (D(2027, 1, 20), "Поручение № 3", "Подготовить отчёт о первой неделе доставки", "Орлов П. С.", D(2027, 1, 27), None, D(2027, 1, 27)),
    (D(2027, 1, 26), "Ретроспектива 26.01.2027", "Согласовать с курьерской службой звонок клиенту за час до приезда", "Гусев А. М.", D(2027, 1, 29), None, None),
]


def journal(ws: Worksheet, report_date: object, rows: list[tuple], blank: int) -> None:
    ws["A1"], ws["B1"] = "Дата отчёта", report_date
    ws["B1"].number_format = "DD.MM.YYYY"
    ws["D1"] = "Белые столбцы заполняете вы. «Состояние» и «Дней до срока» считает таблица от даты в ячейке B1."
    for col, (name, width) in enumerate(zip(HEAD, WIDTHS, strict=True), start=1):
        cell = ws.cell(row=FIRST - 1, column=col, value=name)
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="EDEDED")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[cell.column_letter].width = width
    for i in range(len(rows) + blank):
        r = FIRST + i
        if i < len(rows):
            given, basis, text, owner, due, new_due, done = rows[i]
            for col, value in zip((1, 2, 3, 4, 5, 6, 7, 8), (i + 1, given, basis, text, owner, due, new_due, done), strict=True):
                ws.cell(row=r, column=col, value=value)
        ws.cell(row=r, column=9, value=STATE.format(r=r))
        ws.cell(row=r, column=10, value=DAYS.format(r=r))
        for col in (2, 6, 7, 8):
            ws.cell(row=r, column=col).number_format = "DD.MM.YYYY"
        for col in (3, 4):
            ws.cell(row=r, column=col).alignment = Alignment(wrap_text=True, vertical="top")
    last = FIRST + len(rows) + blank - 1
    area = f"I{FIRST}:J{last}"
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'$I{FIRST}="просрочено"'], fill=PatternFill("solid", bgColor="F4C7C3")))
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'AND($I{FIRST}="в работе",$J{FIRST}<=2)'], fill=PatternFill("solid", bgColor="FCE8B2")))
    ws.freeze_panes = ws.cell(row=FIRST, column=1)
    ws.auto_filter.ref = f"A{FIRST - 1}:J{last}"


def build_journal(out: Path) -> None:
    wb = Workbook()
    work = wb.active
    work.title = "Журнал"
    journal(work, "=TODAY()", [], 100)
    journal(wb.create_sheet("Пример"), date(2027, 1, 27), EXAMPLE, 0)
    total = wb.create_sheet("Сводка")
    total.append(["Состояние", "Журнал", "Пример"])
    for state in STATES:
        total.append([state, f"=COUNTIF('Журнал'!I:I,\"{state}\")", f"=COUNTIF('Пример'!I:I,\"{state}\")"])
    total.append(["Всего поручений", "=SUM(B2:B6)", "=SUM(C2:C6)"])
    total.append([])
    total.append(["Шаблон подготовила редакция GRAF (rec.2brain.pro). Можно свободно копировать и менять под свою организацию."])
    for cell in total[1]:
        cell.font = Font(bold=True)
    total.column_dimensions["A"].width = 28
    wb.properties.creator = "Редакция GRAF"
    wb.properties.created = wb.properties.modified = datetime(2026, 12, 24)
    wb.save(out / "graf-zhurnal-kontrolya-poruchenij.xlsx")


if __name__ == "__main__":
    build_journal(Path(sys.argv[1]))
