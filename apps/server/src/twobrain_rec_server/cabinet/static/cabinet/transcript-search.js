/*
 * Поиск по тексту расшифровки на странице встречи.
 *
 * Работает только с текстом, который уже есть на странице: серверу ничего не
 * отправляется. Разметку расшифровки скрипт не меняет (страница сравнивает её
 * при обновлении), поэтому совпадения подсвечиваются через CSS Custom Highlight
 * API, а без него остаются счётчик и переход к совпадению.
 * Видимые строки без буквы «ё» (правило кабинета).
 */
(() => {
  const tr = (key, fallback, vars) => (window.grafT ? window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
  const HIGHLIGHT_ALL = 'transcript-search';
  const HIGHLIGHT_CURRENT = 'transcript-search-current';

  // Одинаковая длина строки до и после приведения, чтобы смещения совпадений
  // оставались верными. «ё» и «е» считаем одной буквой.
  const fold = (value) => Array.from(value, (char) => {
    const lower = char.toLowerCase();
    return lower.length === char.length ? lower.replace('ё', 'е') : char;
  }).join('');

  const canHighlight = () => typeof Highlight === 'function'
    && typeof CSS !== 'undefined' && CSS.highlights;

  const clearHighlights = () => {
    if (!canHighlight()) return;
    CSS.highlights.delete(HIGHLIGHT_ALL);
    CSS.highlights.delete(HIGHLIGHT_CURRENT);
  };

  const init = (form) => {
    if (form.dataset.transcriptSearchReady === 'true') return;
    form.dataset.transcriptSearchReady = 'true';
    const input = form.querySelector('[data-transcript-search-input]');
    const count = form.querySelector('[data-transcript-search-count]');
    const previous = form.querySelector('[data-transcript-search-prev]');
    const next = form.querySelector('[data-transcript-search-next]');
    const panel = form.closest('[data-detail-panel]') || form.parentElement;
    if (!input || !panel) return;
    let matches = [];
    let index = 0;

    const transcript = () => panel.querySelector('[data-playback-transcript]');
    const available = () => {
      const node = transcript();
      return !!node && !node.hidden && !!node.querySelector('[data-transcript-turn]');
    };

    const collect = (query) => {
      const root = transcript();
      if (!root || root.hidden || !query) return [];
      const needle = fold(query);
      const found = [];
      root.querySelectorAll('[data-transcript-turn] .text').forEach((block) => {
        const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
          const node = walker.currentNode;
          const haystack = fold(node.textContent);
          let from = haystack.indexOf(needle);
          while (from !== -1) {
            const range = document.createRange();
            range.setStart(node, from);
            range.setEnd(node, from + needle.length);
            found.push(range);
            from = haystack.indexOf(needle, from + needle.length);
          }
        }
      });
      return found;
    };

    const paint = () => {
      clearHighlights();
      if (!canHighlight() || !matches.length) return;
      CSS.highlights.set(HIGHLIGHT_ALL, new Highlight(...matches));
      CSS.highlights.set(HIGHLIGHT_CURRENT, new Highlight(matches[index]));
    };

    const report = () => {
      const query = input.value.trim();
      previous.disabled = next.disabled = matches.length < 2;
      if (!query) count.textContent = '';
      else if (!matches.length) count.textContent = tr('common.search_nothing', 'Ничего не найдено');
      else count.textContent = tr('common.search_match_of', '{current} из {total}', { current: index + 1, total: matches.length });
      input.setAttribute('aria-invalid', String(!!query && !matches.length));
    };

    const reveal = () => {
      const range = matches[index];
      const target = range && (range.startContainer.parentElement || range.startContainer);
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ block: 'center', inline: 'nearest' });
      }
    };

    const search = ({ keepIndex = false, scroll = true } = {}) => {
      matches = collect(input.value.trim());
      index = keepIndex ? Math.min(index, Math.max(matches.length - 1, 0)) : 0;
      paint();
      report();
      if (scroll && matches.length) reveal();
    };

    const step = (delta) => {
      if (!matches.length) return;
      index = (index + delta + matches.length) % matches.length;
      paint();
      report();
      reveal();
    };

    const sync = () => {
      const visible = available();
      // Присваиваем только при смене: повторная запись атрибута снова запустила бы наблюдатель.
      if (form.hidden === visible) form.hidden = !visible;
      if (form.hidden && matches.length) { matches = []; clearHighlights(); report(); }
    };

    input.addEventListener('input', () => search());
    form.addEventListener('submit', (event) => event.preventDefault());
    previous.addEventListener('click', () => step(-1));
    next.addEventListener('click', () => step(1));
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        step(event.shiftKey ? -1 : 1);
      } else if (event.key === 'Escape' && input.value) {
        event.preventDefault();
        event.stopPropagation();
        input.value = '';
        search();
      }
    });

    // Расшифровка может обновиться, пока обработка не завершена: ищем заново.
    let queued = false;
    const refresh = () => {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(() => {
        queued = false;
        if (!form.isConnected) { observer.disconnect(); clearHighlights(); return; }
        sync();
        if (input.value.trim()) search({ keepIndex: true, scroll: false });
      });
    };
    // Правки самой строки поиска (счётчик, подсказки) не считаем: иначе они зациклили бы поиск.
    const observer = new MutationObserver((records) => {
      if (records.some((record) => !form.contains(record.target))) refresh();
    });
    observer.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'] });
    sync();
  };

  const initAll = () => document.querySelectorAll('[data-transcript-search]').forEach(init);

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initAll);
  else initAll();
  document.addEventListener('htmx:afterSettle', initAll);
  window.GRAFTranscriptSearch = Object.freeze({ init: initAll });
})();
