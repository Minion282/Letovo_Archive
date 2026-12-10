(() => {
  'use strict';
  const widgets = [...document.querySelectorAll('[data-work-likes]')];
  const pending = new Set();
  for (const widget of widgets) {
    const form = widget.querySelector('form');
    if (!form) continue;
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const id = widget.dataset.workId;
      if (pending.has(id)) return;
      const peers = widgets.filter(item => item.dataset.workId === id);
      const buttons = peers.map(item => item.querySelector('button')).filter(Boolean);
      const message = widget.querySelector('.work-like-message');
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 15000);
      pending.add(id);
      buttons.forEach(button => { button.disabled = true; button.setAttribute('aria-busy', 'true'); });
      peers.forEach(item => { item.querySelector('.work-like-message').textContent = ''; });
      try {
        const response = await fetch(form.action, {
          method: 'POST', credentials: 'same-origin', signal: controller.signal,
          headers: {'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value},
          body: JSON.stringify({liked: widget.dataset.liked !== 'true'})
        });
        const result = await response.json().catch(() => null);
        if (!response.ok) {
          const error = new Error(result?.error || (response.status === 404 ? 'Эта работа больше не опубликована.' : 'Не удалось сохранить лайк. Обновите страницу и повторите попытку.'));
          error.publicMessage = true;
          if (response.status === 401 && typeof result?.login_url === 'string') error.loginUrl = result.login_url;
          throw error;
        }
        if (!result || typeof result.liked !== 'boolean' || !Number.isInteger(result.count) || result.count < 0) throw new Error('Invalid like response');
        peers.forEach(item => {
          item.dataset.liked = String(result.liked);
          item.querySelector('[data-like-count]').textContent = String(result.count);
          const button = item.querySelector('button');
          if (button) {
            button.classList.toggle('is-liked', result.liked);
            button.setAttribute('aria-pressed', String(result.liked));
            button.setAttribute('aria-label', result.liked ? 'Снять лайк' : 'Поставить лайк');
            item.querySelector('[data-like-label]').textContent = result.liked ? 'Вам нравится' : 'Нравится';
          }
        });
      } catch (error) {
        message.textContent = error.publicMessage ? error.message : 'Связь прервалась. Обновите страницу перед повторной попыткой.';
        if (error.loginUrl) {
          const destination = new URL(error.loginUrl, location.href);
          if (destination.origin === location.origin) {
            const link = document.createElement('a');
            link.href = destination.href;
            link.textContent = 'Войти';
            message.append(' ', link);
          }
        }
      } finally {
        clearTimeout(timeout);
        pending.delete(id);
        buttons.forEach(button => { button.disabled = false; button.removeAttribute('aria-busy'); });
      }
    });
  }
})();
