// Server events only. No browser push, sound, toasts or native event forwarding.
(() => {
  const root = document.querySelector('[data-notification-inbox]');
  if (!root) return;
  const bell = root.querySelector('[data-notification-bell]');
  const panel = root.querySelector('[data-notification-panel]');
  const heading = panel.querySelector('h2');
  const dot = root.querySelector('[data-notification-dot]');
  const list = panel.querySelector('[data-notification-items]');
  const status = panel.querySelector('[data-notification-status]');
  const more = panel.querySelector('[data-notification-more]');
  // Keep the inbox outside the scrolling sidebar and the replaceable meeting content.
  document.body.append(panel);
  const sidebarFoot = root.parentElement;
  const mobileNav = root.closest('[data-cabinet-shell]')?.querySelector('.cabinet-mobile-nav');
  const mobileMedia = window.matchMedia('(max-width: 980px)');
  const syncLocation = () => {
    const target = mobileNav && mobileMedia.matches ? mobileNav : sidebarFoot;
    const profile = target.querySelector('[data-profile-menu-root]');
    target.insertBefore(root, profile);
  };
  syncLocation();
  mobileMedia.addEventListener('change', syncLocation);
  const positionPanel = () => {
    const rect = bell.getBoundingClientRect();
    const scale = panel.offsetWidth ? panel.getBoundingClientRect().width / panel.offsetWidth : 1;
    panel.style.width = Math.min(400, (window.innerWidth - 24) / scale) + 'px';
    const width = panel.getBoundingClientRect().width;
    const bottom = Math.max(12, Math.min(window.innerHeight - rect.bottom, window.innerHeight - Math.min(480 * scale, window.innerHeight - 24) - 12));
    panel.style.left = Math.max(12, Math.min(rect.right + 12, window.innerWidth - width - 12)) / scale + 'px';
    panel.style.bottom = bottom / scale + 'px';
    panel.style.maxHeight = (window.innerHeight - bottom - 12) / scale + 'px';
  };
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const embedded = bell.pathname.startsWith('/desktop/');
  const openedNoticeKey = 'graf-notification-open';
  const consumeOpenedNotice = async () => {
    let pending;
    try {
      const stored = sessionStorage.getItem(openedNoticeKey);
      sessionStorage.removeItem(openedNoticeKey);
      pending = JSON.parse(stored || 'null');
    } catch (_) { return; }
    if (!pending || !/^[0-9a-f-]{36}$/.test(pending.id) || !Number.isSafeInteger(pending.revision)
        || pending.revision < 1 || typeof pending.csrf !== 'string' || !pending.csrf
        || !Number.isFinite(pending.createdAt) || Date.now() - pending.createdAt < 0
        || Date.now() - pending.createdAt > 30000
        || pending.target !== location.pathname + location.search) return;
    const route = location.pathname.match(/^\/(?:desktop\/)?(?:meetings|shared-meetings)\/([0-9a-f-]{36})$/);
    const detail = document.querySelector('main#cabinet-main[data-meeting-id]');
    const shared = location.pathname.startsWith('/shared-meetings/')
      && document.querySelector('main#cabinet-main .shared-summary');
    if (!route || !(detail?.dataset.meetingId === route[1] || shared)) return;
    try {
      // The source page's token binds this intent to its authenticated session.
      // The existing endpoint rechecks recipient, workspace and current object access.
      const response = await fetch('/api/v1/notifications/' + pending.id + '/read', {
        method:'POST', credentials:'same-origin', headers:{Accept:'application/json','X-CSRF-Token':pending.csrf},
        body:new URLSearchParams({revision:String(pending.revision)})
      });
      if (response.ok && !response.redirected && root.isConnected) await load(false, true);
    } catch (_) { /* An unconfirmed read remains available through “Просмотрено”. */ }
  };
  let filter = 'important', next = null, epoch = 0, scopeEpoch = 0, controller = null, pageCount = 1;
  const setDot = value => {
    dot.hidden = !value;
    bell.setAttribute('aria-label', value ? 'Уведомления: есть новое важное' : 'Уведомления');
  };
  const clear = () => {
    epoch++; scopeEpoch++; controller?.abort(); list.replaceChildren(); setDot(false);
    next = null; more.hidden = true; pageCount = 1; status.textContent = '';
  };
  const close = (restore = false) => { panel.hidden = true; bell.setAttribute('aria-expanded', 'false'); if (restore) bell.focus(); };
  const text = (tag, value) => { const node = document.createElement(tag); node.textContent = value; return node; };
  bell.setAttribute('aria-controls', panel.id); bell.setAttribute('aria-expanded', 'false');
  const cardFor = item => {
    const url = new URL(item.href, location.origin);
    if (url.origin !== location.origin || !/^\/(meetings|shared-meetings)\/[0-9a-f-]+$/.test(url.pathname)) return null;
    const card = text('article', ''); card.className = 'notification-card';
    card.dataset.id = item.id; card.dataset.content = JSON.stringify(item);
    card.append(text('h3', item.title), text('p', item.meeting_title), text('p', item.body));
    const date = new Date(item.updated_at);
    if (Number.isFinite(date.getTime())) {
      const time = text('time', date.toLocaleString('ru-RU', {day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}));
      time.dateTime = item.updated_at; card.append(time);
    }
    if (item.personal) card.append(text('p', 'Лично вам'));
    if (item.resolved) card.append(text('p', 'Проблема решена'));
    const link = text('a', 'Открыть встречу'); link.href = (embedded && url.pathname.startsWith('/meetings/') ? '/desktop' : '') + url.pathname + url.search; card.append(link);
    link.onclick = event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      try {
        sessionStorage.removeItem(openedNoticeKey);
        if (item.unseen && csrf && card.isConnected) sessionStorage.setItem(openedNoticeKey, JSON.stringify({
          id:item.id, revision:item.revision, target:link.pathname + link.search, createdAt:Date.now(), csrf
        }));
      } catch (_) { /* Navigation remains available when storage is disabled. */ }
    };
    if (item.requires_action && item.unseen) {
      const read = text('button', 'Просмотрено'); read.type = 'button';
      read.onclick = async () => {
        const scope = scopeEpoch; read.disabled = true;
        try {
          const response = await fetch('/api/v1/notifications/' + item.id + '/read', {
            method:'POST', credentials:'same-origin', headers:{Accept:'application/json','X-CSRF-Token':csrf},
            body:new URLSearchParams({revision:String(item.revision)})
          });
          if (scope !== scopeEpoch || !card.isConnected) return;
          if (response.redirected || [401,403,404,410].includes(response.status)) {
            clear();
            status.textContent = 'Доступ изменился. Откройте уведомления заново.';
            heading.focus({preventScroll:true});
            return;
          }
          if (!response.ok) throw new Error('read_failed');
          link.focus({preventScroll:true}); await load();
        } catch (_) {
          if (scope === scopeEpoch && card.isConnected) { status.textContent = 'Не удалось сохранить просмотр. Повторите попытку.'; read.disabled = false; }
        }
      }; card.append(read);
    } else if (item.requires_action) card.append(text('p', 'Просмотрено · Требует действия'));
    return card;
  };
  // Revalidate every loaded page and reuse unchanged nodes, preserving keyboard focus.
  const render = items => {
    const existing = new Map(Array.from(list.children).map(node => [node.dataset.id, node]));
    const keep = new Set();
    let index = 0;
    for (const item of items) {
      const old = existing.get(item.id);
      const node = old?.dataset.content === JSON.stringify(item) ? old : cardFor(item);
      if (!node || keep.has(item.id)) continue;
      keep.add(item.id);
      const hadFocus = old?.contains(document.activeElement);
      const position = list.children[index] || null;
      if (node !== position) list.insertBefore(node, position);
      index++;
      if (old && old !== node) { old.remove(); if (hadFocus) node.querySelector('a').focus({preventScroll:true}); }
    }
    Array.from(list.children).forEach(node => {
      if (!keep.has(node.dataset.id)) { const focused = node.contains(document.activeElement); node.remove(); if (focused) heading.focus({preventScroll:true}); }
    });
    if (!keep.size) list.append(text('p', filter === 'important'
      ? 'Сейчас ничего не требует вашего действия. Готовые результаты — в списке встреч и истории.'
      : 'Здесь появятся готовые результаты и встречи, которыми с вами поделились.'));
  };
  const load = async (append = false, background = false) => {
    const generation = ++epoch;
    controller?.abort(); controller = new AbortController();
    const wanted = pageCount + (append ? 1 : 0);
    if (!background && !panel.hidden) status.textContent = 'Проверяем…';
    try {
      const items = []; let cursor = null, data, fetched = 0;
      do {
        const params = new URLSearchParams({filter: panel.hidden ? 'important' : filter, limit: panel.hidden ? '1' : '30'});
        if (cursor) params.set('cursor', cursor);
        const response = await fetch('/api/v1/notifications?' + params, {credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json'}});
        if (!response.ok || response.redirected) throw new Error('unavailable');
        data = await response.json();
        if (generation !== epoch) return;
        items.push(...data.items); cursor = data.next_cursor; fetched++;
      } while (!panel.hidden && cursor && fetched < wanted);
      setDot(data.has_unseen_action_required); status.textContent = '';
      if (!panel.hidden) { render(items); next = cursor; pageCount = fetched; more.hidden = !next; }
    } catch (error) {
      if (generation !== epoch || error.name === 'AbortError') return;
      // Unverified private content never remains visible after an access/network failure.
      clear();
      if (!panel.hidden) {
        status.textContent = 'Не удалось проверить уведомления.';
        const retry = text('button', 'Повторить'); retry.type = 'button'; retry.onclick = () => load(); list.append(retry);
        if (!panel.contains(document.activeElement)) heading.focus({preventScroll:true});
      }
    }
  };
  bell.onclick = event => {
    event.preventDefault(); if (!panel.hidden) { close(true); return; }
    clear(); filter = 'important';
    panel.querySelectorAll('[data-notification-filter]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.notificationFilter === filter)));
    panel.hidden = false; bell.setAttribute('aria-expanded','true'); positionPanel(); heading.focus({preventScroll:true}); load();
  };
  panel.querySelector('[data-notification-close]').onclick = () => close(true);
  panel.querySelectorAll('[data-notification-filter]').forEach(button => button.onclick = () => {
    if (filter === button.dataset.notificationFilter) return;
    clear(); filter = button.dataset.notificationFilter;
    panel.querySelectorAll('[data-notification-filter]').forEach(b => b.setAttribute('aria-pressed', String(b === button))); load();
  });
  more.onclick = () => load(true);
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && !panel.hidden) { event.preventDefault(); close(true); event.stopPropagation(); } });
  document.addEventListener('click', event => { if (!root.contains(event.target) && !panel.contains(event.target)) close(); });
  window.addEventListener('resize', () => { if (!panel.hidden) close(panel.contains(document.activeElement)); });
  document.addEventListener('scroll', event => { if (!panel.hidden && !panel.contains(event.target)) positionPanel(); }, true);
  document.addEventListener('visibilitychange', () => { clear(); if (!document.hidden) load(); });
  window.addEventListener('pageshow', () => { clear(); load(); consumeOpenedNotice(); });
  window.addEventListener('pagehide', clear);
  document.addEventListener('htmx:afterRequest', event => {
    const code = event.detail?.xhr?.status;
    if ([401,403,404,410].includes(code)) { clear(); if (!document.hidden) load(); }
  });
  // The meeting list is swapped every second while a recording is processing;
  // that must not turn into one notifications request per swap.
  let lastSwapRefresh = 0;
  document.addEventListener('htmx:afterSwap', event => {
    if (!root.isConnected || document.hidden) return;
    const target = event.detail?.target;
    if (target instanceof Element && (target.id === 'meeting-list-region' || target.closest('#meeting-list-region'))) return;
    const now = Date.now();
    if (now - lastSwapRefresh < 10000) return;
    lastSwapRefresh = now;
    load(false, true);
  });
  document.addEventListener('htmx:afterSettle', consumeOpenedNotice);
  window.setInterval(() => { if (root.isConnected && !document.hidden) load(false, true); }, 30000);
  load();
  consumeOpenedNotice();
})();
