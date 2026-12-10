/* Dependent topic choices and an explicit, optional public author name. */
(() => {
  const form = document.querySelector('[data-research-editor]');
  if (!form) return;
  const section = form.querySelector('[data-section-select]');
  const topic = form.querySelector('[data-topic-select]');
  const help = form.querySelector('[data-topic-help]');
  const fallback = form.querySelector('[data-topic-refresh]');
  const kind=form.querySelector('[name="kind"],[name="review_kind"]');
  const body=form.querySelector('[data-research-body]');
  const materialFile=form.querySelector('[data-material-file]');
  const updateKind=()=>{
    if(!kind)return;
    const material=kind.value==='MATERIAL';
    if(body){
      let comments=[];
      try{comments=body.querySelector('[data-document-widget]')?.documentEditor?.getState().comments || JSON.parse(form.querySelector('[name="document_comments"]')?.value || '[]');}catch(_){}
      const pending=Array.isArray(comments)&&comments.some(comment=>!comment.resolved);
      body.dataset.materialReview=String(material);
      body.hidden=material&&!pending;body.style.display=body.hidden?'none':'';
    }
    if(materialFile){
      materialFile.hidden=!material;materialFile.style.display=material?'':'none';
      materialFile.querySelectorAll('input[type="file"]').forEach(input=>{input.disabled=!material;});
    }
  };
  kind?.addEventListener('change',updateKind);updateKind();
  form.querySelectorAll('[name="resolved_metadata_comment"]').forEach(input=>input.addEventListener('change',()=>{
    const field=form.querySelector('[name="metadata_comments"]');if(!field)return;
    try{const notes=JSON.parse(field.value||'[]');const note=notes.find(note=>note.id===input.value);if(note){note.resolved=input.checked;if(input.checked)input.disabled=true;field.value=JSON.stringify(notes);field.dispatchEvent(new Event('input',{bubbles:true}));}}catch(_){}
  }));
  let pending = null;
  let sequence = 0;
  if (section && topic && window.fetch) {
    if(fallback)fallback.hidden = true;
    const setEmpty = () => {
      topic.replaceChildren(new Option('Без темы', ''));
      topic.disabled = true;
    };
    const updateTopics = async () => {
      if (pending) pending.abort();
      pending = new AbortController();
      const requestSequence = ++sequence;
      setEmpty();
      if(fallback)fallback.hidden = true;
      if (!section.value) {
        help.textContent = 'Сначала выберите категорию. Тема необязательна.';
        return;
      }
      help.textContent = 'Загружаем темы выбранной категории…';
      const url = new URL(form.dataset.topicsUrl, window.location.href);
      url.searchParams.set('section', section.value);
      try {
        const response = await fetch(url, {credentials: 'same-origin', headers: {'Accept': 'application/json'}, signal: pending.signal, cache: 'no-store'});
        if (!response.ok) throw new Error('Topics unavailable');
        const payload = await response.json();
        if (requestSequence !== sequence) return;
        for (const item of payload.topics) topic.add(new Option(item.name, item.id));
        topic.disabled = payload.topics.length === 0;
        help.textContent = payload.topics.length ? 'Выберите тему этой категории или оставьте поле пустым.' : 'В этой категории пока нет тем. Можно сохранить работу без темы.';
      } catch (error) {
        if (error.name === 'AbortError' || requestSequence !== sequence) return;
        help.textContent = 'Не удалось загрузить темы. Нажмите «Обновить темы».';
        if(fallback)fallback.hidden = false;
      }
    };
    section.addEventListener('change', updateTopics);
    if (section.value) help.textContent = topic.options.length > 1 ? 'Темы выбранной категории. Поле необязательно.' : 'В этой категории пока нет тем. Можно сохранить работу без темы.';
  }
  const useAccount = form.querySelector('[data-use-account-name]');
  const publicAuthor = form.querySelector('[data-public-author]');
  const manualConsent = form.querySelector('[data-manual-author-consent]');
  if (useAccount && publicAuthor && manualConsent) {
    let manualValue = publicAuthor.value;
    const updateAuthor = () => {
      if (useAccount.checked) {
        manualValue = publicAuthor.value;
        publicAuthor.value = form.dataset.accountName;
        publicAuthor.readOnly = true;
      } else {
        publicAuthor.value = manualValue;
        publicAuthor.readOnly = false;
      }
      manualConsent.hidden = useAccount.checked;
      const checkbox = manualConsent.querySelector('input');
      if (checkbox) checkbox.disabled = useAccount.checked;
    };
    useAccount.addEventListener('change', updateAuthor);
    if (useAccount.checked) updateAuthor();
  }
})();
