import MarkdownIt from 'markdown-it';

// Parse text, never clipboard HTML. External image references remain labels;
// only the authenticated local upload route can create an image node.
const parser = new MarkdownIt({html: false, linkify: true, breaks: false, typographer: false});
function href(value) {
  try { const url = new URL(value); return ['http:', 'https:', 'mailto:'].includes(url.protocol) && !url.username && !url.password ? url.href : null; } catch (_) { return null; }
}
function inline(tokens = []) {
  const result = [], marks = [];
  const append = (text, extra = []) => { if (text) result.push({type:'text',text, ...(marks.length || extra.length ? {marks:[...marks, ...extra]} : {})}); };
  for (const token of tokens) {
    if (token.type === 'text') append(token.content);
    else if (token.type === 'code_inline') append(token.content,[{type:'code'}]);
    else if (token.type === 'softbreak') append('\n');
    else if (token.type === 'hardbreak') result.push({type:'hardBreak'});
    else if (token.type === 'image') append(token.content || '[Изображение]');
    else if (['strong_open','em_open','s_open','link_open'].includes(token.type)) {
      const type = {strong_open:'bold',em_open:'italic',s_open:'strike',link_open:'link'}[token.type];
      const address = type === 'link' ? href(token.attrGet('href')) : null;
      marks.push(type === 'link' ? {type,attrs:{href:address || 'https://invalid.local/'}, invalid:!address} : {type});
    } else if (['strong_close','em_close','s_close','link_close'].includes(token.type)) marks.pop();
    else if (token.content) append(token.content);
  }
  for (const node of result) if (node.marks) {
    node.marks = node.marks.filter(mark => !mark.invalid).map(({invalid,...mark}) => mark);
    if (!node.marks.length) delete node.marks;
  }
  return result;
}
export function parseMarkdown(text) {
  if (typeof text !== 'string' || text.length > 200000) throw new Error('Вставляйте до 200 000 символов за один раз.');
  const doc = {type:'doc',content:[]}, stack = [doc];
  const append = node => stack[stack.length-1].content.push(node);
  for (const token of parser.parse(text.replace(/\r\n?/g,'\n'),{})) {
    if (token.type === 'inline') { stack[stack.length-1].content.push(...inline(token.children)); continue; }
    if (token.type === 'fence' || token.type === 'code_block') {
      const language=(token.info||'').trim().split(/\s/)[0];
      append({type:'codeBlock',...(language && /^[A-Za-z0-9_+.-]{1,40}$/.test(language)?{attrs:{language}}:{}),content:token.content?[{type:'text',text:token.content.replace(/\n$/,'')}]:[]}); continue;
    }
    if (token.type === 'hr') { append({type:'horizontalRule'}); continue; }
    const names={paragraph:'paragraph',heading:'heading',blockquote:'blockquote',bullet_list:'bulletList',ordered_list:'orderedList',list_item:'listItem',table:'table',tr:'tableRow',th:'tableHeader',td:'tableCell'};
    const base=token.type.replace(/_(open|close)$/,'');
    if (!names[base]) continue;
    if (token.nesting===1) {
      const node={type:names[base],content:[]};
      if(base==='heading') node.attrs={level:Number(token.tag.slice(1))};
      if(base==='ordered_list') node.attrs={start:Number(token.attrGet('start')||1)};
      if(base==='th'||base==='td') {
        node.content=[{type:'paragraph',content:[]}];
        const alignment=(token.attrGet('style')||'').match(/^text-align:(left|center|right)$/)?.[1];
        if(alignment)node.attrs={align:alignment};
      }
      append(node); stack.push(node);
      if(base==='th'||base==='td') stack.push(node.content[0]);
    } else if(token.nesting===-1) { if(base==='th'||base==='td')stack.pop(); stack.pop(); }
  }
  return doc.content.length ? doc : {type:'doc',content:[{type:'paragraph'}]};
}
