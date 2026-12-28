/*
 * Единое окно подтверждения кабинета на нативном <dialog>.
 *
 * window.GRAFConfirm.ask({title, message, confirmLabel, cancelLabel, tone})
 * возвращает Promise<boolean>: true только после явного нажатия на кнопку
 * подтверждения. Escape, кнопка отмены и щелчок по подложке дают false.
 * Фокус при открытии уходит на безопасную кнопку (для опасных действий это
 * отмена), а после закрытия возвращается на элемент, с которого окно открыли.
 * Видимые строки без буквы «ё» (правило кабинета).
 */
(() => {
  if (window.GRAFConfirm) return;
  const tr = (key, fallback, vars) => (window.grafT ? window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));

  let counter = 0;
  let chain = Promise.resolve();

  const supportsModal = () =>
    typeof HTMLDialogElement === 'function'
    && typeof HTMLDialogElement.prototype.showModal === 'function';

  const text = (value) => (value === undefined || value === null ? '' : String(value));

  const build = (options) => {
    const id = `graf-confirm-${++counter}`;
    const danger = options.tone === 'danger';
    const dialog = document.createElement('dialog');
    dialog.className = `delete-dialog confirm-dialog${danger ? ' confirm-dialog--danger' : ''}`;
    dialog.setAttribute('role', 'alertdialog');
    dialog.setAttribute('aria-labelledby', `${id}-title`);
    dialog.dataset.grafConfirmDialog = '';

    const heading = document.createElement('h2');
    heading.id = `${id}-title`;
    heading.textContent = text(options.title) || tr('confirm.default_title', 'Подтвердите действие');
    dialog.append(heading);

    const message = text(options.message);
    if (message) {
      const body = document.createElement('p');
      body.id = `${id}-message`;
      body.className = 'confirm-dialog__message';
      body.textContent = message;
      dialog.append(body);
      dialog.setAttribute('aria-describedby', body.id);
    }

    const actions = document.createElement('div');
    actions.className = 'dialog-actions';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'quiet';
    cancel.dataset.confirmCancel = '';
    cancel.textContent = text(options.cancelLabel) || tr('common.cancel', 'Отмена');
    const confirm = document.createElement('button');
    confirm.type = 'button';
    confirm.className = danger ? 'danger-button' : 'primary';
    confirm.dataset.confirmAccept = '';
    confirm.textContent = text(options.confirmLabel) || tr('common.confirm', 'Подтвердить');
    actions.append(cancel, confirm);
    dialog.append(actions);
    return { dialog, cancel, confirm, danger };
  };

  const open = (options) => new Promise((resolve) => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const { dialog, cancel, confirm, danger } = build(options);
    let answer = false;

    dialog.addEventListener('keydown', (event) => {
      // Escape закрывает только это окно, а не окно или панель под ним.
      if (event.key === 'Escape') { event.stopPropagation(); return; }
      if (event.key !== 'Tab') return;
      // Две кнопки по кругу: иначе Tab уходит из страницы в интерфейс браузера.
      const order = [cancel, confirm];
      const at = order.indexOf(document.activeElement);
      const target = order[(at + (event.shiftKey ? -1 : 1) + order.length) % order.length];
      event.preventDefault();
      target.focus();
    });
    dialog.addEventListener('cancel', () => { answer = false; });
    // Щелчок по подложке отменяет, только если и нажатие началось на ней:
    // отпускание мыши после выделения текста не должно закрывать окно.
    let pressedOnBackdrop = null;
    dialog.addEventListener('mousedown', (event) => { pressedOnBackdrop = event.target === dialog; });
    dialog.addEventListener('click', (event) => {
      const started = pressedOnBackdrop !== false;
      pressedOnBackdrop = null;
      if (event.target !== dialog || !started) return;
      const box = dialog.getBoundingClientRect();
      const inside = event.clientX >= box.left && event.clientX <= box.right
        && event.clientY >= box.top && event.clientY <= box.bottom;
      if (!inside) { answer = false; dialog.close(); }
    });
    cancel.addEventListener('click', () => { answer = false; dialog.close(); });
    confirm.addEventListener('click', () => { answer = true; dialog.close(); });
    dialog.addEventListener('close', () => {
      dialog.remove();
      resolve(answer);
      // Вызывающий код мог на время отключить элемент: возвращаем фокус после его шага.
      window.setTimeout(() => {
        if (opener && opener.isConnected && !opener.disabled) opener.focus({ preventScroll: true });
      }, 0);
    });

    document.body.append(dialog);
    dialog.showModal();
    (danger ? cancel : confirm).focus();
  });

  const ask = (options = {}) => {
    const settings = typeof options === 'string' ? { message: options } : options;
    if (!supportsModal()) return Promise.resolve(window.confirm(text(settings.title || settings.message)));
    const next = chain.then(() => open(settings));
    chain = next.catch(() => undefined);
    return next;
  };

  window.GRAFConfirm = Object.freeze({ ask });
})();
