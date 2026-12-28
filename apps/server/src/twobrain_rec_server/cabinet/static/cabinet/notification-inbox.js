// Server events only. No browser push, sound, toasts or native event forwarding.
(() => {
  const tr = (key, fallback, vars) => (window.grafT ? window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
  const isEn = () => Boolean(window.GRAF_I18N?.isEnglish?.());
  const root = document.querySelector('[data-notification-inbox]');
  if (!root) return;
  const bell = root.querySelector('[data-notification-bell]');
  const panel = root.querySelector('[data-notification-panel]');
  const heading = panel.querySelector('h2');
  const dot = root.querySelector('[data-notification-dot]');
  const readAll = panel.querySelector('[data-notification-read-all]');
  const unreadCountEl = panel.querySelector('[data-notification-unread-count]');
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
    if (!target) return;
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
    } catch (_) { /* An unconfirmed read remains available through the check button. */ }
  };
  let filter = 'unread', next = null, epoch = 0, scopeEpoch = 0, controller = null, pageCount = 1;
  const setUnreadState = (count, hasAction) => {
    const safeCount = Number.isFinite(count) && count > 0 ? count : 0;
    const label = safeCount >= 10 ? '9+' : String(safeCount);
    dot.hidden = safeCount === 0;
    dot.textContent = safeCount ? label : '';
    dot.dataset.tone = hasAction ? 'action' : 'default';
    if (unreadCountEl) {
      unreadCountEl.hidden = safeCount === 0;
      unreadCountEl.textContent = safeCount ? label : '';
    }
    if (readAll) {
      readAll.hidden = safeCount === 0;
      readAll.disabled = false;
    }
    bell.setAttribute(
      'aria-label',
      safeCount
        ? tr('notifications.bell_unread_aria', 'Уведомления: {count} непрочитанных', { count: label })
        : tr('notifications.bell_aria', 'Уведомления')
    );
  };
  const clear = () => {
    epoch++; scopeEpoch++; controller?.abort(); list.replaceChildren(); setUnreadState(0, false);
    next = null; more.hidden = true; pageCount = 1; status.textContent = '';
  };
  const close = (restore = false) => { panel.hidden = true; bell.setAttribute('aria-expanded', 'false'); if (restore) bell.focus(); };
  const text = (tag, value) => { const node = document.createElement(tag); node.textContent = value; return node; };
  bell.setAttribute('aria-controls', panel.id); bell.setAttribute('aria-expanded', 'false');
  const iconFor = key => {
    const template = panel.querySelector(`[data-notification-icon="${key}"]`);
    return template?.content?.firstElementChild?.cloneNode(true) || null;
  };
  const startOfDay = value => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const groupFor = isoString => {
    const date = new Date(isoString);
    if (!Number.isFinite(date.getTime())) return tr('notifications.group_earlier', 'Ранее');
    const diffDays = Math.round((startOfDay(new Date()) - startOfDay(date)) / 86400000);
    if (diffDays <= 0) return tr('notifications.group_today', 'Сегодня');
    if (diffDays === 1) return tr('notifications.group_yesterday', 'Вчера');
    return tr('notifications.group_earlier', 'Ранее');
  };
  const relativeTime = date => {
    const now = new Date();
    const diffMin = Math.floor((now.getTime() - date.getTime()) / 60000);
    if (diffMin >= 0 && diffMin < 1) return tr('notifications.time_now', 'сейчас');
    if (diffMin >= 1 && diffMin < 60) return tr('notifications.time_minutes', '{count} мин', { count: diffMin });
    const diffDays = Math.round((startOfDay(now) - startOfDay(date)) / 86400000);
    if (diffDays === 0) return tr('notifications.time_hours', '{count} ч', { count: Math.max(1, Math.floor(diffMin / 60)) });
    if (diffDays === 1) return tr('notifications.time_yesterday', 'вчера');
    return isEn()
      ? date.toLocaleString('en-US', { day: 'numeric', month: 'short' })
      : date.toLocaleString('ru-RU', { day: 'numeric', month: 'short' }).replace('.', '');
  };
  const cardFor = item => {
    const url = new URL(item.href, location.origin);
    if (url.origin !== location.origin || !/^\/(meetings|shared-meetings)\/[0-9a-f-]+$/.test(url.pathname)) return null;
    const isComment = item.kind === 'mentioned' || (item.personal && (url.searchParams.has('comment_id') || /упомян|mention/i.test(item.title || '')));
    const isAction = Boolean(item.requires_action && !item.resolved);
    const tone = isAction ? 'action' : (item.resolved || item.kind === 'result_ready') ? 'resolved' : item.personal ? 'personal' : 'ready';
    const iconKey = isAction ? 'action' : (item.resolved || item.kind === 'result_ready') ? 'resolved' : isComment ? 'comment' : item.personal ? 'share' : 'ready';
    const row = text('article', ''); row.className = 'notification-row';
    row.dataset.id = item.id; row.dataset.content = JSON.stringify(item);
    row.dataset.tone = tone; row.dataset.unseen = String(Boolean(item.unseen));
    const link = text('a', ''); link.className = 'notification-row__link';
    link.href = (embedded && url.pathname.startsWith('/meetings/') ? '/desktop' : '') + url.pathname + url.search;
    link.onclick = event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      try {
        sessionStorage.removeItem(openedNoticeKey);
        if (item.unseen && csrf && row.isConnected) sessionStorage.setItem(openedNoticeKey, JSON.stringify({
          id: item.id, revision: item.revision, target: link.pathname + link.search, createdAt: Date.now(), csrf
        }));
      } catch (_) { /* Navigation remains available when storage is disabled. */ }
    };
    const badge = text('span', '');
    badge.className = `notification-card__icon notification-card__icon--${tone}`;
    badge.setAttribute('aria-hidden', 'true');
    const icon = iconFor(iconKey);
    if (icon) badge.append(icon);
    const content = text('span', ''); content.className = 'notification-row__content';
    const head = text('span', ''); head.className = 'notification-row__head';
    const title = text('strong', item.title); title.className = 'notification-row__title';
    head.append(title);
    const meta = text('span', ''); meta.className = 'notification-row__meta';
    const date = new Date(item.updated_at);
    if (Number.isFinite(date.getTime())) {
      const time = text('time', relativeTime(date));
      time.dateTime = item.updated_at;
      time.title = date.toLocaleString(isEn() ? 'en-US' : 'ru-RU', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
      meta.append(time);
    }
    if (item.unseen) {
      const unseenDot = text('span', ''); unseenDot.className = 'notification-row__dot';
      unseenDot.setAttribute('aria-label', tr('notifications.unread_badge', 'Непрочитанное'));
      meta.append(unseenDot);
    }
    head.append(meta);
    const sub = text('span', isAction ? `${item.meeting_title} · ${item.body}` : item.meeting_title);
    sub.className = 'notification-row__sub';
    content.append(head, sub);
    link.append(badge, content);
    row.append(link);
    if (item.unseen) {
      const read = text('button', ''); read.type = 'button';
      read.className = 'notification-row__ack';
      const markReadLabel = tr('notifications.mark_read', 'Отметить прочитанным');
      read.setAttribute('aria-label', markReadLabel);
      read.title = markReadLabel;
      const checkIcon = iconFor('check');
      if (checkIcon) read.append(checkIcon);
      read.onclick = async () => {
        const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
        const scope = scopeEpoch; read.disabled = true;
        try {
          const response = await fetch('/api/v1/notifications/' + item.id + '/read', {
            method: 'POST', credentials: 'same-origin', headers: { Accept: 'application/json', 'X-CSRF-Token': csrf },
            body: new URLSearchParams({ revision: String(item.revision) })
          });
          if (scope !== scopeEpoch || !row.isConnected) return;
          if (response.redirected || [401, 403, 404, 410].includes(response.status)) {
            clear();
            status.textContent = tr('notifications.access_changed', 'Доступ изменился. Откройте уведомления заново.');
            heading.focus({ preventScroll: true });
            return;
          }
          if (!response.ok) throw new Error('read_failed');
          heading.focus({ preventScroll: true });
          await load();
        } catch (_) {
          if (scope === scopeEpoch && row.isConnected) {
            status.textContent = tr('notifications.mark_read_failed', 'Не удалось отметить прочитанным. Повторите.');
            read.disabled = false;
          }
        }
      };
      row.append(read);
    }
    return row;
  };
  const localizedGroup = value => ({
    Сегодня: tr('notifications.group_today', 'Сегодня'),
    Вчера: tr('notifications.group_yesterday', 'Вчера'),
    Ранее: tr('notifications.group_earlier', 'Ранее'),
  }[value] || tr('notifications.group_earlier', 'Ранее'));
  // Revalidate every loaded page and reuse unchanged nodes, preserving keyboard focus.
  const render = items => {
    const existing = new Map(Array.from(list.children).map(node => [node.dataset.id, node]));
    const keep = new Set();
    const activeEl = document.activeElement;
    let index = 0;
    let lastGroup = '';
    for (const item of items) {
      if (keep.has(item.id)) continue;
      const old = existing.get(item.id);
      const node = old?.dataset.content === JSON.stringify(item) ? old : cardFor(item);
      if (!node) continue;
      // Derive day groups from updated_at in the browser timezone so headers match relativeTime.
      const group = groupFor(item.updated_at) || localizedGroup(item.date_group);
      if (group !== lastGroup) {
        lastGroup = group;
        const gid = 'group:' + group;
        if (!keep.has(gid)) {
          keep.add(gid);
          let header = existing.get(gid);
          if (!header) {
            header = text('h3', group);
            header.className = 'notification-group__label';
            header.dataset.id = gid;
          }
          const position = list.children[index] || null;
          if (header !== position) list.insertBefore(header, position);
          index++;
        }
      }
      keep.add(item.id);
      const hadFocus = old?.contains(activeEl);
      const position = list.children[index] || null;
      if (node !== position) list.insertBefore(node, position);
      index++;
      if (old && old !== node) { old.remove(); if (hadFocus) node.querySelector('a')?.focus({ preventScroll: true }); }
      else if (hadFocus && activeEl && document.activeElement !== activeEl) { activeEl.focus({ preventScroll: true }); }
    }
    Array.from(list.children).forEach(node => {
      if (!keep.has(node.dataset.id)) { const focused = node.contains(document.activeElement); node.remove(); if (focused) heading.focus({ preventScroll: true }); }
    });
    if (!items.length) {
      const empty = text('div', '');
      empty.className = 'notification-empty';
      if (filter === 'unread') {
        const iconWrap = text('span', '');
        iconWrap.className = 'notification-empty__icon';
        iconWrap.setAttribute('aria-hidden', 'true');
        const check = iconFor('check');
        if (check) iconWrap.append(check);
        empty.append(
          iconWrap,
          text('strong', tr('notifications.empty_unread_title', 'Все прочитано')),
          text('p', tr('notifications.empty_unread_body', 'Новые итоги, упоминания и сбои появятся здесь.'))
        );
      } else {
        empty.append(
          text('strong', tr('notifications.empty_all_title', 'Пока нет уведомлений')),
          text('p', tr('notifications.empty_all_body', 'Здесь появятся готовые итоги, упоминания и встречи, которыми с вами поделились.'))
        );
      }
      list.append(empty);
    }
  };
  const load = async (append = false, background = false) => {
    const generation = ++epoch;
    controller?.abort(); controller = new AbortController();
    const wanted = pageCount + (append ? 1 : 0);
    if (!background && !panel.hidden) status.textContent = tr('notifications.checking', 'Проверяем…');
    try {
      const items = []; let cursor = null, data, fetched = 0;
      do {
        const params = new URLSearchParams({ filter: panel.hidden ? 'unread' : filter, limit: panel.hidden ? '1' : '30' });
        if (cursor) params.set('cursor', cursor);
        const response = await fetch('/api/v1/notifications?' + params, { credentials: 'same-origin', cache: 'no-store', signal: controller.signal, headers: { Accept: 'application/json' } });
        if (!response.ok || response.redirected) throw new Error('unavailable');
        data = await response.json();
        if (generation !== epoch) return;
        items.push(...data.items); cursor = data.next_cursor; fetched++;
      } while (!panel.hidden && cursor && fetched < wanted);
      const count = typeof data.unread_count === 'number' ? data.unread_count : (data.has_unseen_action_required ? 1 : 0);
      setUnreadState(count, Boolean(data.has_unseen_action_required));
      status.textContent = '';
      if (!panel.hidden) { render(items); next = cursor; pageCount = fetched; more.hidden = !next; }
    } catch (error) {
      if (generation !== epoch || error.name === 'AbortError') return;
      // Unverified private content never remains visible after an access/network failure.
      clear();
      if (!panel.hidden) {
        status.textContent = tr('notifications.check_failed', 'Не удалось проверить уведомления.');
        const retry = text('button', tr('common.retry', 'Повторить')); retry.type = 'button'; retry.className = 'button quiet notification-panel__retry'; retry.onclick = () => load(); list.append(retry);
        if (!panel.contains(document.activeElement)) heading.focus({ preventScroll: true });
      }
    }
  };
  if (readAll) {
    readAll.onclick = async () => {
      const scope = scopeEpoch;
      readAll.disabled = true;
      try {
        const response = await fetch('/api/v1/notifications/read-all', {
          method: 'POST', credentials: 'same-origin',
          headers: { Accept: 'application/json', 'X-CSRF-Token': csrf }
        });
        if (scope !== scopeEpoch) return;
        if (response.redirected || [401, 403, 404, 410].includes(response.status)) {
          clear();
          status.textContent = tr('notifications.access_changed', 'Доступ изменился. Откройте уведомления заново.');
          heading.focus({ preventScroll: true });
          return;
        }
        if (!response.ok) throw new Error('read_all_failed');
        heading.focus({ preventScroll: true });
        await load();
      } catch (_) {
        if (scope === scopeEpoch) {
          status.textContent = tr('notifications.mark_all_failed', 'Не удалось отметить все прочитанными.');
          readAll.disabled = false;
        }
      }
    };
  }
  bell.onclick = event => {
    event.preventDefault(); if (!panel.hidden) { close(true); return; }
    clear(); filter = 'unread';
    panel.querySelectorAll('[data-notification-filter]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.notificationFilter === filter)));
    panel.hidden = false; bell.setAttribute('aria-expanded', 'true'); positionPanel(); heading.focus({ preventScroll: true }); load();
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
  let lastMobile = mobileMedia.matches;
  window.addEventListener('resize', () => {
    const isMobile = mobileMedia.matches;
    if (panel.hidden) { lastMobile = isMobile; return; }
    if (isMobile !== lastMobile) { lastMobile = isMobile; close(panel.contains(document.activeElement)); return; }
    positionPanel();
  });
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
