/* Прогрессивное копирование адреса MCP и CLI-команд на странице /help/mcp. */
(() => {
  const buttons = document.querySelectorAll('[data-mcp-copy]');
  if (!buttons.length) return;

  const copyText = async (value) => {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value);
      return;
    }
    const helper = document.createElement('textarea');
    helper.value = value;
    helper.setAttribute('readonly', '');
    helper.style.position = 'fixed';
    helper.style.opacity = '0';
    document.body.append(helper);
    helper.select();
    const ok = document.execCommand('copy');
    helper.remove();
    if (!ok) throw new Error('copy_failed');
  };

  buttons.forEach((button) => {
    button.hidden = false;
    button.addEventListener('click', async () => {
      const value = button.getAttribute('data-mcp-copy') || '';
      const doneLabel = button.getAttribute('data-mcp-copy-done') || 'Скопировано';
      const defaultLabel = button.getAttribute('data-mcp-copy-label') || button.textContent || 'Скопировать';
      button.setAttribute('data-mcp-copy-label', defaultLabel);
      try {
        await copyText(value);
        button.textContent = doneLabel;
        window.setTimeout(() => {
          button.textContent = defaultLabel;
        }, 1800);
      } catch {
        button.textContent = defaultLabel;
      }
    });
  });
})();
