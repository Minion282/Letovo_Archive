/* Keep the public topic selector tied to the chosen section. */
(() => {
  'use strict';
  const form = document.getElementById('catalog-filters');
  if (!form) return;
  const section = form.querySelector('[name="section"]');
  const topic = form.querySelector('[name="topic"]');
  const help = document.getElementById('topic-help');
  if (!section || !topic || !help) return;
  const division = form.querySelector('[name="division"]');
  division?.addEventListener('change', () => {
    section.value = '';
    topic.value = '';
    form.requestSubmit();
  });
  let requestNumber = 0;
  let controller = null;

  section.addEventListener('change', async () => {
    if (controller) controller.abort();
    const currentRequest = ++requestNumber;
    topic.replaceChildren(new Option('Все темы', ''));
    topic.disabled = true;
    topic.removeAttribute('aria-busy');
    if (!section.value) {
      help.textContent = 'Выберите категорию, чтобы уточнить тему. Остальные фильтры сохранены.';
      return;
    }
    controller = new AbortController();
    const signal = controller.signal;
    topic.setAttribute('aria-busy', 'true');
    help.textContent = 'Обновляем темы выбранной категории…';
    try {
      const url = new URL(form.dataset.topicsUrl, window.location.href);
      url.searchParams.set('section', section.value);
      const response = await fetch(url, {
        signal,
        headers: { Accept: 'application/json' },
        cache: 'no-store',
        credentials: 'same-origin',
      });
      if (!response.ok) throw new Error('Topics could not be loaded');
      const data = await response.json();
      if (!Array.isArray(data.topics)) throw new Error('Invalid topic response');
      if (currentRequest !== requestNumber || signal.aborted) return;
      for (const item of data.topics) {
        if (!Number.isSafeInteger(item.id) || item.id < 1 || typeof item.name !== 'string') {
          throw new Error('Invalid topic entry');
        }
        topic.add(new Option(item.name + (item.archived ? ' (архив)' : ''), String(item.id)));
      }
      topic.disabled = data.topics.length === 0;
      help.textContent = data.topics.length
        ? 'Прежняя тема сброшена. Выберите тему новой категории или оставьте «Все темы».'
        : 'В этой категории пока нет опубликованных работ с темами. Можно искать по всей категории.';
    } catch (error) {
      if (signal.aborted || currentRequest !== requestNumber) return;
      topic.replaceChildren(new Option('Все темы', ''));
      help.textContent = 'Не удалось обновить темы. Нажмите «Найти работы»: список тем загрузится вместе с результатами. Остальные фильтры сохранены.';
    } finally {
      if (currentRequest === requestNumber) topic.removeAttribute('aria-busy');
    }
  });
})();
