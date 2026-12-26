// This workspace is local. Never put cue text or file names in URLs, HTML or storage.
(() => {
  const el = id => document.getElementById(id);
  const file = el('subtitle-file');
  const duration = el('video-length');
  const platform = el('chapter-format');
  const check = el('chapter-check');
  const copyChapters = el('copy-chapters');
  const message = el('subtitle-message');
  let cues = [];
  let selection = 0;
  let copyId = 0;
  let copying = false;

  function seconds(value) {
    const match = /^(?:(\d{1,3}):)?(\d{1,2}):([0-5]\d)$/.exec(value);
    if (!match || (match[1] && Number(match[2]) >= 60)) return NaN;
    return Number(match[1] || 0) * 3600 + Number(match[2]) * 60 + Number(match[3]);
  }

  function time(total, hours = false) {
    const pad = n => String(n).padStart(2, '0');
    const h = Math.floor(total / 3600);
    return (hours || h ? pad(h) + ':' : '') + pad(Math.floor(total / 60) % 60) + ':' + pad(total % 60);
  }

  const timing = /^((?:\d{1,3}:)?\d{1,2}:\d{2})[,.](\d{3})\s+-->\s+((?:\d{1,3}:)?\d{1,2}:\d{2})[,.](\d{3})(?:\s.*)?$/;

  function parse(source) {
    const rows = [];
    const decoder = document.createElement('textarea');
    function decodeReference(reference) {
      // Only a single character reference reaches the HTML parser, never cue markup.
      decoder.innerHTML = reference;
      return decoder.value === '\u00a0' ? ' ' : decoder.value;
    }
    for (const block of source.replace(/\r\n?/g, '\n').trim().split(/\n[ \t]*\n+/)) {
      const lines = block.trim().split('\n');
      if (/^(WEBVTT|NOTE|STYLE|REGION)(\s|$)/.test(lines[0])) {
        if (lines.some(line => timing.test(line.trim()))) throw Error('Отделите заголовок или комментарий VTT пустой строкой от реплик.');
        continue;
      }
      if (!timing.test(lines[0])) lines.shift(); // optional cue identifier
      const match = timing.exec(lines.shift());
      // Only the header sets the timing. Until the next blank line even a quoted range is text.
      if (!match) throw Error('Проверьте формат меток и пустые строки между репликами.');
      const start = seconds(match[1]);
      const end = seconds(match[3]);
      if (!(end * 1000 + Number(match[4]) > start * 1000 + Number(match[2]))) throw Error('Проверьте время начала и конца реплик.');
      const text = lines.join(' ').replace(/<v(?:\.[^ <>]+)? ([^<>]+)>/gi, '$1: ')
        .replace(/<\/?(?:b|i|u|font|c|v|ruby|rt|lang)\b[^<>]*>|<[\d:.]+>/gi, '')
        .replace(/&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);/g, decodeReference).trim();
      if (!text) continue;
      rows.push({start, text, title: text.slice(0, 120), selected: false});
      if (rows.length > 5000) throw Error('Разделите файл на части до 5 000 реплик.');
    }
    if (!rows.length) throw Error('В файле нет реплик. Выберите субтитры SRT или VTT.');
    return rows;
  }

  function stamp(start) {
    const node = document.createElement('time');
    node.textContent = time(start);
    return node;
  }

  function reset() {
    selection++;
    cues = [];
    file.value = '';
    duration.value = '';
    platform.selectedIndex = 0;
    el('with-time').checked = false;
    el('subtitle-cues').replaceChildren();
    el('chapter-list').replaceChildren();
    el('subtitle-result').hidden = el('subtitle-clear').hidden = true;
    message.textContent = check.textContent = '';
    message.removeAttribute('data-warning');
    clearCopy();
  }

  function show(rows, demo = false) {
    cues = rows;
    const list = document.createDocumentFragment();
    for (const cue of cues) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = cue.selected;
      box.onchange = () => { cue.selected = box.checked; editChapters(); };
      label.append(box, stamp(cue.start), document.createTextNode(cue.text));
      list.append(label);
    }
    el('subtitle-cues').replaceChildren(list);
    el('subtitle-result').hidden = el('subtitle-clear').hidden = false;
    message.textContent = demo ? 'Пример на ролике GRAF. Отметьте 00:08 и проверьте первую главу.' : `Готово. Реплик: ${cues.length}.`;
    editChapters();
  }

  function editChapters() {
    const list = el('chapter-list');
    list.replaceChildren();
    for (const cue of cues.filter(c => c.selected)) {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'text';
      input.maxLength = 120;
      input.autocomplete = 'off';
      input.spellcheck = false;
      input.value = cue.title;
      input.setAttribute('aria-label', `Название главы ${time(cue.start)}`);
      input.oninput = () => { cue.title = input.value; validate(); };
      label.append(stamp(cue.start), input);
      list.append(label);
    }
    validate();
  }

  function validate() {
    clearCopy();
    const chapters = cues.filter(c => c.selected);
    const youtube = platform.value === 'YouTube';
    const length = seconds(duration.value.trim());
    check.toggleAttribute('data-warning', true);
    copyChapters.disabled = true;
    let issue = '';
    if (!chapters.length) issue = 'Отметьте реплики, с которых начинаются главы.';
    else if (chapters.some(c => !c.title.trim())) issue = 'Укажите название каждой главы.';
    else if (chapters.some((c,i) => i && c.start <= chapters[i-1].start)) issue = 'Выберите метки по возрастанию, без повторов в одной секунде.';
    else if (duration.value && !(length > chapters.at(-1).start)) issue = 'Укажите длину видео в формате ММ:СС или ЧЧ:ММ:СС. Она должна быть больше последней метки.';
    if (issue) { check.textContent = issue; return; }
    copyChapters.disabled = false; // A draft can be copied even if the platform might reject it.
    if (chapters[0].start !== 0) issue = 'Для глав нужна первая метка 00:00. Добавьте ее в описание перед списком.';
    else if (chapters.length < (youtube ? 3 : 2)) issue = youtube ? 'Для YouTube нужно хотя бы три главы.' : 'Для RUTUBE нужно хотя бы две главы.';
    else if (youtube) {
      for (const [i, cue] of chapters.entries()) {
        const span = (chapters[i+1]?.start ?? length) - cue.start;
        if (span < 10) { issue = `Глава ${time(cue.start)} длится ${span} с. Для YouTube нужно хотя бы 10 с.`; break; }
      }
      if (!issue && !duration.value) issue = 'Укажите длину видео, чтобы проверить последнюю главу.';
    }
    check.toggleAttribute('data-warning', Boolean(issue));
    check.textContent = issue || (youtube ? 'Порядок меток и длина всех глав подходят для YouTube.' : 'Формат ЧЧ:ММ:СС. Длительность глав сверьте с правилами RUTUBE ниже.');
  }

  function clearCopy() {
    copyId++;
    el('manual-copy').hidden = true;
    el('manual-copy').value = el('copy-result').textContent = '';
  }

  async function copy(value, success) {
    if (copying) {
      clearCopy();
      el('copy-result').textContent = 'Дождитесь завершения копирования и нажмите еще раз.';
      return;
    }
    copying = true;
    clearCopy();
    const active = copyId;
    try {
      await navigator.clipboard.writeText(value);
      if (copyId === active) el('copy-result').textContent = success;
    } catch {
      if (copyId !== active) return;
      const fallback = el('manual-copy');
      fallback.hidden = false;
      fallback.value = value;
      fallback.select();
      el('copy-result').textContent = 'Браузер не разрешил копирование. Скопируйте выделенный текст вручную.';
    } finally {
      copying = false;
    }
  }

  file.onchange = async () => {
    const input = file.files[0];
    if (!input) return;
    file.value = '';
    const active = ++selection;
    try {
      if (!/\.(srt|vtt)$/i.test(input.name) || input.size > 2000000) throw Error('Выберите файл SRT или VTT до 2 МБ.');
      const data = await input.arrayBuffer();
      if (active !== selection) return;
      const rows = parse(new TextDecoder('utf-8', {fatal:true}).decode(data));
      reset();
      show(rows);
    } catch (error) {
      if (active !== selection) return;
      message.toggleAttribute('data-warning', true);
      message.textContent = error.constructor === Error ? error.message : 'Не удалось прочитать субтитры. Сохраните файл в UTF-8.';
      if (cues.length) message.textContent += ' Ниже остался предыдущий результат.';
    }
  };
  el('subtitle-demo').onclick = () => {
    reset();
    duration.value = '01:12';
    const example = el('youtube-text').querySelector('pre').textContent.trim().split('\n').map(line => {
      const [start, ...words] = line.split(' ');
      const text = words.join(' ');
      return {start: seconds(start), text, title:text, selected:true};
    });
    example.splice(1, 0, {start:8, text:'Загрузка файла', title:'Загрузка файла', selected:false});
    show(example, true);
  };
  el('with-time').onchange = clearCopy;
  duration.oninput = platform.onchange = validate;
  el('subtitle-clear').onclick = () => { reset(); file.focus(); };
  const text = () => cues.map(c => (el('with-time').checked ? time(c.start) + ' ' : '') + c.text).join('\n');
  el('copy-text').onclick = () => copy(text(), 'Текст скопирован.');
  el('save-text').onclick = () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text()], {type:'text/plain;charset=utf-8'}));
    link.download = 'subtitles.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  el('copy-chapters').onclick = () => {
    const rutube = platform.value === 'RUTUBE';
    const lines = cues.filter(c => c.selected).map(c => time(c.start, rutube) + (rutube ? ' - ' : ' ') + c.title.trim());
    copy(lines.join('\n'), 'Главы скопированы.');
  };
  el('share-tool').onclick = () => copy(document.querySelector('link[rel=canonical]').href + '#subtitles', 'Ссылка скопирована. В ней нет вашего текста.');
  window.addEventListener('pagehide', reset);
  el('subtitle-workspace').hidden = false;
})();
