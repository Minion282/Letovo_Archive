import { Table } from '@tiptap/extension-table';
import { TableMap } from '@tiptap/pm/tables';
import { TextSelection } from '@tiptap/pm/state';
import { closeHistory } from '@tiptap/pm/history';

const MAX_SIZE = 20;
const safeWidth = value => Number.isInteger(value) && value >= 40 && value <= 1200;
function columnWidths(node) {
  const widths = [];
  node.firstChild?.forEach(cell => {
    for (let index = 0; index < cell.attrs.colspan; index++) widths.push(safeWidth(cell.attrs.colwidth?.[index]) ? cell.attrs.colwidth[index] : 120);
  });
  return widths;
}
class DocumentTableView {
  constructor(node) {
    this.dom=document.createElement('div');this.dom.className='tableWrapper';
    this.table=document.createElement('table');this.dom.append(this.table);
    this.colgroup=document.createElement('colgroup');
    this.contentDOM=document.createElement('tbody');
    this.table.append(this.colgroup,this.contentDOM);
    this.update(node);
  }
  update(node) {
    if(node.type.name!=='table')return false;
    this.node=node;
    const attrs=node.attrs, widths=columnWidths(node), total=widths.reduce((sum,width)=>sum+width,0);
    const align=['center','right'].includes(attrs.align)?attrs.align:'left';
    this.table.dataset.tableAlign=align;this.table.dataset.tableWidth=String(total);this.table.dataset.tableUnit='px';
    this.table.style.width=total+'px';this.table.style.marginLeft=align==='left'?'0':'auto';this.table.style.marginRight=align==='right'?'0':'auto';
    while(this.colgroup.childElementCount>widths.length)this.colgroup.lastElementChild.remove();
    widths.forEach((width,index)=>{let col=this.colgroup.children[index];if(!col){col=document.createElement('col');this.colgroup.append(col);}col.style.width=width+'px';});
    return true;
  }
  ignoreMutation(mutation) {return mutation.type!=='selection'&&!this.contentDOM.contains(mutation.target);}
}
export const DocumentTable = Table.extend({
  addAttributes() {
    return { width: {default:null}, widthUnit: {default:null}, align: {default:null} };
  },
  addNodeView(){return ({node})=>new DocumentTableView(node);},
  renderHTML({node}) {
    const align=['center','right'].includes(node.attrs.align)?node.attrs.align:'left';
    const widths=columnWidths(node),total=widths.reduce((sum,width)=>sum+width,0);
    return ['div',{class:'tableWrapper'},['table', {'data-table-align':align,'data-table-width':total,'data-table-unit':'px',style:`width:${total}px;margin-left:${align==='left'?'0':'auto'};margin-right:${align==='right'?'0':'auto'}`},
      ['colgroup',{},...widths.map(width=>['col',{style:`width:${width}px`}])],['tbody',0]]];
  },
}).configure({resizable:false, View:null, cellMinWidth:40});

export function initTableInspector({editor,root,canEdit,showError}) {
  const panel = root.querySelector('[data-document-table-inspector]');
  if (!panel || !canEdit) return {update(){},onTransaction(){},insert(){}};
  const alignment = panel.querySelector('[data-table-alignment]');
  const rowInput = panel.querySelector('[data-table-rows]');
  const colInput = panel.querySelector('[data-table-columns]');
  const widthsPanel = panel.querySelector('[data-table-column-widths]');
  const shapeHint = panel.querySelector('[data-table-shape-hint]');
  let activePos = null, dismissed = null;
  function selected() {
    const {$from} = editor.state.selection;
    for (let depth = $from.depth; depth > 0; depth--) if ($from.node(depth).type.name === 'table') return {node:$from.node(depth),pos:$from.before(depth)};
    const node = editor.state.doc.nodeAt(editor.state.selection.from);
    if (node?.type.name === 'table') return {node,pos:editor.state.selection.from};
    if (panel.contains(document.activeElement) && activePos !== null) {
      const active = editor.state.doc.nodeAt(activePos);
      if (active?.type.name === 'table') return {node:active,pos:activePos};
    }
    return null;
  }
  function show(visible, newTarget=false) {
    const opening=panel.hidden;
    panel.removeAttribute('popover');
    panel.hidden=!visible;
    panel.querySelectorAll('input,select,button').forEach(input=>{input.disabled=!visible;});
    if(visible)root.dataset.tableInspectorOpen='true';else delete root.dataset.tableInspectorOpen;
    if(visible&&(opening||newTarget)) {
      const sidebar=panel.closest('.document-sidebar');
      if(sidebar)sidebar.scrollTop=0;
    }
  }
  function update(force=false) {
    const table = selected();
    if (!table) {activePos=null;dismissed=null;show(false);return;}
    const newTarget=activePos!==table.pos;
    activePos=table.pos;
    if (dismissed===table.pos && !force) return;
    dismissed=null;
    const map=TableMap.get(table.node);
    show(true,newTarget);
    alignment.value=table.node.attrs.align || 'left';
    if(document.activeElement!==rowInput)rowInput.value=map.height;
    if(document.activeElement!==colInput)colInput.value=map.width;
    const widths=columnWidths(table.node);
    shapeHint.textContent=`${map.height} × ${map.width} · ширина ${widths.reduce((a,b)=>a+b,0)} пикселей`;
    if(widthsPanel.childElementCount!==map.width) {
      widthsPanel.replaceChildren();
      widths.forEach((width,index)=>{
        const label=document.createElement('label');label.textContent=`Столбец ${index+1}`;
        const input=document.createElement('input');input.type='number';input.min='40';input.max='1200';input.step='1';input.value=width;input.dataset.tableColumn=String(index);input.setAttribute('aria-label',`Ширина столбца ${index+1}, пиксели`);
        input.addEventListener('input',()=>{if(safeWidth(Number(input.value)))changeColumn(index,input);});
        input.addEventListener('change',()=>changeColumn(index,input));label.append(input);widthsPanel.append(label);
      });
    }
    widthsPanel.querySelectorAll('input').forEach((input,index)=>{if(document.activeElement!==input)input.value=widths[index];});
  }
  function attrs(values) {
    const table=selected();if(!table)return;
    editor.view.dispatch(editor.state.tr.setNodeMarkup(table.pos,undefined,{...table.node.attrs,...values}));
    update();
  }
  function changeColumn(index,input) {
    const width=Number(input.value);
    if(!safeWidth(width)){input.setCustomValidity('Значение от 40 до 1200.');showError('Укажите ширину столбца от 40 до 1200 пикселей.');return;}
    input.setCustomValidity('');showError('');
    const table=selected();if(!table)return;
    const map=TableMap.get(table.node);let tr=editor.state.tr;
    const seen=new Set();
    for(let row=0;row<map.height;row++) {
      const cellPos=map.map[row*map.width+index];if(seen.has(cellPos))continue;seen.add(cellPos);
      const cell=table.node.nodeAt(cellPos);const rect=map.findCell(cellPos);
      const widths=Array.from({length:cell.attrs.colspan},(_,offset)=>safeWidth(cell.attrs.colwidth?.[offset])?cell.attrs.colwidth[offset]:120);
      if(widths[index-rect.left]===width)continue;
      widths[index-rect.left]=width;
      tr=tr.setNodeMarkup(table.pos+1+cellPos,undefined,{...cell.attrs,colwidth:widths});
    }
    if(tr.docChanged)editor.view.dispatch(tr);update();
  }
  function selectCell(table,row,col) {
    const map=TableMap.get(table.node), pos=table.pos+1+map.map[row*map.width+col]+2;
    editor.view.dispatch(editor.state.tr.setSelection(TextSelection.near(editor.state.doc.resolve(pos))));
  }
  function current(){const node=activePos===null?null:editor.state.doc.nodeAt(activePos);return node?.type.name==='table'?{node,pos:activePos}:selected();}
  function resize(rows,cols) {
    let table=current();if(!table)return;
    if(!Number.isInteger(rows)||!Number.isInteger(cols)||rows<1||cols<1||rows>MAX_SIZE||cols>MAX_SIZE){showError('Укажите от 1 до 20 строк и столбцов.');return;}
    let map=TableMap.get(table.node);
    if (rows === map.height && cols === map.width) {showError('');return;}
    let totalCells=0,tableCells=0;editor.state.doc.descendants(node=>{if(['tableCell','tableHeader'].includes(node.type.name))totalCells++;});table.node.descendants(node=>{if(['tableCell','tableHeader'].includes(node.type.name))tableCells++;});
    if(totalCells-tableCells+rows*cols>400){showError('В документе допускается не более 400 ячеек. Уменьшите размер таблицы.');return;}
    if(rows<map.height || cols<map.width) {
      let hasContent=false;const seen=new Set();
      for(let r=0;r<map.height;r++)for(let c=0;c<map.width;c++)if(r>=rows||c>=cols){const p=map.map[r*map.width+c];if(seen.has(p))continue;seen.add(p);const cell=table.node.nodeAt(p);if(cell.textContent.trim() || cell.content.content.some(n=>n.type.name!=='paragraph'||n.childCount))hasContent=true;}
      if(hasContent && !window.confirm('В удаляемых строках или столбцах есть содержимое. Удалить его? Изменение можно отменить кнопкой «Отменить».')){rowInput.value=map.height;colInput.value=map.width;update();return;}
    }
    // Table commands preserve merged-cell geometry and the surviving cells.
    // A single count change must undo separately from inserting the table or
    // editing a cell, even when these actions happen less than 500 ms apart.
    editor.view.dispatch(closeHistory(editor.state.tr));
    while(map.width>cols){selectCell(table,0,map.width-1);editor.commands.deleteColumn();table=current();map=TableMap.get(table.node);}
    while(map.height>rows){selectCell(table,map.height-1,0);editor.commands.deleteRow();table=current();map=TableMap.get(table.node);}
    while(map.width<cols){selectCell(table,0,map.width-1);editor.commands.addColumnAfter();table=current();map=TableMap.get(table.node);}
    while(map.height<rows){selectCell(table,map.height-1,0);editor.commands.addRowAfter();table=current();map=TableMap.get(table.node);}
    editor.view.dispatch(closeHistory(editor.state.tr));
    showError('');update(true);
  }
  alignment.addEventListener('change',()=>attrs({align:alignment.value}));
  const applyShape=()=>{
    if(rowInput.value===''||colInput.value==='')return;
    const rows=Number(rowInput.value),cols=Number(colInput.value);
    if(!Number.isInteger(rows)||!Number.isInteger(cols)||rows<1||cols<1||rows>MAX_SIZE||cols>MAX_SIZE)return;
    resize(rows,cols);
  };
  rowInput.addEventListener('input',applyShape);colInput.addEventListener('input',applyShape);
  for(const input of [rowInput,colInput]) input.addEventListener('change',()=>{
    if(!input.checkValidity()||input.value===''){showError('Укажите от 1 до 20 строк и столбцов.');const t=current();if(t){const m=TableMap.get(t.node);rowInput.value=m.height;colInput.value=m.width;}return;}
    applyShape();
  });
  panel.querySelector('[data-table-delete]').addEventListener('click',()=>{
    const table=current();if(!table)return;
    if(!window.confirm('Удалить таблицу вместе с её содержимым?'))return;
    editor.view.dispatch(closeHistory(editor.state.tr));
    selectCell(table,0,0);editor.commands.deleteTable();
    editor.view.dispatch(closeHistory(editor.state.tr));
    activePos=null;show(false);editor.view.focus();
  });
  panel.querySelector('[data-table-close]').addEventListener('click',()=>{dismissed=activePos;show(false);editor.view.focus();});
  root.addEventListener('keydown',event=>{if(event.key==='Escape'&&!panel.hidden){dismissed=activePos;show(false);editor.view.focus();}});
  editor.view.dom.addEventListener('click',event=>{if(event.target.closest('td,th')){dismissed=null;update(true);}});
  return {
    update,
    onTransaction(transaction){if(activePos!==null&&transaction.docChanged){const mapped=transaction.mapping.mapResult(activePos);activePos=mapped.deleted?null:mapped.pos;}},
    insert(){let cells=0;editor.state.doc.descendants(node=>{if(['tableCell','tableHeader'].includes(node.type.name))cells++;});if(cells+9>400){showError('В документе допускается не более 400 ячеек.');return;}dismissed=null;editor.chain().focus().insertTable({rows:3,cols:3,withHeaderRow:true}).run();update(true);},
  };
}
