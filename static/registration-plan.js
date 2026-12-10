(() => {
  'use strict';
  document.querySelectorAll('[data-publication-plan]').forEach(form => {
    const code = form.querySelector('[data-plan-code]');
    let section = form.querySelector('[data-plan-section]');
    let topic = form.querySelector('[data-plan-topic]');
    const message = form.querySelector('[data-plan-message]');
    if (!code || !section || !topic) return;
    const selectable = (input, attribute, labelText) => {
      if (input.tagName === 'SELECT') return input;
      const box = document.createElement('div'); box.className = 'field'; box.hidden = true;
      const label = document.createElement('label'); label.htmlFor = input.id; label.textContent = labelText;
      const select = document.createElement('select'); select.id = input.id; select.name = input.name; select.setAttribute(attribute, '');
      select.add(new Option('', input.value)); box.append(label, select); input.replaceWith(box);
      return select;
    };
    section = selectable(section, 'data-plan-section', 'Планируемая категория');
    topic = selectable(topic, 'data-plan-topic', 'Планируемая тема');
    const sectionBox = section.closest('.field');
    const topicBox = topic.closest('.field');
    let plan = null, previousCode = '', serial = 0;
    const clearPlan = () => {
      ++serial;
      plan = null; previousCode = '';
      section.replaceChildren(new Option('Выберите категорию', ''));
      topic.replaceChildren(new Option('Выберите тему', ''));
      section.value = ''; topic.value = '';
      section.required = false; topic.required = false;
      if (sectionBox) sectionBox.hidden = true;
      if (topicBox) topicBox.hidden = true;
      message.textContent = 'Введите код, затем выберите категорию и тему будущей работы.';
    };
    const selectOptions = (input, items, prompt, preferred) => {
      input.replaceChildren(new Option(prompt, ''));
      items.forEach(item => input.add(new Option(item.name, String(item.id))));
      if (items.some(item => String(item.id) === String(preferred))) input.value = String(preferred);
      else if (items.length === 1) input.value = String(items[0].id);
    };
    const topics = () => {
      if (!plan) return;
      const choices = plan.uses_topics ? plan.topics.filter(item => String(item.section_id) === section.value) : [];
      const previous = topic.value;
      if (topic.tagName === 'SELECT') selectOptions(topic, choices, 'Выберите тему', previous);
      if (!choices.length) topic.value = '';
      topic.required = choices.length > 0;
      if (topicBox) topicBox.hidden = !choices.length;
    };
    const lookup = async () => {
      const entered = code.value.trim();
      if (!entered) { clearPlan(); return; }
      if (entered === previousCode) return;
      previousCode = entered;
      const current = ++serial;
      message.textContent = 'Проверяем код раздела…';
      try {
        const url = new URL(form.dataset.planUrl, location.href);
        if (url.origin !== location.origin) throw new Error('Адрес проверки недоступен.');
        const data = new FormData(); data.append('archive_code', entered);
        const response = await fetch(url.pathname, {method:'POST', credentials:'same-origin', headers:{'X-CSRFToken':form.querySelector('[name=csrfmiddlewaretoken]').value, 'Accept':'application/json'}, body:data});
        const result = await response.json();
        if (current !== serial || code.value.trim() !== entered) return;
        if (!response.ok) throw new Error(result.error || 'Не удалось проверить код.');
        plan = result;
        if (section.tagName === 'SELECT') selectOptions(section, result.categories, 'Выберите категорию', section.value);
        else if (result.categories.length === 1) section.value = String(result.categories[0].id);
        section.required = result.categories.length > 0;
        if (sectionBox) sectionBox.hidden = result.categories.length <= 1;
        message.textContent = result.categories.length === 1 ? 'Категория: ' + result.categories[0].name + '.' : result.categories.length ? 'Выберите категорию будущей работы.' : 'В разделе пока нет открытых категорий. Куратор сможет уточнить ваш план после регистрации.';
        topics();
      } catch (error) {
        if (current !== serial || code.value.trim() !== entered) return;
        plan = null; previousCode = '';
        message.textContent = error.message || 'Не удалось проверить код. Используйте кнопку ниже.';
        section.value = ''; topic.value = ''; section.required = false; topic.required = false;
        if (sectionBox) sectionBox.hidden = true;
        if (topicBox) topicBox.hidden = true;
      }
    };
    code.addEventListener('input', clearPlan);
    code.addEventListener('change', lookup);
    code.addEventListener('blur', lookup);
    section.addEventListener('change', topics);
    if (!code.value) { if (sectionBox) sectionBox.hidden = true; if (topicBox) topicBox.hidden = true; }
    else lookup();
    form.querySelector('[name=intent][value=refresh_plan]')?.addEventListener('click', event => { event.preventDefault(); previousCode=''; lookup(); });
  });
})();
