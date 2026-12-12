/* Work-owned supplementary files and card photos. Files are posted one at a time. */
(() => {
  const ZERO = '00000000-0000-0000-0000-000000000000';
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
  const safePath = value => {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin || !['http:', 'https:'].includes(url.protocol)) throw new Error('Недоступный адрес загрузки. Обновите страницу.');
    return url.pathname + url.search;
  };

  async function decodeCover(file, width, height) {
    if (file.size > 20 * 1024 * 1024) throw new Error('Исходная фотография должна быть не больше 20 МиБ.');
    const header = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const startsWith = (bytes, offset = 0) => bytes.every((byte, index) => header[offset + index] === byte);
    let type;
    if (startsWith([0xff, 0xd8, 0xff])) type = 'image/jpeg';
    else if (startsWith([0x89, 80, 78, 71, 13, 10, 26, 10])) type = 'image/png';
    else if (startsWith([82, 73, 70, 70]) && startsWith([87, 69, 66, 80], 8)) type = 'image/webp';
    else throw new Error('Выберите корректное изображение JPEG, PNG или WebP.');

    const url = URL.createObjectURL(file.slice(0, file.size, type));
    const image = new Image();
    try {
      image.src = url;
      await image.decode();
    } catch (_) {
      throw new Error('Не удалось открыть фотографию. Выберите другой файл.');
    } finally {
      URL.revokeObjectURL(url);
    }
    const { naturalWidth, naturalHeight } = image;
    if (naturalWidth < width || naturalHeight < height) {
      throw new Error(`Размер фото ${naturalWidth} × ${naturalHeight}. Для обложки нужно не меньше ${width} × ${height} пикселей.`);
    }
    if (naturalWidth > 6000 || naturalHeight > 6000 || naturalWidth * naturalHeight > 20000000) {
      throw new Error('Выберите фото до 6000 пикселей по стороне и до 20 мегапикселей.');
    }
    return {image, type};
  }

  async function cropCover(dialog, file) {
    if (!dialog?.showModal) throw new Error('Для обрезки фотографии откройте архив в актуальном браузере.');
    const canvas = dialog.querySelector('[data-cover-crop-frame]');
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Не удалось открыть редактор фотографии.');
    const {width, height} = canvas;
    const {image, type} = await decodeCover(file, width, height);
    const zoomControl = dialog.querySelector('[data-cover-crop-zoom]');
    const apply = dialog.querySelector('[data-cover-crop-apply]');
    const cancel = dialog.querySelector('[data-cover-crop-cancel]');
    const cropError = dialog.querySelector('[data-cover-crop-error]');
    const maxZoom = Math.min(image.naturalWidth / width, image.naturalHeight / height);
    const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
    const center = {x: image.naturalWidth / 2, y: image.naturalHeight / 2};
    const pointers = new Map();
    const listeners = new AbortController();
    const options = {signal: listeners.signal};
    let zoom = 1;

    function draw() {
      const cropWidth = width * maxZoom / zoom;
      const cropHeight = height * maxZoom / zoom;
      center.x = clamp(center.x, cropWidth / 2, image.naturalWidth - cropWidth / 2);
      center.y = clamp(center.y, cropHeight / 2, image.naturalHeight - cropHeight / 2);
      context.clearRect(0, 0, width, height);
      context.imageSmoothingQuality = 'high';
      context.drawImage(image, center.x - cropWidth / 2, center.y - cropHeight / 2, cropWidth, cropHeight, 0, 0, width, height);
    }

    function gesture() {
      const [first, second] = pointers.values();
      return second ? {
        x: (first.x + second.x) / 2,
        y: (first.y + second.y) / 2,
        distance: Math.hypot(first.x - second.x, first.y - second.y),
      } : first;
    }

    zoomControl.max = String(Math.floor(maxZoom * 100));
    zoomControl.value = '100';
    zoomControl.disabled = Number(zoomControl.max) === 100;
    apply.disabled = false;
    cropError.hidden = true;
    draw();

    zoomControl.addEventListener('input', () => {
      zoom = clamp(Number(zoomControl.value) / 100, 1, maxZoom);
      draw();
    }, options);
    canvas.addEventListener('pointerdown', event => {
      if (event.button !== 0 || pointers.size >= 2) return;
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      canvas.setPointerCapture(event.pointerId);
    }, options);
    canvas.addEventListener('pointermove', event => {
      if (!pointers.has(event.pointerId) || apply.disabled) return;
      const before = gesture();
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      const after = gesture();
      const rect = canvas.getBoundingClientRect();
      const previousScale = maxZoom / zoom;
      if (before.distance > 0) zoom = clamp(zoom * after.distance / before.distance, 1, maxZoom);
      const scale = maxZoom / zoom;
      const anchorX = rect.left + rect.width / 2;
      const anchorY = rect.top + rect.height / 2;
      center.x += ((before.x - anchorX) * previousScale - (after.x - anchorX) * scale) * width / rect.width;
      center.y += ((before.y - anchorY) * previousScale - (after.y - anchorY) * scale) * height / rect.height;
      zoomControl.value = String(Math.round(100 * zoom));
      draw();
    }, options);
    for (const eventName of ['pointerup', 'pointercancel', 'lostpointercapture']) {
      canvas.addEventListener(eventName, event => pointers.delete(event.pointerId), options);
    }
    const arrows = {ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1]};
    canvas.addEventListener('keydown', event => {
      const direction = arrows[event.key];
      if (!direction || apply.disabled) return;
      event.preventDefault();
      center.x += direction[0] * width * maxZoom / zoom / 25;
      center.y += direction[1] * height * maxZoom / zoom / 25;
      draw();
    }, options);

    try {
      const blob = await new Promise(resolve => {
        let cropped = null;
        dialog.addEventListener('close', () => resolve(cropped), options);
        cancel.addEventListener('click', () => dialog.close(), options);
        apply.addEventListener('click', async () => {
          apply.disabled = true;
          zoomControl.disabled = true;
          cropError.hidden = true;
          try {
            const result = await new Promise(done => canvas.toBlob(done, type, 0.94));
            if (listeners.signal.aborted || !dialog.open) return;
            if (!result) throw new Error();
            cropped = result;
            dialog.close();
          } catch (_) {
            if (listeners.signal.aborted || !dialog.open) return;
            cropError.textContent = 'Не удалось подготовить обложку. Попробуйте ещё раз.';
            cropError.hidden = false;
            apply.disabled = false;
            zoomControl.disabled = Number(zoomControl.max) === 100;
          }
        }, options);
        dialog.showModal();
      });
      if (!blob) return null;
      const suffix = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}[blob.type];
      return new File([blob], file.name.replace(/\.[^.]+$/, '') + '.' + suffix, {type: blob.type});
    } finally {
      listeners.abort();
      context.clearRect(0, 0, width, height);
    }
  }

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
    const coverAdd = root.querySelector('[data-assets-cover-add]');
    const coverPreview = root.querySelector('[data-assets-cover-preview]');
    const coverRemove = root.querySelector('[data-assets-cover-remove]');
    const cropDialog = root.querySelector('[data-cover-crop-dialog]');
    const coverStatus = root.querySelector('[data-cover-status]');
    const coverError = root.querySelector('[data-cover-error]');
    const status = root.querySelector('[data-assets-status]');
    const errors = root.querySelector('[data-assets-error]') || coverError;
    let busy = false, preparing = null;
    function showError(element, message) { element.textContent = message; element.hidden = !message; }
    function error(message) { showError(errors, message); }
    function ids() { try { const value = JSON.parse(idsInput.value || '[]'); return Array.isArray(value) ? value : []; } catch (_) { return []; } }
    function changed() {
      form.dispatchEvent(new CustomEvent('research-assets:changed', {bubbles: true}));
      const input = idsInput || coverInput;
      input?.dispatchEvent(new Event('change', {bubbles: true}));
    }
    function setBusy(value) {
      busy = value;
      for (const control of root.querySelectorAll('button,input[type=file]')) {
        if (!cropDialog?.contains(control)) control.disabled = value || (control === coverAdd && root.dataset.coversDisabled === 'true');
      }
    }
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
    coverAdd?.addEventListener('click', () => coverFile.click());
    coverFile?.addEventListener('change', async () => {
      const file = coverFile.files?.[0];
      if (!file || busy || root.dataset.coversDisabled === 'true') return;
      setBusy(true);
      showError(coverError, '');
      coverStatus.textContent = '';
      try {
        const cropped = await cropCover(cropDialog, file);
        if (!cropped) return;
        coverStatus.textContent = 'Загрузка фотографии…';
        const image = await upload(cropped, true);
        const previewUrl = safePath(image.src);
        coverInput.value = image.id;
        coverPreview.src = previewUrl;
        coverPreview.hidden = false;
        coverRemove.hidden = false;
        coverStatus.textContent = 'Фотография загружена. Изменение сохранится вместе с работой.';
        changed();
      } catch (exc) {
        showError(coverError, exc.message);
        coverStatus.textContent = '';
      } finally {
        coverFile.value = '';
        setBusy(false);
        coverAdd.focus({preventScroll: true});
      }
    });
    coverRemove?.addEventListener('click',()=>{if(busy)return;coverInput.value='';coverPreview.removeAttribute('src');coverPreview.hidden=true;coverRemove.hidden=true;changed();});
    form.addEventListener('submit',event=>{if(busy){event.preventDefault();event.stopImmediatePropagation();error('Дождитесь завершения загрузки материалов, затем сохраните работу.');}},true);
    window.addEventListener('beforeunload',event=>{if(busy){event.preventDefault();event.returnValue='';}});
    form.addEventListener('document-editor:prepared',event=>{root.dataset.workId=event.detail.work_id;},true);
  }
  function boot(){document.querySelectorAll('[data-research-assets]').forEach(mount);}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
})();
