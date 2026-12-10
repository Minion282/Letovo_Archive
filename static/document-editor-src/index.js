import { Editor, Mark, Extension, InputRule } from '@tiptap/core';
import StarterKit from '@tiptap/starter-kit';
import Underline from '@tiptap/extension-underline';
import Image from '@tiptap/extension-image';
import Code from '@tiptap/extension-code';
import CodeBlock from '@tiptap/extension-code-block';
import { DocumentTable, initTableInspector } from './tables';
import { initReviewSuggestions } from './review_suggestions';
import TableRow from '@tiptap/extension-table-row';
import TableCell from '@tiptap/extension-table-cell';
import TableHeader from '@tiptap/extension-table-header';
import TaskList from '@tiptap/extension-task-list';
import TaskItem from '@tiptap/extension-task-item';
import { parseMarkdown } from './markdown';
import { TextSelection, NodeSelection, Plugin, PluginKey } from '@tiptap/pm/state';
import { Decoration, DecorationSet } from '@tiptap/pm/view';
import { closeHistory } from '@tiptap/pm/history';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const emptyDocument = () => ({ type: 'doc', content: [{ type: 'paragraph' }] });
const newId = () => crypto.randomUUID();
const FONT_FAMILIES = ['Manrope', 'Arial', 'Georgia', 'Times New Roman', 'Courier New'];
const FONT_SIZES = [10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40];
const LINE_HEIGHTS = ['1', '1.15', '1.5', '2'];
function sameOriginURL(value) {
  const url = new URL(value, location.href);
  if (url.origin !== location.origin || !['http:', 'https:'].includes(url.protocol)) throw new Error('Адрес сохранения недоступен. Обновите страницу.');
  return url.pathname + url.search;
}


function safeHref(value) {
  if (typeof value !== 'string' || value.length > 2048 || /[\u0000-\u001f]/.test(value)) return null;
  let address = value.trim();
  if (!/^[a-z][a-z0-9+.-]*:/i.test(address)) address = 'https://' + address;
  try {
    const url = new URL(address);
    if (!['http:', 'https:', 'mailto:'].includes(url.protocol) || url.username || url.password) return null;
    return url.href;
  } catch (_) { return null; }
}

function imageSource(value) {
  try {
    const url = new URL(String(value || ''), location.href);
    return url.origin === location.origin && ['http:', 'https:'].includes(url.protocol) && value ? url.pathname + url.search : null;
  } catch (_) { return null; }
}

const SafeLink = Mark.create({
  name: 'link', inclusive: false,
  addAttributes() { return { href: { default: null } }; },
  parseHTML() { return [{ tag: 'a[href]', getAttrs: element => { const href = safeHref(element.getAttribute('href')); return href ? { href } : false; } }]; },
  renderHTML({ mark }) {
    const href = safeHref(mark.attrs.href);
    return href ? ['a', { href, rel: 'noopener noreferrer', target: '_blank' }, 0] : ['span', {}, 0];
  },
});

const Comment = Mark.create({
  name: 'comment', inclusive: false, excludes: '',
  addAttributes() { return { id: { default: null } }; },
  parseHTML() { return [{ tag: 'mark[data-comment-id]', getAttrs: element => UUID.test(element.dataset.commentId || '') ? { id: element.dataset.commentId } : false }]; },
  renderHTML({ mark }) { return ['mark', { 'data-comment-id': mark.attrs.id, class: 'document-comment-mark' }, 0]; },
});

const LocalImage = Image.extend({
  addAttributes() { const {height, ...attributes} = this.parent(); return { ...attributes, id: { default: null }, commentIds: { default: [] }, width: { default: null }, float: { default: null }, layout: { default: null } }; },
  addInputRules() { return []; },
  parseHTML() {
    return [{ tag: 'img[data-image-id]', getAttrs: element => {
      const id = element.dataset.imageId;
      const src = imageSource(element.getAttribute('src'));
      return UUID.test(id || '') && src ? { id, src, alt: element.getAttribute('alt') || '', title: element.getAttribute('title') || '', commentIds: (element.dataset.commentIds || '').split(' ').filter(value => UUID.test(value)) } : false;
    } }];
  },
  renderHTML({ node }) {
    const src = imageSource(node.attrs.src);
    if (!src || !UUID.test(node.attrs.id || '')) return ['span', { class: 'document-invalid-image' }, 'Изображение недоступно'];
    const ids = (node.attrs.commentIds || []).filter(value => UUID.test(value));
    const layout = ['wrap', 'block'].includes(node.attrs.layout) ? node.attrs.layout : node.attrs.float ? 'wrap' : 'block';
    const float = layout === 'wrap' ? (['left', 'right'].includes(node.attrs.float) ? node.attrs.float : 'left') : null;
    const width = Number.isInteger(node.attrs.width) && node.attrs.width >= 120 && node.attrs.width <= 1200 ? node.attrs.width : null;
    return ['img', { src, alt: node.attrs.alt || '', title: node.attrs.title || '', 'data-image-id': node.attrs.id, 'data-comment-ids': ids.join(' '), 'data-image-layout': layout, 'data-image-wrap': float || 'none', style: width ? `width:${width}px` : null, class: ['document-image', `image-layout-${layout}`, ids.length ? 'document-image-commented' : '', float ? `document-image-wrap-${float} float-${float}` : ''].filter(Boolean).join(' ') }];
  },
}).configure({ inline: true, allowBase64: false });

const Alignment = Extension.create({
  name: 'documentAlignment',
  addGlobalAttributes() {
    return [{ types: ['paragraph', 'heading'], attributes: { textAlign: {
      default: null,
      parseHTML: element => ['left', 'center', 'right', 'justify'].includes(element.style.textAlign) ? element.style.textAlign : null,
      renderHTML: attrs => attrs.textAlign ? { style: `text-align: ${attrs.textAlign}` } : {},
    }, lineHeight: {
      default: null,
      parseHTML: element => LINE_HEIGHTS.includes(element.style.lineHeight) ? element.style.lineHeight : null,
      renderHTML: attrs => LINE_HEIGHTS.includes(attrs.lineHeight) ? { style: `line-height: ${attrs.lineHeight}` } : {},
    } } }, {types: ['tableCell', 'tableHeader'], attributes: {align: {
      default: null,
      parseHTML: element => ['left', 'center', 'right'].includes(element.style.textAlign) ? element.style.textAlign : null,
      renderHTML: attrs => ['left', 'center', 'right'].includes(attrs.align) ? {style: `text-align: ${attrs.align}`} : {},
    }}}];
  },
});

function listItemDepth(selection) {
  let count = 0;
  for (let depth = 1; depth <= selection.$from.depth; depth++) if (selection.$from.node(depth).type.name === 'listItem') count++;
  return count;
}

// ProseMirror positions use UTF-16 offsets. Move across a full Unicode code
// point so a review selection cannot split an emoji into invalid surrogates.
function reviewAdjacentPosition(doc, position, direction, byWord = false) {
  const $position = doc.resolve(position);
  const adjacent = direction < 0 ? $position.nodeBefore : $position.nodeAfter;
  if (adjacent?.isText) {
    const text = adjacent.text;
    if (byWord) {
      const match = direction < 0 ? text.match(/(?:\S+\s*|\s+)$/u) : text.match(/^(?:\S+\s*|\s+)/u);
      if (match) return position + direction * match[0].length;
    }
    const characters = Array.from(text);
    return position + direction * characters[direction < 0 ? characters.length - 1 : 0].length;
  }
  return Math.max(0, Math.min(doc.content.size, position + direction));
}
const ListNavigation = Extension.create({
  name: 'documentListNavigation', priority: 1100,
  addGlobalAttributes() {
    return [{ types: ['orderedList'], attributes: { start: {
      default: 1,
      renderHTML: attrs => {
        const start = Number.isInteger(attrs.start) && attrs.start >= 1 && attrs.start <= 99999 ? attrs.start : 1;
        const type = ['a','A','i','I'].includes(attrs.type) ? attrs.type : '1';
        return { start, type, style: `counter-reset: document-list ${start - 1};` };
      },
    }, type: {default:null, parseHTML:element=>['a','A','i','I'].includes(element.getAttribute('type'))?element.getAttribute('type'):null, renderHTML:attrs=>({type:['a','A','i','I'].includes(attrs.type)?attrs.type:'1'}) } } }];
  },
  addKeyboardShortcuts() {
    return {
      'Tab': () => listItemDepth(this.editor.state.selection) > 0 && this.editor.commands.sinkListItem('listItem'),
      'Shift-Tab': () => {
        if (!listItemDepth(this.editor.state.selection)) return false;
        // A root item remains numbered. Only nested items can move up a level.
        if (listItemDepth(this.editor.state.selection) < 2) return true;
        return this.editor.commands.liftListItem('listItem');
      },
    };
  },
});

const TextStyle = Mark.create({
  name: 'textStyle',
  addAttributes() { return { fontFamily: { default: null }, fontSize: { default: null }, color: { default: null } }; },
  parseHTML() { return [{ tag: 'span[style]', getAttrs: element => {
    const family = element.style.fontFamily.replace(/["']/g, '');
    const size = Number.parseInt(element.style.fontSize, 10);
    const color = element.style.color;
    return { fontFamily: FONT_FAMILIES.includes(family) ? family : null, fontSize: FONT_SIZES.includes(size) ? size : null, color: /^#[0-9a-f]{6}$/i.test(color) ? color.toLowerCase() : null };
  } }]; },
  renderHTML({ mark }) {
    const styles = [];
    if (FONT_FAMILIES.includes(mark.attrs.fontFamily)) styles.push(`font-family: ${mark.attrs.fontFamily}`);
    if (FONT_SIZES.includes(mark.attrs.fontSize)) styles.push(`font-size: ${mark.attrs.fontSize}px`);
    if (/^#[0-9a-f]{6}$/i.test(mark.attrs.color || '')) styles.push(`color: ${mark.attrs.color}`);
    return ['span', styles.length ? { style: styles.join(';') } : {}, 0];
  },
});

const MarkdownTyping = Extension.create({
  name: 'safeMarkdownTyping', priority: 1200,
  addInputRules() {
    return [new InputRule({
      find: /\[([^\]\n]+)\]\(([^\s)]+)\)$/,
      handler: ({state,range,match}) => {
        const address=safeHref(match[2]); if(!address)return null;
        state.tr.replaceWith(range.from,range.to,state.schema.text(match[1],[state.schema.marks.link.create({href:address})]));
      },
    })];
  },
  addKeyboardShortcuts() {
    return {Enter:()=>{
      const {state}=this.editor;const {$from,empty}=state.selection;
      if(!empty || $from.parent.type.name!=='paragraph' || $from.depth!==1 || $from.index(0)<1) return false;
      const current=$from.parent.textContent;
      if(!/^\s*\|?\s*:?-{3,}/.test(current))return false;
      const index=$from.index(0),previous=state.doc.child(index-1);
      if(previous.type.name!=='paragraph' || !previous.textContent.includes('|'))return false;
      const parsed=parseMarkdown(previous.textContent+'\n'+current);
      if(parsed.content[0]?.type!=='table')return false;
      const from=$from.before()-previous.nodeSize,to=$from.after();
      return this.editor.chain().insertContentAt({from,to},parsed.content).run();
    }};
  },
});

function mount(root) {
  if (root.documentEditor || root.dataset.initialized === 'true') return;
  root.dataset.initialized = 'true';
  const mode = ['edit', 'review', 'read'].includes(root.dataset.mode) ? root.dataset.mode : 'read';
  const canEdit = mode === 'edit';
  const canComment = mode === 'review';
  const form = root.closest('form');
  const bodyInput = document.getElementById(root.dataset.bodyInputId);
  const commentsInput = document.getElementById(root.dataset.commentsInputId);
  const surface = root.querySelector('[data-document-surface]');
  const status = root.querySelector('[data-document-status]');
  const errorBox = root.querySelector('[data-document-error]');
  const list = root.querySelector('[data-document-comment-list]');
  const composer = root.querySelector('[data-document-comment-composer]');
  const commentInput = root.querySelector('[data-document-comment-input]');
  const anchorPreview = root.querySelector('[data-document-anchor-preview]');
  const addButton = root.querySelector('[data-document-add-comment]');
  const formatSelect = root.querySelector('[data-document-format]');
  const listStyleSelect = root.querySelector('[data-document-list-style]');
  const listStartInput = root.querySelector('[data-document-list-start]');
  const alignmentSelect = root.querySelector('[data-document-alignment]');
  const fontSelect = root.querySelector('[data-document-font]');
  const sizeSelect = root.querySelector('[data-document-font-size]');
  const colorSelect = root.querySelector('[data-document-color]');
  const lineHeightSelect = root.querySelector('[data-document-line-height]');
  const linkPanel = root.querySelector('[data-document-link-panel]');
  const linkInput = root.querySelector('[data-document-link-input]');
  const imageInput = root.querySelector('[data-document-image-input]');
  const imageAlt = root.querySelector('[data-document-image-alt]');
  const imageDescription = root.querySelector('[data-document-image-description]');
  const imageWidth = root.querySelector('[data-document-image-width]');
  const imageFloat = root.querySelector('[data-document-image-float]');
  const imageLayout = root.querySelector('[data-document-image-layout]');
  const imageInsertPanel = root.querySelector('[data-document-image-insert-panel]');
  const insertLayout = root.querySelector('[data-document-insert-layout]');
  const insertSide = root.querySelector('[data-document-insert-side]');
  let nextImageLayout = 'block';
  let nextImageSide = 'left';
  const documentToolbar = root.querySelector('.document-toolbar');
  if (documentToolbar && 'ResizeObserver' in window) new ResizeObserver(()=>root.style.setProperty('--document-toolbar-height', Math.ceil(documentToolbar.getBoundingClientRect().height)+'px')).observe(documentToolbar);
  const retrySave = root.querySelector('[data-document-autosave-retry]');
  let comments = [];
  let dirty = false;
  let submitting = false;
  let ready = false;
  let purging = false;
  let uploading = false;
  let imageUploadError = '';
  let activeComment = null;
  let composerSelection = null;
  let pendingFragments = [];
  let composerFragments = [];
  let composerId = null;
  let linkSelection = null;
  let imageSelection = null;
  let activeImageId = null;
  let editor;
  let tableInspector;
  let suggestionsController;
  let autosaveTimer = null;
  let preparing = null;
  let saving = null;
  let autosavePaused = false;
  let manualWaiting = false;
  let changeSerial = 0;
  let savedSerial = 0;
  let reviewPointerSelecting = false;
  const prepareToken = root.dataset.prepareToken || newId();
  const pendingSelectionKey = new PluginKey('documentPendingSelection');
  const PendingSelection = Extension.create({
    name: 'documentPendingSelection',
    addProseMirrorPlugins() {
      return [new Plugin({key: pendingSelectionKey, props: { decorations(state) {
        if (!canComment) return DecorationSet.empty;
        const selections = [...(composerFragments.length ? composerFragments : pendingFragments)].map(bookmark=>{try{return bookmark.resolve(state.doc);}catch(_){return null;}}).filter(Boolean);
        if (!composerFragments.length && !state.selection.empty) selections.push(state.selection);
        const decorations = [];
        for (const selection of selections) state.doc.nodesBetween(selection.from, selection.to, (node, pos) => {
          if (node.isText) decorations.push(Decoration.inline(Math.max(selection.from, pos), Math.min(selection.to, pos + node.nodeSize), {class: 'document-selection-range'}));
          if (node.type.name === 'image') decorations.push(Decoration.node(pos, pos + node.nodeSize, {class: 'document-pending-image'}));
        });
        return DecorationSet.create(state.doc, decorations);
      } } })];
    },
  });

  function applyReviewSelection(view, selection) {
    view.dispatch(view.state.tr.setSelection(selection));
    view.focus();
    // A non-editable ProseMirror view does not always move the native range.
    // Keep it in sync, or a delayed selectionchange can erase a keyboard range.
    if (!(selection instanceof TextSelection)) return;
    try {
      const anchor = view.domAtPos(selection.anchor);
      const head = view.domAtPos(selection.head);
      window.getSelection()?.setBaseAndExtent(anchor.node, anchor.offset, head.node, head.offset);
    } catch (_) { /* The persistent decoration still shows a valid editor range. */ }
  }

  function showError(message) {
    const displayed = message || imageUploadError;
    errorBox.textContent = displayed; errorBox.hidden = !displayed;
  }
  function pendingAttachment() { return Boolean(form?.querySelector('input[type=file]:not([data-document-image-input])')?.files?.length); }
  function setDirty() {
    dirty = true; changeSerial++;
    if (!uploading && !saving) status.textContent = autosavePaused ? 'Автосохранение остановлено: требуется обновить страницу' : 'Есть несохранённые изменения';
    scheduleAutosave();
  }
  function scheduleAutosave(delay = 1400) {
    if (!canEdit || !form || submitting || manualWaiting || autosavePaused) return;
    clearTimeout(autosaveTimer);
    autosaveTimer = setTimeout(saveAutomatically, delay);
  }
  function csrfToken() { return form?.querySelector('input[name=csrfmiddlewaretoken]')?.value || ''; }
  async function ensurePrepared() {
    if (root.dataset.imageUploadUrl && root.dataset.autosaveUrl) return;
    if (preparing) return preparing;
    preparing = (async () => {
      const data = new FormData();
      data.append('token', prepareToken);
      if (root.dataset.divisionId) data.append('division', root.dataset.divisionId);
      const response = await fetch(sameOriginURL(root.dataset.prepareUrl), {method: 'POST', credentials: 'same-origin', headers: {'X-CSRFToken': csrfToken(), 'Accept': 'application/json'}, body: data});
      let result = {}; try { result = await response.json(); } catch (_) { /* Login and network errors can return HTML. */ }
      if (!response.ok) throw new Error(result.error || 'Не удалось создать черновик. Проверьте соединение и повторите попытку.');
      if (!UUID.test(result.work_id || '') || !Number.isInteger(result.revision)) throw new Error('Некорректный ответ при подготовке черновика. Обновите страницу.');
      const editURL = sameOriginURL(result.edit_url);
      root.dataset.imageUploadUrl = sameOriginURL(result.upload_url);
      root.dataset.autosaveUrl = sameOriginURL(result.autosave_url);
      root.dataset.workId = result.work_id;
      root.dataset.documentWorkId = result.work_id;
      form.action = editURL;
      const revision = form.querySelector('[name=expected_revision]');
      if (revision) revision.value = String(result.revision);
      if (form.dataset.topicsUrl) {
        const topics = new URL(form.dataset.topicsUrl, location.href);
        topics.searchParams.set('work', result.work_id);
        form.dataset.topicsUrl = topics.pathname + topics.search;
      }
      history.replaceState(history.state, '', editURL);
      root.dispatchEvent(new CustomEvent('document-editor:prepared', {detail: result}));
    })();
    try { await preparing; } finally { preparing = null; }
  }
  async function saveAutomatically() {
    if (root.dataset.documentDisabled === 'true' || !canEdit || !dirty || saving || uploading || submitting || manualWaiting || autosavePaused) return;
    clearTimeout(autosaveTimer);
    saving = (async () => {
      status.textContent = 'Сохранение текста и данных…';
      if (retrySave) retrySave.hidden = true;
      try {
        await ensurePrepared();
        writeFields();
        const serial = changeSerial;
        const data = new FormData(form);
        form.querySelectorAll('input[type=file]').forEach(input => { if (input.name) data.delete(input.name); });
        data.delete('intent');
        const response = await fetch(sameOriginURL(root.dataset.autosaveUrl), {method: 'POST', credentials: 'same-origin', headers: {'X-CSRFToken': csrfToken(), 'Accept': 'application/json'}, body: data});
        let result = {}; try { result = await response.json(); } catch (_) { /* A lost login may return an HTML page. */ }
        if (response.redirected) { autosavePaused = true; throw new Error('Сеанс завершён. Скопируйте изменения и войдите в учётную запись снова.'); }
        if (!response.ok) {
          if (response.status === 409) {
            autosavePaused = true;
            throw new Error('Черновик изменён в другой вкладке. Здесь сохранение остановлено. Скопируйте свои изменения и обновите страницу, чтобы загрузить последнюю версию.');
          }
          if (response.status === 403 || response.status === 401 || response.redirected) autosavePaused = true;
          const validation = result.errors ? Object.values(result.errors).flat().join(' ') : '';
          throw new Error([result.error, validation].filter(Boolean).join(' ') || 'Автосохранение не удалось. Ваши изменения остаются в редакторе.');
        }
        if (!Number.isInteger(result.revision)) throw new Error('Не удалось подтвердить сохранение. Обновите страницу после копирования своих изменений.');
        const revision = form.querySelector('[name=expected_revision]');
        if (revision) revision.value = String(result.revision);
        savedSerial = serial;
        dirty = changeSerial !== serial;
        status.textContent = dirty ? 'Есть новые изменения — сохраняем…' : pendingAttachment() ? 'Текст и данные сохранены. Приложение сохраните кнопкой «Сохранить черновик».' : 'Сохранено автоматически';
        showError('');
      } catch (error) {
        dirty = true;
        status.textContent = autosavePaused ? 'Автосохранение остановлено' : 'Не сохранено — проверьте соединение и данные';
        showError(error.message || 'Не удалось сохранить. Ваши изменения остаются в редакторе.');
        if (retrySave) retrySave.hidden = autosavePaused;
      }
    })();
    try { await saving; } finally {
      saving = null;
      if (dirty && savedSerial && savedSerial < changeSerial && !manualWaiting && !autosavePaused && (errorBox.hidden || (imageUploadError && errorBox.textContent === imageUploadError))) scheduleAutosave(350);
    }
  }
  function writeFields() {
    if (!editor) return;
    if (bodyInput) bodyInput.value = JSON.stringify(editor.getJSON());
    if (commentsInput) commentsInput.value = JSON.stringify(comments);
  }

  function anchors(id) {
    const fragments = [];
    editor.state.doc.descendants((node, pos) => {
      if (node.isText && node.marks.some(mark => mark.type.name === 'comment' && mark.attrs.id === id)) fragments.push({ from: pos, to: pos + node.nodeSize, text: node.text, image: false });
      if (node.type.name === 'image' && (node.attrs.commentIds || []).includes(id)) fragments.push({ from: pos, to: pos + node.nodeSize, text: 'Изображение', image: true });
    });
    return fragments;
  }

  function highlightActive() {
    root.querySelectorAll('[data-comment-id]').forEach(element => element.classList.toggle('document-active-anchor', element.dataset.commentId === activeComment));
    root.querySelectorAll('img[data-comment-ids]').forEach(element => element.classList.toggle('document-active-anchor', element.dataset.commentIds.split(' ').includes(activeComment)));
  }

  function imageById(id) {
    if (!id || !editor) return null;
    let found = null;
    editor.state.doc.descendants((node, pos) => {
      if (node.type.name === 'image' && node.attrs.id === id) found = {node, pos};
    });
    return found;
  }

  function selectedImage() {
    if (!editor || !canEdit) return null;
    const selection = editor.state.selection;
    if (selection instanceof NodeSelection && selection.node.type.name === 'image') return {node: selection.node, pos: selection.from};
    // Inputs in the inspector may own browser focus while the image remains
    // the editing target. Use its persistent id, never a stale numeric position.
    return imageDescription?.contains(document.activeElement) ? imageById(activeImageId) : null;
  }

  function showImageInspector(visible, newTarget = false) {
    if (!imageDescription) return;
    const opening = imageDescription.hidden;
    imageDescription.removeAttribute('popover');
    imageDescription.hidden = !visible;
    imageDescription.querySelectorAll('input,select').forEach(input => {input.disabled=!visible;});
    if (visible) root.dataset.imageInspectorOpen='true';
    else delete root.dataset.imageInspectorOpen;
    if (visible && (opening || newTarget)) {
      const sidebar = imageDescription.closest('.document-sidebar');
      if (sidebar) sidebar.scrollTop = 0;
    }
  }

  function imageCaret(side, paragraph = false) {
    const image = selectedImage() || imageById(activeImageId);
    if (!image) return;
    const position = side === 'before' ? image.pos : image.pos + image.node.nodeSize;
    activeImageId = null;
    showImageInspector(false);
    const chain = editor.chain().setTextSelection(position);
    if (paragraph) chain.splitBlock();
    chain.run();
    // Closing a popover releases browser focus immediately. Tiptap's focus
    // command waits for an animation frame, leaving a stale image range in the
    // meantime; fast typing can then replace the image. Restore both ranges
    // synchronously before accepting another key.
    editor.view.focus();
    const selection = editor.state.selection;
    if (selection instanceof TextSelection) {
      try {
        const anchor = editor.view.domAtPos(selection.anchor);
        const head = editor.view.domAtPos(selection.head);
        window.getSelection()?.setBaseAndExtent(anchor.node, anchor.offset, head.node, head.offset);
      } catch (_) { /* The valid editor selection remains the fallback. */ }
    }
    updateTools();
  }

  function selectClickedImage(view, event) {
    if (!canEdit) return false;
    const target = event.target.closest?.('img[data-image-id]');
    if (!target || !view.dom.contains(target)) return false;
    const image = imageById(target.dataset.imageId);
    if (!image) return false;
    view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, image.pos)));
    view.focus(); updateTools(); event.preventDefault();
    return true;
  }

  function focusComment(id) {
    activeComment = id;
    const fragments = anchors(id);
    if (fragments.length) {
      const from = fragments[0].from;
      // A shared note can have disjoint anchors. Select only the first
      // anchor for navigation; active-anchor decoration highlights every part
      // without selecting the unrelated text between them.
      const to = fragments[0].to;
      const selection = fragments.length === 1 && fragments[0].image ? NodeSelection.create(editor.state.doc, from) : TextSelection.create(editor.state.doc, from, to);
      if (canComment) { editor.view.dom.focus({preventScroll: true}); applyReviewSelection(editor.view, selection); }
      else { editor.view.dispatch(editor.state.tr.setSelection(selection)); editor.view.focus(); }
      const target = root.querySelector(`[data-comment-id="${id}"]`) || Array.from(root.querySelectorAll('img[data-comment-ids]')).find(element => element.dataset.commentIds.split(' ').includes(id));
      if (target) target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    highlightActive();
    list.querySelectorAll('[data-comment-card]').forEach(card => card.classList.toggle('is-active', card.dataset.commentCard === id));
  }

  function removeAnchors(id) {
    let transaction = editor.state.tr;
    editor.state.doc.descendants((node, pos) => {
      node.marks.forEach(mark => { if (mark.type.name === 'comment' && mark.attrs.id === id) transaction = transaction.removeMark(pos, pos + node.nodeSize, mark); });
      if (node.type.name === 'image' && (node.attrs.commentIds || []).includes(id)) transaction = transaction.setNodeMarkup(pos, undefined, { ...node.attrs, commentIds: node.attrs.commentIds.filter(value => value !== id) });
    });
    if (transaction.docChanged) editor.view.dispatch(transaction.setMeta('addToHistory', false));
  }

  function closeComposer() {
    composer.hidden = true;
    commentInput.value = '';
    composerSelection = null;
    composerFragments = [];
    composerId = null;
  }

  function renderComments() {
    list.replaceChildren();
    const active = comments.filter(comment => !comment.resolved);
    root.querySelector('[data-document-comment-count]').textContent = String(active.length);
    root.querySelector('[data-document-empty-comments]').hidden = active.length > 0;
    active.forEach(comment => {
      const fragments = anchors(comment.id);
      const card = document.createElement('section');
      card.className = 'document-comment-card' + (activeComment === comment.id ? ' is-active' : '');
      card.dataset.commentCard = comment.id;
      if (suggestionsController?.renderComment(comment, card)) { list.append(card); return; }
      const quote = document.createElement('button');
      quote.type = 'button'; quote.className = 'document-comment-quote';
      quote.textContent = fragments.length ? fragments.map(fragment => fragment.text).join(' ').slice(0, 150) : 'Фрагмент удалён или изменён';
      quote.disabled = fragments.length === 0;
      quote.title = fragments.length ? 'Перейти к фрагменту' : 'Отметьте замечание выполненным после исправления';
      quote.addEventListener('click', () => focusComment(comment.id));
      const text = document.createElement('p'); text.className = 'document-comment-text'; text.textContent = comment.text;
      card.append(quote, text);
      if (!fragments.length) {
        const note = document.createElement('p'); note.className = 'document-anchor-missing';
        note.textContent = canEdit ? 'Фрагмента больше нет. После исправления отметьте замечание выполненным.' : 'Связанный фрагмент недоступен.';
        card.append(note);
      }
      if (canEdit) {
        const label = document.createElement('label'); label.className = 'document-resolve';
        const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.setAttribute('aria-label', 'Замечание выполнено: ' + comment.text.slice(0, 80));
        const caption = document.createElement('span'); caption.textContent = 'Замечание выполнено';
        checkbox.addEventListener('change', () => {
          if (!checkbox.checked) return;
          comment.resolved = true;
          removeAnchors(comment.id);
          if (activeComment === comment.id) activeComment = null;
          setDirty(); writeFields(); renderComments(); highlightActive();
        });
        label.append(checkbox, caption); card.append(label);
      }
      if (canComment) {
        const actions = document.createElement('div'); actions.className = 'document-comment-actions';
        const edit = document.createElement('button'); edit.type = 'button'; edit.className = 'document-comment-action'; edit.textContent = 'Изменить';
        edit.addEventListener('click', () => {
          composerId = comment.id; composerSelection = null; composer.hidden = false;
          commentInput.value = comment.text; anchorPreview.textContent = fragments.map(fragment => fragment.text).join(' ').slice(0, 150) || 'Замечание к фрагменту';
          root.querySelector('[data-document-comment-save]').textContent = 'Сохранить';
          commentInput.focus();
        });
        const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'document-comment-action'; remove.textContent = 'Удалить';
        remove.addEventListener('click', () => {
          comments = comments.filter(item => item.id !== comment.id);
          removeAnchors(comment.id); setDirty(); writeFields(); renderComments();
        });
        actions.append(edit, remove); card.append(actions);
      }
      list.append(card);
    });
    highlightActive();
  }

  function updateTools() {
    if (!editor || reviewPointerSelecting) return;
    root.querySelectorAll('[data-document-command]').forEach(button => {
      const name = button.dataset.documentCommand;
      if (['bold', 'italic', 'underline', 'strike', 'code', 'bulletList', 'orderedList', 'link'].includes(name)) button.setAttribute('aria-pressed', String(editor.isActive(name)));
      if (name === 'undo') button.disabled = !editor.can().undo();
      if (name === 'redo') button.disabled = !editor.can().redo();
      if (name === 'indent') button.disabled = !editor.can().sinkListItem('listItem');
      if (name === 'outdent') button.disabled = listItemDepth(editor.state.selection) < 2 || !editor.can().liftListItem('listItem');
      if (name === 'image') button.disabled = uploading;
    });
    tableInspector?.update();
    if (listStyleSelect) listStyleSelect.value = editor.getAttributes('orderedList').type || '1';
    if (listStartInput) { listStartInput.disabled = !editor.isActive('orderedList'); if (document.activeElement !== listStartInput) listStartInput.value = editor.getAttributes('orderedList').start || 1; }
    if (formatSelect) {
      const heading = [1, 2, 3, 4, 5, 6].find(level => editor.isActive('heading', { level }));
      formatSelect.value = heading ? 'heading-' + heading : editor.isActive('codeBlock') ? 'codeBlock' : editor.isActive('blockquote') ? 'blockquote' : 'paragraph';
    }
    const block = editor.getAttributes(editor.isActive('heading') ? 'heading' : 'paragraph');
    const textStyle = editor.getAttributes('textStyle');
    if (alignmentSelect) alignmentSelect.value = block.textAlign || 'left';
    if (lineHeightSelect) lineHeightSelect.value = block.lineHeight || '1.5';
    if (fontSelect) fontSelect.value = textStyle.fontFamily || 'Manrope';
    if (sizeSelect) sizeSelect.value = String(textStyle.fontSize || 14);
    if (colorSelect) colorSelect.value = textStyle.color || '#172c25';
    if (addButton) {
      addButton.disabled = editor.state.selection.empty;
      const hint = root.querySelector('[data-document-selection-hint]');
      const selection = composerSelection ? composerSelection.resolve(editor.state.doc) : editor.state.selection;
      const text = editor.state.doc.textBetween(selection.from, selection.to, ' ', ' ').trim();
      let images = 0;
      editor.state.doc.nodesBetween(selection.from, selection.to, node => { if (node.type.name === 'image') images++; });
      if (hint) hint.textContent = selection.empty ? 'Выделите текст, изображение или их сочетание.' : `Выделено: ${text.length} знаков${images ? `, изображений: ${images}` : ''}.`;
      const preview = root.querySelector('[data-document-selection-preview]');
      if (preview) { preview.hidden = selection.empty; preview.textContent = [text.slice(0, 120), images ? `Изображений: ${images}` : ''].filter(Boolean).join(' · '); }
      addButton.disabled = !pendingFragments.length && (selection.empty || (!text && !images));
      const fragmentCount = root.querySelector('[data-document-fragment-count]');
      if (fragmentCount) fragmentCount.textContent = pendingFragments.length ? `Сохранено фрагментов: ${pendingFragments.length}` : '';
      root.querySelector('[data-document-capture-fragment]')?.toggleAttribute('disabled', selection.empty);
      root.querySelector('[data-document-clear-fragments]')?.toggleAttribute('disabled', !pendingFragments.length);
    }
    if (imageDescription) {
      const image = selectedImage();
      const newTarget = Boolean(image && image.node.attrs.id !== activeImageId);
      activeImageId = image?.node.attrs.id || null;
      showImageInspector(Boolean(image), newTarget);
      if (image) {
        const attrs = image.node.attrs;
        if (imageAlt && document.activeElement !== imageAlt) imageAlt.value = attrs.alt || '';
        if (imageWidth && document.activeElement !== imageWidth) {
          imageWidth.value = attrs.width || '';
          imageWidth.setCustomValidity(''); imageWidth.removeAttribute('aria-invalid');
        }
        const layout = attrs.layout || (attrs.float ? 'wrap' : 'block');
        if (imageLayout) imageLayout.value = layout;
        if (imageFloat) { imageFloat.value = attrs.float || 'left'; imageFloat.disabled = layout !== 'wrap'; imageFloat.closest('div').hidden = layout !== 'wrap'; }
      }
    }
  }

  function onChanged() {
    if (!ready) return;
    if (!purging) {
      purging = true;
      comments.filter(comment => comment.resolved).forEach(comment => removeAnchors(comment.id));
      purging = false;
    }
    setDirty(); writeFields(); renderComments(); updateTools();
  }

  function plainTextPaste(text) {
    if (!text) return;
    try { editor.chain().focus().insertContent(parseMarkdown(text).content).run(); } catch (error) { showError(error.message); }
  }

  async function uploadImages(files) {
    if (!canEdit || uploading) return;
    const images = Array.from(files).filter(file => file.type.startsWith('image/'));
    if (!images.length) { showError('Выберите изображение PNG, JPEG или WebP.'); return; }
    if (images.length > 10) { showError('Добавляйте не более 10 изображений за один раз.'); return; }
    const maxBytes = Number(root.dataset.maxImageBytes) || 5 * 1024 * 1024;
    if (images.some(file => !['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size < 1 || file.size > maxBytes)) { showError('Допустимы PNG, JPEG и WebP размером до ' + (maxBytes / 1024 / 1024).toLocaleString('ru-RU') + ' МиБ.'); return; }
    let url;
    const csrf = form?.querySelector('input[name="csrfmiddlewaretoken"]')?.value || document.querySelector('input[name="csrfmiddlewaretoken"]')?.value;
    if (!csrf) { showError('Не удалось подтвердить запрос. Обновите страницу.'); return; }
    if (!imageSelection) imageSelection = editor.state.selection.getBookmark();
    uploading = true; imageUploadError = ''; showError(''); status.textContent = 'Загрузка изображения…'; updateTools();
    let insertedImageId = null;
    let uploadFailed = false;
    try {
      await ensurePrepared();
      url = new URL(sameOriginURL(root.dataset.imageUploadUrl), location.href);
      editor.view.dispatch(closeHistory(editor.state.tr));
      for (const file of images) {
        const data = new FormData(); data.append('image', file);
        const response = await fetch(url.href, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf, 'Accept': 'application/json' }, body: data });
        let result = {}; try { result = await response.json(); } catch (_) { /* The server may return an HTML error page. */ }
        if (!response.ok) throw new Error(typeof result.error === 'string' ? result.error : response.status === 413 ? 'Изображение слишком большое.' : 'Не удалось загрузить изображение. Повторите попытку.');
        const id = String(result.id || ''); const src = imageSource(result.src);
        if (!UUID.test(id) || !src) throw new Error('Сервер вернул некорректное изображение. Обновите страницу.');
        if (imageSelection) {
          let selection = imageSelection.resolve(editor.state.doc);
          // Adding another image while an existing one is selected should
          // insert beside it instead of silently replacing the selected image.
          if (selection instanceof NodeSelection && selection.node.type.name === 'image') selection = TextSelection.near(editor.state.doc.resolve(selection.to));
          editor.view.dispatch(editor.state.tr.setSelection(selection));
        }
        editor.chain().focus().insertContent({ type: 'image', attrs: { id, src, alt: String(result.alt || ''), title: String(result.title || ''), commentIds: [], layout: nextImageLayout, float: nextImageLayout === 'wrap' ? nextImageSide : null } }).run();
        const inserted = imageById(id);
        if (inserted) {
          imageSelection = TextSelection.near(editor.state.doc.resolve(inserted.pos + inserted.node.nodeSize)).getBookmark();
          insertedImageId = id;
        }
      }
    } catch (error) {
      uploadFailed = true;
      imageUploadError = error.message || 'Не удалось загрузить изображение.';
      showError(imageUploadError);
    }
    finally {
      uploading = false; imageSelection = null;
      if (imageInput) imageInput.value = '';
      const inserted = imageById(insertedImageId);
      if (inserted) editor.chain().setNodeSelection(inserted.pos).focus().run();
      if (insertedImageId) editor.view.dispatch(closeHistory(editor.state.tr));
      status.textContent = uploadFailed ? (insertedImageId ? 'Часть изображений не загружена' : 'Изображение не загружено') : dirty ? 'Есть несохранённые изменения' : 'Документ загружен';
      updateTools(); if (dirty) scheduleAutosave(400);
    }
  }

  let initial;
  try {
    initial = JSON.parse(document.getElementById(root.dataset.initialId)?.textContent || '{}');
    comments = Array.isArray(initial.comments) ? initial.comments.filter(item => item && UUID.test(item.id || '') && typeof item.text === 'string').map(item => ({ ...item, id: item.id, text: item.text.slice(0, 3000), resolved: item.resolved === true })) : [];
    const body = initial.body?.type === 'doc' ? initial.body : emptyDocument();
    if (!Array.isArray(body.content) || !body.content.length) body.content = [{ type: 'paragraph' }];
    editor = new Editor({
      element: surface,
      extensions: [StarterKit.configure({ link:false, underline:false, trailingNode:false, code: false, codeBlock: false, heading: { levels: [1, 2, 3, 4, 5, 6] } }), Code.extend({excludes:''}), CodeBlock.extend({marks:'comment'}), DocumentTable, TableRow, TableCell, TableHeader, TaskList.extend({addKeyboardShortcuts(){return {};},addInputRules(){return [];}}), TaskItem.extend({addKeyboardShortcuts(){return {};},addInputRules(){return [];}}).configure({nested:true}), MarkdownTyping, Underline, SafeLink, Comment, LocalImage, Alignment, TextStyle, PendingSelection, ListNavigation],
      editable: canEdit,
      content: body,
      editorProps: {
        handleKeyDown(view, event) {
          if (canEdit && view.state.selection instanceof NodeSelection && view.state.selection.node.type.name === 'image' && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
            if (['Enter', 'ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp'].includes(event.key)) {
              imageCaret(['ArrowLeft', 'ArrowUp'].includes(event.key) ? 'before' : 'after', event.key === 'Enter');
              event.preventDefault(); return true;
            }
          }
          if (!canComment || !composer.hidden) return false;
          const {doc, selection} = view.state;
          let target = null;
          const shortcut = event.ctrlKey || event.metaKey;
          if (shortcut && event.key.toLowerCase() === 'a') {
            const first = TextSelection.atStart(doc).from, last = TextSelection.atEnd(doc).to;
            applyReviewSelection(view, TextSelection.create(doc, first, last)); event.preventDefault(); return true;
          }
          if (event.key === 'Home') target = shortcut ? TextSelection.atStart(doc).from : selection.$head.start();
          if (event.key === 'End') target = shortcut ? TextSelection.atEnd(doc).to : selection.$head.end();
          if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') target = reviewAdjacentPosition(doc, selection.head, event.key === 'ArrowLeft' ? -1 : 1, shortcut || event.altKey);
          if (target === null) return false;
          const anchor = event.shiftKey ? selection.anchor : target;
          applyReviewSelection(view, TextSelection.between(doc.resolve(anchor), doc.resolve(target)));
          event.preventDefault(); return true;
        },
        attributes: { class: 'document-prose', tabindex: '0', role: 'textbox', 'aria-label': canEdit ? 'Редактор текста работы' : 'Текст работы для проверки', 'aria-multiline': 'true', 'aria-readonly': String(!canEdit) },
        handleDOMEvents: {
          paste(view, event) {
            event.preventDefault();
            if (!canEdit) return true;
            const files = Array.from(event.clipboardData?.files || []);
            if (files.some(file => file.type.startsWith('image/'))) { imageSelection = view.state.selection.getBookmark(); uploadImages(files); }
            else plainTextPaste(event.clipboardData?.getData('text/plain') || '');
            return true;
          },
          drop(view, event) {
            if (!canEdit) { event.preventDefault(); return true; }
            if (view.dragging) return false;
            event.preventDefault();
            const coords = view.posAtCoords({ left: event.clientX, top: event.clientY });
            if (coords) editor.commands.setTextSelection(coords.pos);
            const files = Array.from(event.dataTransfer?.files || []);
            if (files.some(file => file.type.startsWith('image/'))) { imageSelection = view.state.selection.getBookmark(); uploadImages(files); }
            else plainTextPaste(event.dataTransfer?.getData('text/plain') || '');
            return true;
          },
          click(view, event) {
            if (selectClickedImage(view, event)) return true;
            const target = event.target.closest?.('[data-comment-id]');
            if (target && UUID.test(target.dataset.commentId || '')) { activeComment = target.dataset.commentId; highlightActive(); list.querySelectorAll('[data-comment-card]').forEach(card => card.classList.toggle('is-active', card.dataset.commentCard === activeComment)); }
            const link = event.target.closest?.('a[href]');
            if (link && !(event.ctrlKey || event.metaKey)) event.preventDefault();
            return false;
          },
          dblclick(view, event) { return selectClickedImage(view, event); },
        },
        handleClickOn(view, pos, node, nodePos, event, direct) {
          if (direct && node.type.name === 'image') {
            view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, nodePos)));
            view.focus();
            const ids = node.attrs.commentIds || [];
            if (ids.length) { activeComment = ids[0]; highlightActive(); }
            if (ready) updateTools();
            return true;
          }
          return false;
        },
      },
      onUpdate: onChanged,
      onSelectionUpdate: () => { if (ready) updateTools(); },
      onTransaction: ({ transaction, appendedTransactions = [] }) => {
        tableInspector?.onTransaction(transaction);
        suggestionsController?.onTransaction(transaction, appendedTransactions);
        if (transaction.docChanged) {
          if (imageSelection) imageSelection = imageSelection.map(transaction.mapping);
          if (composerSelection) composerSelection = composerSelection.map(transaction.mapping);
          pendingFragments = pendingFragments.map(bookmark=>bookmark.map(transaction.mapping));
          composerFragments = composerFragments.map(bookmark=>bookmark.map(transaction.mapping));
          if (linkSelection) linkSelection = linkSelection.map(transaction.mapping);
        }
      },
    });
  } catch (_) {
    showError('Не удалось открыть редактор. Скопируйте несохранённый текст, обновите страницу и повторите попытку.');
    status.textContent = 'Редактор недоступен';
    if (form) form.addEventListener('submit', event => { event.preventDefault(); showError('Документ не открыт. Обновите страницу перед сохранением.'); });
    return;
  }
  tableInspector = initTableInspector({editor,root,canEdit,showError});
  suggestionsController = initReviewSuggestions({editor,root,mode,getComments:()=>comments,setComments:value=>{comments=value;},onChanged,renderComments,showMessage:showError});
  form?.addEventListener('submit',event=>{if(suggestionsController && !suggestionsController.commitPending()){event.preventDefault();event.stopImmediatePropagation();}},true);
  ready = true;
  if (canComment) {
    // ProseMirror skips editing key handlers on non-editable views. Navigation
    // still needs to select ranges for review, so handle those keys directly.
    const reviewKeys = editor.options.editorProps.handleKeyDown;
    editor.view.dom.addEventListener('keydown', event => {
      if (reviewKeys(editor.view, event)) event.stopImmediatePropagation();
    }, true);
  }
  status.textContent = mode === 'read' ? 'Сохранённая версия' : canEdit ? 'Изменения сохраняются автоматически' : 'Решение и замечания сохраняются кнопкой формы';
  writeFields(); renderComments(); updateTools();
  root.documentEditor = { editor, mode, getState: () => ({ body: editor.getJSON(), comments: structuredClone(comments) }), focusComment, save: saveAutomatically, prepare: canEdit ? ensurePrepared : async()=>{}, markDirty: ()=>{if(canEdit)setDirty();} };
  form?.addEventListener('research-assets:changed',()=>{if(canEdit)setDirty();});
  root.dispatchEvent(new CustomEvent('document-editor:ready', { detail: { mode } }));

  root.querySelectorAll('[data-document-command]').forEach(button => {
    button.addEventListener('mousedown', event => {
      // Commit an inspector input before a toolbar command. Otherwise Tiptap's
      // deferred focus can fire its change event *after* Undo and immediately
      // reapply a stale image/table value, erasing the Redo branch.
      const active = document.activeElement;
      if (active?.matches('input,select,textarea') && active.closest('.document-sidebar') && root.contains(active)) active.blur();
      event.preventDefault();
    });
    button.addEventListener('click', () => {
      showError(''); const name = button.dataset.documentCommand;
      const commands = { bold: 'toggleBold', italic: 'toggleItalic', underline: 'toggleUnderline', strike: 'toggleStrike', bulletList: 'toggleBulletList', orderedList: 'toggleOrderedList', code: 'toggleCode', codeBlock: 'toggleCodeBlock', undo: 'undo', redo: 'redo' };
      if (commands[name]) editor.chain().focus()[commands[name]]().run();
      if (name === 'table') tableInspector.insert();
      if (name === 'image') {
        imageSelection = editor.state.selection.getBookmark();
        imageInsertPanel.hidden = !imageInsertPanel.hidden;
        if (!imageInsertPanel.hidden) { insertSide.closest('div').hidden = insertLayout.value !== 'wrap'; insertLayout.focus(); }
      }
      if (name === 'indent') editor.chain().focus().sinkListItem('listItem').run();
      if (name === 'outdent' && listItemDepth(editor.state.selection) >= 2) editor.chain().focus().liftListItem('listItem').run();
      if (name === 'clearFormatting') {
        const chain = editor.chain().focus();
        ['bold', 'italic', 'underline', 'strike', 'code', 'link', 'textStyle'].forEach(mark => chain.unsetMark(mark));
        chain.run();
      }
      if (name === 'link') {
        linkSelection = editor.state.selection.getBookmark();
        linkInput.value = editor.getAttributes('link').href || '';
        linkPanel.hidden = false; linkInput.focus();
      }
      updateTools();
    });
  });
  listStyleSelect?.addEventListener('change',()=>{
    const type=listStyleSelect.value; if(!['1','a','A','i','I'].includes(type))return;
    let chain=editor.chain().focus(); if(!editor.isActive('orderedList'))chain=chain.toggleOrderedList(); chain.updateAttributes('orderedList',{type}).run();
  });
  listStartInput?.addEventListener('change',()=>{const start=Number(listStartInput.value);if(Number.isInteger(start)&&start>=1&&start<=99999)editor.chain().focus().updateAttributes('orderedList',{start}).run();else showError('Начальное значение нумерации: от 1 до 99999.');});
  formatSelect?.addEventListener('change', () => {
    let chain = editor.chain().focus();
    if (formatSelect.value.startsWith('heading-')) chain = chain.setHeading({ level: Number(formatSelect.value.slice(-1)) });
    else if (formatSelect.value === 'codeBlock') chain = chain.setCodeBlock();
    else if (formatSelect.value === 'blockquote') chain = chain.setParagraph().toggleBlockquote();
    else { if (editor.isActive('blockquote')) chain = chain.toggleBlockquote(); chain = chain.setParagraph(); }
    chain.run(); updateTools();
  });
  alignmentSelect?.addEventListener('change', () => {
    if (!['left', 'center', 'right', 'justify'].includes(alignmentSelect.value)) return;
    editor.chain().focus().updateAttributes(editor.isActive('heading') ? 'heading' : 'paragraph', { textAlign: alignmentSelect.value }).run();
  });
  fontSelect?.addEventListener('change', () => { if (FONT_FAMILIES.includes(fontSelect.value)) editor.chain().focus().setMark('textStyle', {fontFamily: fontSelect.value}).run(); });
  sizeSelect?.addEventListener('change', () => { const size = Number(sizeSelect.value); if (FONT_SIZES.includes(size)) editor.chain().focus().setMark('textStyle', {fontSize: size}).run(); });
  colorSelect?.addEventListener('change', () => { if (/^#[0-9a-f]{6}$/i.test(colorSelect.value)) editor.chain().focus().setMark('textStyle', {color: colorSelect.value.toLowerCase()}).run(); });
  lineHeightSelect?.addEventListener('change', () => { if (LINE_HEIGHTS.includes(lineHeightSelect.value)) editor.chain().focus().updateAttributes(editor.isActive('heading') ? 'heading' : 'paragraph', {lineHeight: lineHeightSelect.value}).run(); });
  function changeImageAttribute(attributes) {
    const image = selectedImage();
    if (image) {
      const transaction = editor.state.tr.setNodeMarkup(image.pos, undefined, {...image.node.attrs, ...attributes});
      transaction.setSelection(NodeSelection.create(transaction.doc, image.pos));
      editor.view.dispatch(transaction);
    }
  }
  imageWidth?.addEventListener('change', () => {
    const invalidWidthMessage = 'Ширина изображения: от 120 до 1200 пикселей.';
    const width = imageWidth.value === '' ? null : Number(imageWidth.value);
    if (width !== null && (!Number.isInteger(width) || width < 120 || width > 1200)) {
      imageWidth.setCustomValidity(invalidWidthMessage); imageWidth.setAttribute('aria-invalid', 'true');
      showError(invalidWidthMessage); return;
    }
    imageWidth.setCustomValidity(''); imageWidth.removeAttribute('aria-invalid');
    if (errorBox.textContent === invalidWidthMessage) showError('');
    changeImageAttribute({width});
  });
  imageLayout?.addEventListener('change', () => {
    if (!['block', 'wrap'].includes(imageLayout.value)) return;
    nextImageLayout = imageLayout.value;
    changeImageAttribute({layout: nextImageLayout, float: nextImageLayout === 'wrap' ? nextImageSide : null});
    if (insertLayout) insertLayout.value = nextImageLayout;
    if (insertSide) { insertSide.disabled = nextImageLayout !== 'wrap'; insertSide.closest('div').hidden = nextImageLayout !== 'wrap'; }
  });
  imageFloat?.addEventListener('change', () => {
    if (!['left', 'right'].includes(imageFloat.value)) return;
    nextImageSide = imageFloat.value;
    changeImageAttribute({layout: 'wrap', float: nextImageSide});
    if (insertSide) insertSide.value = nextImageSide;
  });
  insertLayout?.addEventListener('change', () => {
    if (!['block', 'wrap'].includes(insertLayout.value)) return;
    nextImageLayout = insertLayout.value;
    if (insertSide) { insertSide.disabled = nextImageLayout !== 'wrap'; insertSide.closest('div').hidden = nextImageLayout !== 'wrap'; }
  });
  insertSide?.addEventListener('change', () => { if (['left', 'right'].includes(insertSide.value)) nextImageSide = insertSide.value; });
  root.querySelector('[data-document-image-choose]')?.addEventListener('click', () => imageInput.click());
  root.querySelector('[data-document-image-insert-cancel]')?.addEventListener('click', () => {
    imageInsertPanel.hidden = true;
    if (imageSelection) editor.view.dispatch(editor.state.tr.setSelection(imageSelection.resolve(editor.state.doc)));
    imageSelection = null; editor.view.focus();
    if (imageUploadError) { imageUploadError = ''; showError(''); }
  });
  retrySave?.addEventListener('click', () => saveAutomatically());
  imageInput?.addEventListener('change', () => { imageInsertPanel.hidden = true; uploadImages(imageInput.files); });
  imageAlt?.addEventListener('change', () => changeImageAttribute({alt: imageAlt.value.slice(0, 500)}));
  root.querySelector('[data-document-image-close]')?.addEventListener('click', () => {
    if (imageWidth && !imageWidth.checkValidity()) { imageWidth.reportValidity(); return; }
    imageCaret('after');
  });
  root.querySelector('[data-document-image-before]')?.addEventListener('click', () => imageCaret('before'));
  root.querySelector('[data-document-image-after]')?.addEventListener('click', () => imageCaret('after'));
  root.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !canEdit || imageDescription?.hidden) return;
    if (document.activeElement === imageAlt) changeImageAttribute({alt: imageAlt.value.slice(0, 500)});
    imageCaret('after'); event.preventDefault(); event.stopPropagation();
  }, true);
  function updateDocumentGeometry() {
    const toolbar = root.querySelector('.document-toolbar');
    if (toolbar) root.style.setProperty('--document-toolbar-height', `${Math.ceil(toolbar.getBoundingClientRect().height)}px`);
    if (!imageDescription?.hidden) showImageInspector(true);
  }
  if (canEdit && typeof ResizeObserver === 'function') {
    const observer = new ResizeObserver(updateDocumentGeometry);
    observer.observe(root);
    const toolbar = root.querySelector('.document-toolbar');
    if (toolbar) observer.observe(toolbar);
  }
  updateDocumentGeometry();
  root.querySelector('[data-document-link-apply]')?.addEventListener('click', () => {
    const href = safeHref(linkInput.value);
    if (!href) { showError('Введите корректную ссылку http, https или mailto.'); linkInput.setAttribute('aria-invalid', 'true'); return; }
    linkInput.removeAttribute('aria-invalid');
    if (linkSelection) editor.view.dispatch(editor.state.tr.setSelection(linkSelection.resolve(editor.state.doc)));
    if (editor.state.selection.empty) editor.chain().focus().insertContent({ type: 'text', text: href, marks: [{ type: 'link', attrs: { href } }] }).run();
    else editor.chain().focus().setMark('link', { href }).run();
    linkPanel.hidden = true; linkSelection = null; showError('');
  });
  root.querySelector('[data-document-link-remove]')?.addEventListener('click', () => {
    if (linkSelection) editor.view.dispatch(editor.state.tr.setSelection(linkSelection.resolve(editor.state.doc)));
    editor.chain().focus().extendMarkRange('link').unsetMark('link').run(); linkPanel.hidden = true; linkSelection = null;
  });
  root.querySelector('[data-document-link-cancel]')?.addEventListener('click', () => { linkPanel.hidden = true; linkSelection = null; });

  function selectedFragments(includeCurrent = true) {
    const selections = pendingFragments.map(bookmark=>bookmark.resolve(editor.state.doc));
    if(includeCurrent && !editor.state.selection.empty) selections.push(editor.state.selection);
    const ranges = selections.map(selection=>({from:selection.from,to:selection.to})).sort((a,b)=>a.from-b.from);
    const merged=[];
    for(const range of ranges) {
      const previous=merged[merged.length-1];
      if(previous && range.from<=previous.to) previous.to=Math.max(previous.to,range.to); else merged.push({...range});
    }
    return merged;
  }
  const captureFragment=root.querySelector('[data-document-capture-fragment]');
  captureFragment?.addEventListener('mousedown',event=>event.preventDefault());
  captureFragment?.addEventListener('click',()=>{
    if(!canComment || editor.state.selection.empty) return;
    if(pendingFragments.length>=30){showError('В одном замечании допускается до 30 отдельных фрагментов.');return;}
    pendingFragments=selectedFragments().map(range=>TextSelection.create(editor.state.doc,range.from,range.to).getBookmark());
    editor.view.dispatch(editor.state.tr.setSelection(TextSelection.near(editor.state.doc.resolve(editor.state.selection.to))));
    updateTools();
  });
  root.querySelector('[data-document-clear-fragments]')?.addEventListener('click',()=>{
    pendingFragments=[];composerFragments=[];closeComposer();
    editor.view.dispatch(editor.state.tr.setSelection(TextSelection.near(editor.state.doc.resolve(editor.state.selection.to))));updateTools();
  });
  addButton?.addEventListener('mousedown', event => event.preventDefault());
  addButton?.addEventListener('click', () => {
    if (!canComment) return;
    const ranges=selectedFragments();
    if(!ranges.length){showError('Выделите текст или изображение для замечания.');return;}
    if(ranges.length>30){showError('В одном замечании допускается до 30 отдельных фрагментов.');return;}
    if(comments.length>=100){showError('В документе допускается не более 100 замечаний.');return;}
    const labels=ranges.map(({from,to})=>{
      let images=0;editor.state.doc.nodesBetween(from,to,node=>{if(node.type.name==='image')images++;});
      return [editor.state.doc.textBetween(from,to,' ',' ').trim(),images?`Изображений: ${images}`:''].filter(Boolean).join(' · ');
    });
    composerFragments=ranges.map(range=>TextSelection.create(editor.state.doc,range.from,range.to).getBookmark());
    composerSelection=composerFragments[0];composerId=null;
    anchorPreview.textContent=labels.map((label,index)=>`${index+1}. ${label}`).join(' / ').slice(0,500);
    root.querySelector('[data-document-comment-save]').textContent='Добавить';
    composer.hidden=false;commentInput.value='';commentInput.focus();
    editor.view.dispatch(editor.state.tr.setMeta('addToHistory',false));showError('');
  });
  root.querySelector('[data-document-comment-cancel]')?.addEventListener('click', () => {
    closeComposer(); editor.view.dom.focus({preventScroll: true});
  });
  root.querySelector('[data-document-comment-save]')?.addEventListener('click', () => {
    const text = commentInput.value.trim();
    if (!text) { showError('Напишите замечание к выделенному фрагменту.'); commentInput.focus(); return; }
    if (text.length > 3000) { showError('Замечание должно содержать не более 3000 символов.'); return; }
    if (composerId) {
      const item = comments.find(comment => comment.id === composerId);
      if (item) item.text = text;
    } else if (composerSelection) {
      const selections = (composerFragments.length ? composerFragments : [composerSelection]).map(bookmark=>bookmark.resolve(editor.state.doc));
      const identity = newId();
      let transaction = editor.state.tr;
      const mark = editor.schema.marks.comment.create({ id: identity });
      for(const selection of selections) editor.state.doc.nodesBetween(selection.from, selection.to, (node, pos) => {
        if (node.isText) transaction = transaction.addMark(Math.max(selection.from, pos), Math.min(selection.to, pos + node.nodeSize), mark);
        if (node.type.name === 'image') transaction = transaction.setNodeMarkup(pos, undefined, { ...node.attrs, commentIds: [...new Set([...(node.attrs.commentIds || []), identity])] });
      });
      if (!transaction.docChanged) { showError('Выделение изменилось. Выделите фрагмент заново.'); return; }
      pendingFragments=[];
      comments.push({ id: identity, text, resolved: false });
      activeComment = identity;
      editor.view.dispatch(transaction.setMeta('addToHistory', false));
    } else return;
    closeComposer(); editor.view.dispatch(editor.state.tr.setSelection(TextSelection.near(editor.state.doc.resolve(editor.state.selection.to)))); setDirty(); writeFields(); renderComments(); showError('');
    editor.view.dom.focus({preventScroll: true});
  });

  // Defer toolbar previews until a pointer selection is complete. Revealing a
  // preview during a drag moves the document underneath the pointer and changes
  // which text lies at the same mouse coordinates. Decorations remain visible.
  editor.view.dom.addEventListener('pointerdown', event => {
    if (canComment && event.isPrimary && event.button === 0) {
      reviewPointerSelecting = true;
    }
  }, true);
  const finishReviewPointerSelection = () => {
    if (!reviewPointerSelecting) return;
    setTimeout(() => {
      reviewPointerSelecting = false;
      syncReviewNativeSelection(true);
      // ProseMirror can handle the drag itself on non-editable views, in which
      // case there is no native range to read. Its final state is authoritative.
      applyReviewSelection(editor.view, editor.state.selection);
      updateTools();
    }, 0);
  };
  document.addEventListener('pointerup', finishReviewPointerSelection);
  document.addEventListener('pointercancel', finishReviewPointerSelection);
  window.addEventListener('blur', () => { reviewPointerSelecting = false; });

  // Read-only views still synchronize native text selections with ProseMirror.
  function syncReviewNativeSelection(force = false) {
    if (!canComment || !ready || reviewPointerSelecting) return;
    const native = window.getSelection();
    if (!native || !native.rangeCount || (native.isCollapsed && (!composer.hidden || editor.state.selection instanceof NodeSelection))) return;
    const range = native.getRangeAt(0);
    if (!editor.view.dom.contains(range.startContainer) || !editor.view.dom.contains(range.endContainer)) return;
    try {
      const anchor = editor.view.posAtDOM(native.anchorNode, native.anchorOffset);
      const head = editor.view.posAtDOM(native.focusNode, native.focusOffset);
      if (force || editor.state.selection.anchor !== anchor || editor.state.selection.head !== head) applyReviewSelection(editor.view, TextSelection.between(editor.state.doc.resolve(anchor), editor.state.doc.resolve(head)));
    } catch (_) { /* Ignore transient selections while the browser changes focus. */ }
  }
  document.addEventListener('selectionchange', () => syncReviewNativeSelection());
  if (form) {
    if (canEdit) ['input', 'change'].forEach(name => form.addEventListener(name, event => {
      if (root.contains(event.target) || !event.target.matches('input,select,textarea') || event.target.type === 'hidden') return;
      setDirty();
    }));
    form.addEventListener('submit', async event => {
      if (uploading) { event.preventDefault(); showError('Дождитесь завершения загрузки изображения, затем сохраните документ.'); return; }
      if (canEdit && (saving || preparing)) {
        event.preventDefault();
        if (manualWaiting) return;
        const submitter = event.submitter;
        manualWaiting = true;
        status.textContent = 'Завершаем автосохранение…';
        await Promise.allSettled([saving, preparing].filter(Boolean));
        manualWaiting = false;
        if (!autosavePaused) form.requestSubmit(submitter || undefined);
        return;
      }
      if (autosavePaused && canEdit) { event.preventDefault(); showError('Сохранение остановлено, чтобы не перезаписать другую версию. Скопируйте изменения и обновите страницу.'); return; }
      clearTimeout(autosaveTimer);
      writeFields(); submitting = true;
    });
    form.addEventListener('invalid', () => { submitting = false; }, true);
  }
  window.addEventListener('beforeunload', event => {
    if ((!dirty && !pendingAttachment()) || submitting) return;
    event.preventDefault(); event.returnValue = '';
  });
}

function mountReadOnly(root) {
  if (root.dataset.readonlyInitialized === 'true') return;
  root.dataset.readonlyInitialized = 'true';
  const content = root.querySelector('[data-document-readonly-content]');
  const cards = Array.from(root.querySelectorAll('[data-readonly-comment-card]'));
  const count = root.querySelector('[data-document-readonly-count]');
  if (count) count.textContent = String(cards.length);
  const empty = root.querySelector('[data-readonly-empty]');
  if (empty) empty.hidden = cards.length > 0;
  function elements(id) {
    return [...content.querySelectorAll('[data-comment-id]')].filter(element => element.dataset.commentId === id).concat([...content.querySelectorAll('img[data-comment-ids]')].filter(element => element.dataset.commentIds.split(' ').includes(id)));
  }
  function select(id) {
    content.querySelectorAll('.document-active-anchor').forEach(element => element.classList.remove('document-active-anchor'));
    const targets = elements(id);
    targets.forEach(element => element.classList.add('document-active-anchor'));
    cards.forEach(card => card.classList.toggle('is-active', card.dataset.readonlyCommentCard === id));
    if (targets[0]) targets[0].scrollIntoView({block: 'center', behavior: 'smooth'});
  }
  cards.forEach(card => {
    const id = card.dataset.readonlyCommentCard;
    if (!UUID.test(id || '')) return;
    const button = card.querySelector('[data-readonly-comment]');
    if (!button) return;
    const targets = elements(id);
    button.textContent = targets.map(element => element.tagName === 'IMG' ? 'Изображение' : element.textContent).join(' ').slice(0, 150) || 'Фрагмент удалён или изменён';
    button.disabled = targets.length === 0;
    button.addEventListener('click', () => select(id));
  });
  content.addEventListener('click', event => {
    const target = event.target.closest?.('[data-comment-id],img[data-comment-ids]');
    const id = target?.dataset.commentId || target?.dataset.commentIds?.split(' ')[0];
    if (UUID.test(id || '')) select(id);
  });
}
function mountAll() {
  if (!document.documentElement.dataset.documentNavigationMeasured) {
    document.documentElement.dataset.documentNavigationMeasured = 'true';
    const header = document.querySelector('.site-header');
    const measureNavigation = () => {
      const fixed = header && ['sticky', 'fixed'].includes(getComputedStyle(header).position);
      document.documentElement.style.setProperty('--document-sticky-top', (fixed ? Math.ceil(header.getBoundingClientRect().height) + 8 : 12) + 'px');
    };
    measureNavigation();
    if (header && 'ResizeObserver' in window) new ResizeObserver(measureNavigation).observe(header);
    window.addEventListener('resize', measureNavigation, {passive: true});
  }
  document.querySelectorAll('[data-document-widget]').forEach(mount);
  document.querySelectorAll('[data-document-readonly]').forEach(mountReadOnly);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountAll);
else mountAll();
