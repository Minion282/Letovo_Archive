/* Work-owned supplementary files and card photos. Files are posted one at a time. */
(() => {
  const ZERO = '00000000-0000-0000-0000-000000000000';
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
  const safePath = value => {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin || !['http:', 'https:'].includes(url.protocol)) throw new Error('Недоступный адрес загрузки. Обновите страницу.');
    return url.pathname + url.search;
  };
  function mount(root) {
    if (root.dataset.assetsInitialized) return;
    root.dataset.assetsInitialized = 'true';
    const form = root.closest('form'); if (!form) return;
    const idsInput = document.getElementById(root.dataset.attachmentsInput);
    const coverInput = document.getElementById(root.dataset.coverInput);
    const files = root.querySelector('[data-assets-files]');
    const list = root.querySelector('[data-assets-list]');
    const add = root.querySelector('[data-assets-add]');
    const coverFile = root.querySelector('[data-assets-cover-file]');
    const coverPreview = root.querySelector('[data-assets-cover-preview]');
    const coverRemove = root.querySelector('[data-assets-cover-remove]');
    const status = root.querySelector('[data-assets-status]');
    const errors = root.querySelector('[data-assets-error]');
    let busy = false, preparing = null;
    function error(message) { errors.textContent = message; errors.hidden = !message; }
    function ids() { try { const value = JSON.parse(idsInput.value || '[]'); return Array.isArray(value) ? value : []; } catch (_) { return []; } }
    function changed() {
      form.dispatchEvent(new CustomEvent('research-assets:changed', {bubbles: true}));
      const input = idsInput || coverInput;
      input?.dispatchEvent(new Event('change', {bubbles: true}));
    }
    function setBusy(value) { busy = value; root.querySelectorAll('button,input[type=file]').forEach(item => { item.disabled = value || (item.hasAttribute('data-assets-cover-add') && root.dataset.coversDisabled === 'true'); }); }
    const csrf = () => form.querySelector('[name=csrfmiddlewaretoken]')?.value || '';
    async function prepare() {
      if (UUID.test(root.dataset.workId || '')) return root.dataset.workId;
      const widget = form.querySelector('[data-document-widget]');
      if (widget?.documentEditor?.prepare) {
        await widget.documentEditor.prepare();
        root.dataset.workId = widget.dataset.workId;
        return root.dataset.workId;
      }
      if (!preparing) preparing = (async () => {
        if (!root.dataset.prepareUrl || !UUID.test(root.dataset.prepareToken || '')) throw new Error('Сохраните черновик перед загрузкой материалов.');
        const data = new FormData();data.append('token',root.dataset.prepareToken);data.append('division',root.dataset.divisionId || '');
        const response = await fetch(safePath(root.dataset.prepareUrl),{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':csrf(),'Accept':'application/json'},body:data});
        const result = await response.json();
        if (!response.ok || !UUID.test(result.work_id || '')) throw new Error(result.error || 'Не удалось подготовить черновик.');
        root.dataset.workId = result.work_id;
        form.action = safePath(result.edit_url);
        const revision = form.querySelector('[name=expected_revision]');if(revision)revision.value=String(result.revision);
        history.replaceState(history.state,'',form.action);
        return result.work_id;
      })();
      try { return await preparing; } finally { preparing = null; }
    }
    async function upload(file, cover = false) {
      const id = await prepare();
      if (!UUID.test(id || '')) throw new Error('Не удалось определить работу. Обновите страницу.');
      const endpoint = (cover ? root.dataset.coverTemplate : root.dataset.uploadTemplate).replace(ZERO,id);
      const data = new FormData();data.append(cover ? 'image' : 'file',file);
      const response = await fetch(safePath(endpoint),{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':csrf(),'Accept':'application/json'},body:data});
      let result = {};try { result = await response.json(); } catch (_) {}
      if (!response.ok || !UUID.test(result.id || '')) throw new Error(result.error || 'Загрузка не удалась. Повторите попытку.');
      return result;
    }
    function row(asset) {
      const item = document.createElement('li');item.dataset.assetId=asset.id;
      const link = document.createElement('a');link.href=safePath(asset.url);link.textContent=asset.name;
      const remove = document.createElement('button');remove.type='button';remove.className='button small secondary';remove.dataset.assetRemove='';remove.textContent='Убрать из этой версии';
      item.append(link,remove);list.append(item);
    }
    add?.addEventListener('click',()=>files.click());
    list?.addEventListener('click',event=>{
      const remove=event.target.closest('[data-asset-remove]');if(!remove || busy)return;
      const item=remove.closest('[data-asset-id]');idsInput.value=JSON.stringify(ids().filter(id=>id!==item.dataset.assetId));item.remove();
      add.textContent=ids().length?'Добавить ещё':'Добавить материал';changed();
    });
    files?.addEventListener('change',async()=>{
      const selected=Array.from(files.files || []);if(!selected.length)return;
      if(ids().length+selected.length>20){error('Допускается до 20 дополнительных материалов.');files.value='';return;}
      setBusy(true);error('');let added=0;
      try {
        for(const file of selected){status.textContent=`Загрузка: ${file.name}`;const asset=await upload(file);idsInput.value=JSON.stringify([...ids(),asset.id]);row(asset);added++;changed();}
        status.textContent='Материалы загружены. Сохраните черновик, чтобы закрепить изменения.';
      } catch(exc){error(exc.message);status.textContent=added?'Часть материалов загружена. Остальные можно добавить повторно.':'Материалы не загружены.';}
      finally {files.value='';setBusy(false);add.textContent=ids().length?'Добавить ещё':'Добавить материал';}
    });
    root.querySelector('[data-assets-cover-add]')?.addEventListener('click',()=>coverFile.click());
    coverFile?.addEventListener('change',async()=>{
      const file=coverFile.files?.[0];if(!file)return;
      setBusy(true);error('');status.textContent='Загрузка фотографии…';
      try {const image=await upload(file,true);coverInput.value=image.id;coverPreview.src=safePath(image.src);coverPreview.hidden=false;coverRemove.hidden=false;status.textContent='Фотография загружена. Изменение сохранится вместе с работой.';changed();}
      catch(exc){error(exc.message);status.textContent='Фотография не загружена.';}
      finally{coverFile.value='';setBusy(false);}
    });
    coverRemove?.addEventListener('click',()=>{if(busy)return;coverInput.value='';coverPreview.removeAttribute('src');coverPreview.hidden=true;coverRemove.hidden=true;changed();});
    form.addEventListener('submit',event=>{if(busy){event.preventDefault();event.stopImmediatePropagation();error('Дождитесь завершения загрузки материалов, затем сохраните работу.');}},true);
    window.addEventListener('beforeunload',event=>{if(busy){event.preventDefault();event.returnValue='';}});
    form.addEventListener('document-editor:prepared',event=>{root.dataset.workId=event.detail.work_id;},true);
  }
  function boot(){document.querySelectorAll('[data-research-assets]').forEach(mount);}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
})();
