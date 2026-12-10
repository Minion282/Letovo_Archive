import {Plugin, PluginKey, TextSelection, NodeSelection} from '@tiptap/pm/state';
import {Decoration, DecorationSet} from '@tiptap/pm/view';
import {Step, StepResult, Mapping} from '@tiptap/pm/transform';
import {closeHistory} from '@tiptap/pm/history';

const MAX_TEXT = 3000;
const CONTROLS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export const isSuggestion = comment => comment?.kind === 'suggestion' && comment.suggestion && comment.position;

// Annotation state lives outside the document JSON, but accepting a proposal
// belongs to the same Undo event as the text edit. A reversible empty step
// lets ProseMirror restore that state together with its document steps.
class SuggestionStatesStep extends Step {
  constructor(before, after) {
    super();
    this.before = before;
    this.after = after;
  }
  apply(doc) { return StepResult.ok(doc); }
  invert() { return new SuggestionStatesStep(this.after, this.before); }
  map(mapping) {
    const mapped = value => {
      const from = mapping.map(value.position.from, 1);
      const to = value.position.from === value.position.to ? from : mapping.map(value.position.to, -1);
      return {...value, position: {from, to: Math.max(from, to)}};
    };
    return new SuggestionStatesStep(this.before.map(mapped), this.after.map(mapped));
  }
}

/** Review proposals are annotations, never changes to the reviewed JSON. */
export function initReviewSuggestions({editor, root, mode, getComments, setComments,
  onChanged, renderComments, showMessage}) {
  const reviewing = mode === 'review';
  const editing = mode === 'edit';
  const pluginKey = new PluginKey('documentReviewSuggestions');
  const handlers = [];
  let pending = null;
  let destroyed = false;
  let refreshing = false;
  let composer = null;
  let input = null;
  let preview = null;
  let composerTitle = null;
  let notice = null;

  const listen = (target, event, callback, options) => {
    target?.addEventListener(event, callback, options);
    handlers.push(() => target?.removeEventListener(event, callback, options));
  };
  const rangeValid = range => range && Number.isInteger(range.from) && Number.isInteger(range.to)
    && range.from >= 0 && range.to >= range.from && range.to <= editor.state.doc.content.size;
  const quote = range => {
    if (!rangeValid(range)) return 'Фрагмент изменён';
    if (range.from === range.to) return 'Вставка текста';
    return editor.state.doc.textBetween(range.from, range.to, '\n', 'Изображение').trim().slice(0, 300) || 'Выбранный фрагмент';
  };
  const description = (range, text) => text === '' ? 'Предложение: удалить фрагмент'
    : range.from === range.to ? 'Предложение: вставить текст' : 'Предложение: заменить фрагмент';

  function refreshDecorations() {
    if (refreshing || destroyed) return;
    refreshing = true;
    queueMicrotask(() => {
      refreshing = false;
      if (!destroyed && !editor.isDestroyed) editor.view.dispatch(editor.state.tr.setMeta(pluginKey, true).setMeta('addToHistory', false));
    });
  }

  editor.registerPlugin(new Plugin({key: pluginKey,
    appendTransaction(transactions, oldState, newState) {
      if (!editing || !transactions.some(transaction => transaction.docChanged)
        || transactions.some(transaction => transaction.steps.some(step => step instanceof SuggestionStatesStep))) return null;
      const before = getComments().filter(isSuggestion).map(item => ({id: item.id, resolved: item.resolved, position: {...item.position}}));
      if (!before.length) return null;
      const mapping = new Mapping();
      transactions.forEach(transaction => mapping.appendMapping(transaction.mapping));
      const accepted = transactions.map(transaction => transaction.getMeta('suggestionAccepted')).filter(Boolean);
      const after = before.map(item => {
        if (accepted.includes(item.id)) return {...item, resolved: true};
        if (item.resolved) return item;
        const from = mapping.map(item.position.from, 1);
        const to = item.position.from === item.position.to ? from : mapping.map(item.position.to, -1);
        return {...item, position: {from, to: Math.max(from, to)}};
      });
      if (JSON.stringify(before) === JSON.stringify(after)) return null;
      return newState.tr.step(new SuggestionStatesStep(before, after));
    },
    props: {
    decorations(state) {
      const decorations = [];
      for (const item of [...getComments().filter(item=>!pending?.id || item.id!==pending.id), ...(pending ? [{id:'pending',kind:'suggestion',resolved:false,position:pending,suggestion:{text:input?.value||''}}] : [])]) {
        if (!isSuggestion(item) || item.resolved) continue;
        const {from, to} = item.position;
        if (from < 0 || to < from || to > state.doc.content.size) continue;
        if (from === to) {
          decorations.push(Decoration.widget(from, () => {
            const marker = element('span', 'document-suggestion-insert');
            marker.dataset.suggestionId = item.id;
            marker.setAttribute('aria-label', 'Предложение вставки текста');
            marker.title = item.suggestion.text;
            marker.textContent = 'Текст модератора';
            marker.contentEditable = 'false';
            return marker;
          }, {key: 'suggestion-' + item.id, side: 1}));
        } else state.doc.nodesBetween(from, to, (node, pos) => {
          if (node.isText) decorations.push(Decoration.inline(Math.max(from, pos), Math.min(to, pos + node.nodeSize), {
            class: 'document-suggestion-range', 'data-suggestion-id': item.id,
          }));
          if (node.type.name === 'image') decorations.push(Decoration.node(pos, pos + node.nodeSize, {
            class: 'document-suggestion-image', 'data-suggestion-id': item.id,
          }));
        });
      }
      return DecorationSet.create(state.doc, decorations);
    },
  }}));

  function changed() {
    onChanged();
    refreshDecorations();
  }

  function focusRange(range) {
    if (!rangeValid(range)) return;
    const {doc} = editor.state;
    const node = doc.nodeAt(range.from);
    const selection = node?.type.name === 'image' && range.to === range.from + node.nodeSize
      ? NodeSelection.create(doc, range.from)
      : TextSelection.between(doc.resolve(range.from), doc.resolve(range.to));
    editor.view.dispatch(editor.state.tr.setSelection(selection).scrollIntoView());
    editor.view.dom.focus({preventScroll: true});
    if (selection instanceof TextSelection) {
      try {
        const anchor = editor.view.domAtPos(selection.anchor), head = editor.view.domAtPos(selection.head);
        window.getSelection()?.setBaseAndExtent(anchor.node, anchor.offset, head.node, head.offset);
      } catch (_) { /* The ProseMirror selection and decoration remain valid. */ }
    }
  }

  function closeComposer(focus = false) {
    if (composer) composer.hidden = true;
    const previous = pending;
    pending = null;
    refreshDecorations();
    if (input) { input.value = ''; input.setCustomValidity(''); }
    if (focus && previous) focusRange(previous);
  }

  function ensureDecision() {
    const action = root.closest('form')?.elements.namedItem('action');
    if (action && action.value !== 'CHANGES_REQUESTED') {
      action.value = 'CHANGES_REQUESTED';
      action.dispatchEvent(new Event('change', {bubbles: true}));
    }
    if (notice) {
      notice.hidden = false;
      notice.textContent = 'Предложение будет отправлено автору на подтверждение.';
    }
  }

  function commitPending() {
    if (!pending || !composer || composer.hidden) return true;
    const text = input.value;
    if (text.length > MAX_TEXT || CONTROLS.test(text) || (pending.from === pending.to && text === '')) {
      showMessage(text.length > MAX_TEXT ? 'Правка должна содержать не более 3000 символов.' : 'Введите предлагаемый текст или отмените правку.');
      input.focus();
      return false;
    }
    if (!rangeValid(pending)) {
      showMessage('Выделение изменилось. Отмените правку и выберите фрагмент ещё раз.');
      return false;
    }
    const existing = pending.id ? getComments().find(item => item.id === pending.id) : null;
    if (!existing && getComments().length >= 100) {
      showMessage('В одной проверке допускается не более 100 замечаний и предложений.');
      return false;
    }
    if (existing) {
      existing.suggestion.text = text;
      existing.text = description(existing.suggestion, text);
    } else {
      const position = {from: pending.from, to: pending.to};
      setComments([...getComments(), {id: crypto.randomUUID(), text: description(position, text), resolved: false,
        kind: 'suggestion', suggestion: {...position, text}, position}]);
    }
    closeComposer();
    ensureDecision();
    showMessage('');
    changed();
    return true;
  }

  function begin(text = '', range = editor.state.selection, id = null) {
    if (!reviewing) return;
    if (pending && !commitPending()) return;
    if (!rangeValid(range)) { showMessage('Выберите место в тексте для правки.'); return; }
    // Ordinary comments and proposals have independent composers. Keep only
    // one open at a time so a typed proposal cannot look like a general note.
    const regular = root.querySelector('[data-document-comment-composer]');
    if (regular && !regular.hidden) {
      showMessage('Сначала сохраните или отмените открытое замечание.');
      return;
    }
    pending = {from: range.from, to: range.to, id};
    preview.textContent = quote(pending);
    composerTitle.textContent = pending.from === pending.to ? 'Текст для вставки' : 'Текст для замены';
    input.value = text;
    composer.hidden = false;
    refreshDecorations();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    showMessage('');
    // Review mode has no autosave: this also enables the leave-page warning.
    onChanged();
  }

  if (reviewing) {
    composer = element('section', 'document-comment-composer document-suggestion-composer');
    composer.dataset.documentSuggestionComposer = '';
    composer.hidden = true;
    composer.append(element('h4', '', 'Предложить правку'));
    preview = element('p', 'document-comment-quote document-suggestion-original');
    const label = element('label');
    composerTitle = element('span', '', 'Предлагаемый текст');
    input = element('textarea');
    input.rows = 4;
    input.maxLength = MAX_TEXT;
    input.dataset.documentSuggestionInput = '';
    input.setAttribute('aria-label', 'Предлагаемый текст правки');
    label.append(composerTitle, input);
    const hint = element('p', 'helptext', 'Исходный текст останется прежним. Для удаления фрагмента оставьте это поле пустым.');
    const actions = element('div', 'document-comment-actions document-suggestion-actions');
    const save = element('button', 'button small', 'Добавить правку');
    save.type = 'button';
    save.dataset.documentSuggestionSave = '';
    const cancel = element('button', 'button small secondary', 'Отмена');
    cancel.type = 'button';
    cancel.dataset.documentSuggestionCancel = '';
    actions.append(save, cancel);
    composer.append(preview, label, hint, actions);
    root.querySelector('[data-document-comment-list]')?.before(composer);
    notice = element('p', 'document-help');
    notice.setAttribute('role', 'status');
    notice.dataset.documentSuggestionNotice = '';
    notice.hidden = true;
    composer.before(notice);
    listen(save, 'click', () => commitPending());
    listen(cancel, 'click', () => closeComposer(true));
    listen(input, 'input', () => { input.setCustomValidity(''); onChanged(); });
    listen(input, 'keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); closeComposer(true); }
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); commitPending(); }
    });

    const propose = element('button', 'button small secondary', 'Предложить правку');
    propose.type = 'button';
    propose.dataset.documentProposeEdit = '';
    root.querySelector('[data-document-add-comment]')?.after(propose);
    listen(propose, 'mousedown', event => event.preventDefault());
    listen(propose, 'click', () => begin());

    listen(editor.view.dom, 'keydown', event => {
      if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
      let range = {from: editor.state.selection.from, to: editor.state.selection.to};
      let text;
      if (Array.from(event.key).length === 1) text = event.key;
      else if (event.key === 'Enter') text = '\n';
      else if (event.key === 'Backspace' || event.key === 'Delete') {
        text = '';
        if (range.from === range.to) {
          const $position = editor.state.doc.resolve(range.from);
          const before = event.key === 'Backspace';
          const adjacent = before ? $position.nodeBefore : $position.nodeAfter;
          if (!adjacent) {
            event.preventDefault(); event.stopImmediatePropagation();
            showMessage('Выделите фрагмент, который хотите предложить удалить.');
            return;
          }
          const characters = adjacent.isText ? Array.from(adjacent.text) : [];
          const width = adjacent.isText ? characters[before ? characters.length - 1 : 0].length : adjacent.nodeSize;
          range = before ? {from: range.from - width, to: range.to} : {from: range.from, to: range.to + width};
        }
      } else return;
      event.preventDefault(); event.stopImmediatePropagation();
      begin(text, range);
    }, true);
    listen(editor.view.dom, 'beforeinput', event => {
      if (event.defaultPrevented || !event.inputType?.startsWith('insert') || event.data === null) return;
      event.preventDefault(); event.stopImmediatePropagation();
      begin(event.data);
    }, true);
    listen(editor.view.dom, 'paste', event => {
      event.preventDefault(); event.stopImmediatePropagation();
      const text = event.clipboardData?.getData('text/plain') || '';
      if (text) begin(text);
      else showMessage('В предложении правки можно вставить текст. К изображению добавьте замечание.');
    }, true);
    listen(root.querySelector('[data-document-add-comment]'), 'click', event => {
      if (pending && !commitPending()) { event.preventDefault(); event.stopImmediatePropagation(); }
    }, true);
  }

  function accept(item) {
    if (!editing || item.resolved || !rangeValid(item.position)) return;
    try {
      const {from, to} = item.position;
      editor.view.dispatch(closeHistory(editor.state.tr));
      const transaction = editor.state.tr.insertText(item.suggestion.text, from, to);
      editor.view.dispatch(transaction.setMeta('suggestionAccepted', item.id).scrollIntoView());
      editor.view.dispatch(closeHistory(editor.state.tr));
      changed();
      showMessage('');
    } catch (_) {
      item.resolved = false;
      showMessage('Не удалось применить правку. Восстановите копию проверки или обновите страницу.');
      renderComments();
    }
  }

  function renderComment(item, card) {
    if (!isSuggestion(item)) return false;
    card.classList.add('document-suggestion-card');
    card.dataset.suggestionCard = item.id;
    card.append(element('p', 'eyebrow', 'Предложение правки'));
    const original = element('button', 'document-comment-quote document-suggestion-original', quote(item.position));
    original.type = 'button';
    original.title = 'Перейти к месту правки';
    original.disabled = !rangeValid(item.position);
    original.addEventListener('click', () => focusRange(item.position));
    const caption = element('p', 'document-comment-text', item.suggestion.text === '' ? 'Удалить этот фрагмент' : item.suggestion.from === item.suggestion.to ? 'Добавить текст:' : 'Заменить на:');
    card.append(original, caption);
    if (item.suggestion.text !== '') card.append(element('p', 'document-suggestion-proposed', item.suggestion.text));
    if (editing) {
      const label = element('label', 'document-resolve');
      const checkbox = element('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.documentAcceptSuggestion = item.id;
      checkbox.setAttribute('aria-label', 'Принять правку: ' + item.suggestion.text.slice(0, 80));
      checkbox.addEventListener('change', () => { if (checkbox.checked) accept(item); });
      label.append(checkbox, element('span', '', 'Принять правку'));
      card.append(label);
    } else if (reviewing) {
      const actions = element('div', 'document-comment-actions');
      const edit = element('button', 'document-comment-action', 'Изменить'); edit.type = 'button';
      const remove = element('button', 'document-comment-action', 'Удалить'); remove.type = 'button';
      edit.addEventListener('click', () => begin(item.suggestion.text, item.position, item.id));
      remove.addEventListener('click', () => {
        if (pending?.id === item.id) closeComposer();
        setComments(getComments().filter(comment => comment.id !== item.id));
        changed();
      });
      actions.append(edit, remove); card.append(actions);
    }
    return true;
  }

  function onTransaction(transaction, appendedTransactions = []) {
    const transactions = [transaction, ...appendedTransactions];
    if (!transactions.some(item => item.docChanged)) return;
    const mapping = new Mapping();
    transactions.forEach(item => mapping.appendMapping(item.mapping));
    for (const item of getComments()) {
      if (!isSuggestion(item) || item.resolved) continue;
      const from = mapping.map(item.position.from, 1);
      const to = item.position.from === item.position.to ? from : mapping.map(item.position.to, -1);
      item.position = {from, to: Math.max(from, to)};
    }
    if (pending) {
      const from = mapping.map(pending.from, 1);
      const to = pending.from === pending.to ? from : mapping.map(pending.to, -1);
      pending = {...pending, from, to: Math.max(from, to)};
    }
    // Run after mapping the other pending proposals: the step's snapshot
    // already belongs to the resulting document, including during Undo/Redo.
    for (const step of transactions.flatMap(item => item.steps)) {
      if (!(step instanceof SuggestionStatesStep)) continue;
      for (const snapshot of step.after) {
        const item = getComments().find(comment => comment.id === snapshot.id && isSuggestion(comment));
        if (item) { item.resolved = snapshot.resolved; item.position = {...snapshot.position}; }
      }
    }
    refreshDecorations();
  }

  return {
    renderComment, onTransaction, commitPending,
    hasPending: () => Boolean(pending),
    destroy() {
      destroyed = true;
      handlers.forEach(remove => remove());
      editor.unregisterPlugin(pluginKey);
      composer?.remove(); notice?.remove();
    },
  };
}
