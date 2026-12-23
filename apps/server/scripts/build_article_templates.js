// Builds the Word templates of the search articles into static/public.
// The docx package is not a project dependency: npm install docx@9 in a temporary
// folder, then NODE_PATH=<folder>/node_modules node scripts/build_article_templates.js src/twobrain_rec_server/public/static/public
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType,
  AlignmentType, BorderStyle, TableLayoutType, PageOrientation, ShadingType, HeadingLevel, PageBreak, LevelFormat,
} = require("docx");

const out = process.argv[2];
const FONT = "Times New Roman";
const MM = 56.7;
let PAGE_WIDTH = Math.round((210 - 20 - 10) * MM); // A4 minus 20 mm left and 10 mm right fields

const p = (text, opts = {}) => new Paragraph({
  alignment: opts.align,
  spacing: { after: opts.after ?? 120 },
  keepNext: opts.keepNext,
  children: [].concat(text).map((t) => (typeof t === "string" ? new TextRun({ text: t, bold: opts.bold, italics: opts.italics }) : t)),
});
const b = (text) => new TextRun({ text, bold: true });
const h1 = (text) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(text)] });
const h2 = (text) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(text)] });
const title = (text) => new Paragraph({ heading: HeadingLevel.TITLE, alignment: AlignmentType.CENTER, children: [new TextRun(text)] });
const note = (text) => p(new TextRun({ text, italics: true, size: 22, color: "555555" }));
const pageBreak = () => new Paragraph({ children: [new PageBreak()] });
let listInstance = 0;
const newList = () => { listInstance += 1; };
const li = (text, ref = "bullets") => new Paragraph({
  numbering: { reference: ref === "numbers" ? `numbers${listInstance}` : ref, level: 0 }, spacing: { after: 60 },
  children: [].concat(text).map((t) => (typeof t === "string" ? new TextRun(t) : t)),
});

const border = { style: BorderStyle.SINGLE, size: 4, color: "808080" };
const borders = { top: border, bottom: border, left: border, right: border };
function table(widthsMm, rows, { header = true } = {}) {
  const widths = widthsMm.map((w) => Math.round(w * MM));
  const scale = PAGE_WIDTH / widths.reduce((a, c) => a + c, 0);
  const dxa = widths.map((w) => Math.floor(w * scale));
  dxa[dxa.length - 1] += PAGE_WIDTH - dxa.reduce((a, c) => a + c, 0);
  return new Table({
    width: { size: PAGE_WIDTH, type: WidthType.DXA },
    layout: TableLayoutType.FIXED,
    columnWidths: dxa,
    rows: rows.map((cells, r) => new TableRow({
      tableHeader: header && r === 0,
      children: cells.map((text, c) => new TableCell({
        width: { size: dxa[c], type: WidthType.DXA },
        borders,
        shading: header && r === 0 ? { type: ShadingType.CLEAR, fill: "EDEDED", color: "auto" } : undefined,
        margins: { top: 60, bottom: 60, left: 100, right: 100 },
        children: [new Paragraph({ children: [new TextRun({ text: text || " ", bold: header && r === 0, size: 24 })] })],
      })),
    })),
  });
}
const gap = () => p("", { after: 60 });

function doc(children, { landscape = false } = {}) {
  children = children.filter(Boolean);
  return new Document({
    creator: "Редакция GRAF",
    styles: {
      default: { document: { run: { font: FONT, size: 26 } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", run: { font: FONT, size: 30, bold: true }, paragraph: { spacing: { before: 0, after: 200 }, keepNext: true } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 28, bold: true }, paragraph: { spacing: { before: 240, after: 120 }, keepNext: true, outlineLevel: 0 } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 26, bold: true }, paragraph: { spacing: { before: 200, after: 100 }, keepNext: true, outlineLevel: 1 } },
      ],
    },
    numbering: {
      config: [
        { reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 567, hanging: 283 } } } }] },
        ...Array.from({ length: 20 }, (_, i) => ({ reference: `numbers${i + 1}`, levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 567, hanging: 340 } } } }] })),
      ],
    },
    sections: [{
      properties: { page: { size: { width: 11906, height: 16838, orientation: landscape ? PageOrientation.LANDSCAPE : PageOrientation.PORTRAIT }, margin: { top: Math.round(20 * MM), bottom: Math.round(20 * MM), left: Math.round(20 * MM), right: Math.round(10 * MM) } } },
      children,
    }],
  });
}

const FOOT = "Шаблон подготовила редакция GRAF (rec.2brain.pro). Можно свободно копировать и менять под свою организацию.";

// ---------- Протокол совещания ----------
const protocol = doc([
  note("Как пользоваться: страница 1 — краткая форма, страница 2 — полная, страница 3 — заполненный пример. Текст в квадратных скобках замените своим."),
  p("[Наименование организации]", { align: AlignmentType.CENTER, bold: true }),
  title("ПРОТОКОЛ"),
  p("[дд.мм.гггг]          № [номер]", { align: AlignmentType.CENTER }),
  p("[Место составления]", { align: AlignmentType.CENTER }),
  p(b("[Заголовок: совещание о чём]"), { align: AlignmentType.CENTER, after: 240 }),
  p([b("Председатель: "), "[Фамилия И. О.]"]),
  p([b("Секретарь: "), "[Фамилия И. О.]"]),
  p([b("Присутствовали: "), "[Фамилия И. О., должность; …]"]),
  h1("Повестка дня"),
  (newList(), null),
  li("[Вопрос 1]", "numbers"),
  li("[Вопрос 2]", "numbers"),
  h1("Решили"),
  table([10, 80, 40, 30], [["№", "Решение или поручение", "Ответственный", "Срок"], ["1", "", "", ""], ["2", "", "", ""], ["3", "", "", ""]]),
  h1("Открытые вопросы"),
  li("[Что не решили и кто вернётся к вопросу]"),
  gap(),
  p("Председатель                    [подпись]                    [И. О. Фамилия]"),
  p("Секретарь                         [подпись]                    [И. О. Фамилия]"),
  pageBreak(),
  p("[Наименование организации]", { align: AlignmentType.CENTER, bold: true }),
  title("ПРОТОКОЛ"),
  p("[дд.мм.гггг]          № [номер]", { align: AlignmentType.CENTER }),
  p("[Место составления]", { align: AlignmentType.CENTER }),
  p(b("[Заголовок: совещание о чём]"), { align: AlignmentType.CENTER, after: 240 }),
  p([b("Председатель: "), "[Фамилия И. О.]"]),
  p([b("Секретарь: "), "[Фамилия И. О.]"]),
  p([b("Присутствовали: "), "[Фамилия И. О., должность; …]"]),
  p([b("Приглашённые: "), "[Фамилия И. О., организация, должность]"]),
  h1("Повестка дня"),
  (newList(), null),
  li("[Вопрос 1]. Докладчик [Фамилия И. О.]", "numbers"),
  li("[Вопрос 2]. Докладчик [Фамилия И. О.]", "numbers"),
  h1("1. [Вопрос 1]"),
  p([b("СЛУШАЛИ: "), "[Фамилия И. О.] — [кратко, о чём доклад]."]),
  p([b("ВЫСТУПИЛИ: "), "[Фамилия И. О.] — [предложение или возражение]."]),
  p([b("РЕШИЛИ: ")]),
  (newList(), null),
  li("[Решение]. Ответственный [Фамилия И. О.], срок [дата].", "numbers"),
  h1("2. [Вопрос 2]"),
  p([b("СЛУШАЛИ: "), "[…]"]),
  p([b("ВЫСТУПИЛИ: "), "[…]"]),
  p([b("РЕШИЛИ: "), "[…]"]),
  gap(),
  p("Председатель                    [подпись]                    [И. О. Фамилия]"),
  p("Секретарь                         [подпись]                    [И. О. Фамилия]"),
  pageBreak(),
  note("Пример заполнения. Компания, люди и обстоятельства вымышлены."),
  p("ООО «Ромашка»", { align: AlignmentType.CENTER, bold: true }),
  title("ПРОТОКОЛ"),
  p("14.12.2026          № 12", { align: AlignmentType.CENTER }),
  p("Москва", { align: AlignmentType.CENTER }),
  p(b("совещания о запуске доставки в Казань"), { align: AlignmentType.CENTER, after: 240 }),
  p([b("Председатель: "), "Смирнова Е. А., коммерческий директор"]),
  p([b("Секретарь: "), "Ким Д. В."]),
  p([b("Присутствовали: "), "Орлов П. С., руководитель логистики; Ильина М. Р., руководитель поддержки; Захаров А. Н., маркетолог"]),
  h1("Повестка дня"),
  (newList(), null),
  li("Дата запуска доставки в Казань. Докладчик Орлов П. С.", "numbers"),
  li("Подготовка службы поддержки. Докладчик Ильина М. Р.", "numbers"),
  h1("1. Дата запуска доставки"),
  p([b("СЛУШАЛИ: "), "Орлов П. С. — склад партнёра готов принимать товар с 12 января, договор подписан."]),
  p([b("ВЫСТУПИЛИ: "), "Захаров А. Н. — предложил начать 19 января, чтобы успеть подготовить рекламу."]),
  p([b("РЕШИЛИ: ")]),
  (newList(), null),
  li("Запустить доставку в Казань 19.01.2027. Ответственный Орлов П. С.", "numbers"),
  li("Подготовить рекламную кампанию к 16.01.2027. Ответственный Захаров А. Н.", "numbers"),
  h1("2. Подготовка службы поддержки"),
  p([b("СЛУШАЛИ: "), "Ильина М. Р. — для звонков из Казани нужен ещё один оператор."]),
  p([b("РЕШИЛИ: ")]),
  (newList(), null),
  li("Подготовить сценарии ответов о сроках доставки до 15.01.2027. Ответственный Ильина М. Р.", "numbers"),
  li("Вопрос о найме оператора не решён: бюджет не согласован. Вернуться к нему на следующем совещании.", "numbers"),
  gap(),
  p("Председатель                    [подпись]                    Е. А. Смирнова"),
  p("Секретарь                         [подпись]                    Д. В. Ким"),
  gap(),
  note(FOOT),
]);

// ---------- Повестка совещания ----------
const agenda = doc([
  note("Как пользоваться: страница 1 — форма, страница 2 — пример и текст приглашения. Текст в квадратных скобках замените своим."),
  title("Повестка совещания"),
  p([b("Тема: "), "[о чём совещание]"]),
  p([b("Цель: "), "[какое решение нужно принять к концу встречи]"]),
  p([b("Дата и время: "), "[дд.мм.гггг, чч:мм–чч:мм, часовой пояс]"]),
  p([b("Место или ссылка: "), "[переговорная или ссылка на звонок]"]),
  p([b("Ведущий: "), "[Фамилия И. О.]"]),
  p([b("Ведёт протокол: "), "[Фамилия И. О.]"]),
  p([b("Участники: "), "[Фамилия И. О., роль; …]"]),
  h1("Вопросы"),
  table([10, 60, 35, 20, 45], [
    ["№", "Вопрос", "Докладчик", "Минут", "Что нужно решить"],
    ["1", "", "", "", ""], ["2", "", "", "", ""], ["3", "", "", "", ""], ["4", "Итоги: решения, ответственные, сроки", "Ведущий", "5", "Зачитать и подтвердить"],
  ]),
  h1("Что подготовить заранее"),
  li("[Документ или цифры, которые участники читают до встречи]"),
  pageBreak(),
  note("Пример заполнения. Компания, люди и обстоятельства вымышлены."),
  title("Повестка совещания"),
  p([b("Тема: "), "запуск доставки в Казань"]),
  p([b("Цель: "), "утвердить дату запуска и распределить подготовку"]),
  p([b("Дата и время: "), "14.12.2026, 11:00–11:45 по Москве"]),
  p([b("Место или ссылка: "), "переговорная «Север» и ссылка на звонок в приглашении"]),
  p([b("Ведущий: "), "Смирнова Е. А."]),
  p([b("Ведёт протокол: "), "Ким Д. В."]),
  p([b("Участники: "), "Орлов П. С. (логистика), Ильина М. Р. (поддержка), Захаров А. Н. (маркетинг)"]),
  h1("Вопросы"),
  table([10, 60, 35, 20, 45], [
    ["№", "Вопрос", "Докладчик", "Минут", "Что нужно решить"],
    ["1", "Готовность склада партнёра", "Орлов П. С.", "10", "Можно ли начать в январе"],
    ["2", "Дата запуска и реклама", "Захаров А. Н.", "15", "Утвердить дату"],
    ["3", "Нагрузка на поддержку", "Ильина М. Р.", "10", "Нужен ли ещё оператор"],
    ["4", "Итоги: решения, ответственные, сроки", "Смирнова Е. А.", "5", "Зачитать и подтвердить"],
  ]),
  h1("Что подготовить заранее"),
  li("Орлов П. С. — условия договора со складом"),
  li("Ильина М. Р. — число обращений по Москве за ноябрь"),
  h1("Текст приглашения"),
  p("Коллеги, 14 декабря в 11:00 по Москве обсуждаем запуск доставки в Казань. К концу встречи нужно утвердить дату запуска и решить, нанимаем ли ещё одного оператора поддержки. Повестка во вложении, займёт 45 минут. Павел, пришлите, пожалуйста, условия договора со складом до 13 декабря."),
  gap(),
  note(FOOT),
]);

// ---------- План поручений ----------
PAGE_WIDTH = Math.round((297 - 20 - 10) * MM);
const orders = doc([
  note("Как пользоваться: ведите одну таблицу на все совещания. Новые поручения добавляйте снизу, выполненные не удаляйте, а отмечайте статусом."),
  title("Контроль поручений по итогам совещаний"),
  p([b("Подразделение: "), "[название]"]),
  p([b("Ведёт: "), "[Фамилия И. О.]"]),
  table([10, 22, 55, 30, 22, 22, 30], [
    ["№", "Протокол", "Поручение", "Ответственный", "Срок", "Статус", "Комментарий"],
    ["1", "", "", "", "", "", ""], ["2", "", "", "", "", "", ""], ["3", "", "", "", "", "", ""], ["4", "", "", "", "", "", ""],
  ]),
  p(""),
  p([b("Статусы: "), "в работе; выполнено; перенесено (новый срок в комментарии); снято (кем и когда)."]),
  pageBreak(),
  note("Пример заполнения. Компания, люди и обстоятельства вымышлены."),
  title("Контроль поручений по итогам совещаний"),
  p([b("Подразделение: "), "коммерческая служба ООО «Ромашка»"]),
  p([b("Ведёт: "), "Ким Д. В."]),
  table([10, 22, 55, 30, 22, 22, 30], [
    ["№", "Протокол", "Поручение", "Ответственный", "Срок", "Статус", "Комментарий"],
    ["1", "№ 12 от 14.12", "Подготовить рекламную кампанию для Казани", "Захаров А. Н.", "16.01.2027", "в работе", ""],
    ["2", "№ 12 от 14.12", "Сценарии ответов о сроках доставки", "Ильина М. Р.", "15.01.2027", "выполнено", "Сдано 12.01"],
    ["3", "№ 13 от 21.12", "Сверить остатки на складе партнёра", "Орлов П. С.", "28.12.2026", "перенесено", "Новый срок 11.01.2027: склад закрыт на праздники"],
    ["4", "№ 13 от 21.12", "Найм оператора поддержки", "не назначен", "не назначен", "в работе", "Ждём решения по бюджету"],
  ]),
  gap(),
  note(FOOT),
], { landscape: true });

const files = {
  "graf-protokol-soveshchaniya-obrazec.docx": protocol,
  "graf-povestka-soveshchaniya-shablon.docx": agenda,
  "graf-kontrol-poruchenij-soveshchaniya.docx": orders,
};
(async () => {
  for (const [name, d] of Object.entries(files)) {
    fs.writeFileSync(path.join(out, name), await Packer.toBuffer(d));
    console.log(name);
  }
})();
