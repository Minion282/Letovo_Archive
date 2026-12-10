"""Local-only actual editor Markdown, images and disjoint review acceptance."""
import copy,json,os,re,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18117').rstrip('/')
assert urlparse(BASE).hostname in ('127.0.0.1','localhost')
OUT=ROOT/'work'/'editor-v16'; SHOTS=OUT/'screenshots'
PASSWORD='Demo-Archive-2027!'
TITLE='Markdown и раздельные замечания V1.6 '+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
MD='''# Заголовок первого уровня

###### Заголовок шестого уровня

**Жирный** и *курсив*, ~~зачёркнутый~~, `код`, [источник](https://example.org/).

> Цитата исследования.

1. Первый пункт
2. Второй пункт

- [x] Выполнено
- [ ] Проверить

| Название | Значение |
| --- | --- |
| Первый | 42 |

```python
print("<script>код остаётся текстом</script>")
```

---

![Внешнее изображение](https://invalid.example/never-fetch.png)

<script>window.untrusted_executed=true</script>

ПЕРВЫЙ_ФРАГМЕНТ. '''+('Проверяем точность замечания в исследовании и сохранение исходного текста. '*8)+'''

ПРОМЕЖУТОК_НЕ_ВЫДЕЛЯТЬ. Текст между отдельными фрагментами остаётся без замечания.

ПОСЛЕДНИЙ_ФРАГМЕНТ. Отдельный вывод находится после промежуточного текста.
'''

def run():
 OUT.mkdir(exist_ok=True,parents=True);SHOTS.mkdir(exist_ok=True)
 img=OUT/'figure.png';Image.new('RGB',(480,280),(174,205,220)).save(img)
 report={'status':'running','passed':[],'javascript_errors':[],'proof':{}}
 def save(): (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 def record(name,**proof): report['passed'].append(name);report['proof'].update(proof);save();print('PASS',name,flush=True)
 with sync_playwright() as engine:
  browser=engine.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
  contexts={role:browser.new_context(viewport={'width':1440,'height':1100}) for role in ['student','moderator','guest']}
  pages={role:c.new_page() for role,c in contexts.items()};student,mod,guest=[pages[r] for r in ['student','moderator','guest']]
  for page in pages.values():
   page.set_default_timeout(20000);page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)));page.on('dialog',lambda d:d.accept())
  def go(page,path):
   response=page.goto(BASE+path);assert response and response.status==200,(path,response.status if response else None)
  def ready(page):
   page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
   assert not page.locator('[data-document-error]').is_visible(),page.locator('[data-document-error]').text_content()
  def state(page):return page.locator('[data-document-widget]').evaluate('r=>r.documentEditor.getState()')
  def login(page,role):
   go(page,'/accounts/login/');page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill(PASSWORD);page.locator('main button[type=submit]').click()
   go(page,'/accounts/divisions/');select=page.locator('#id_division')
   if select.count():select.select_option('1');page.get_by_role('button',name='Открыть раздел',exact=True).click()
  def saved(page):
   page.wait_for_function('document.querySelector("[data-document-status]").textContent.includes("Сохранено автоматически") || !document.querySelector("[data-document-error]").hidden',timeout=30000)
   assert not page.locator('[data-document-error]').is_visible(),page.locator('[data-document-error]').text_content()
  def paste(page,text):page.locator('.document-prose').evaluate('(e,text)=>{const d=new DataTransfer();d.setData("text/plain",text);e.dispatchEvent(new ClipboardEvent("paste",{bubbles:true,cancelable:true,clipboardData:d}));}',text)
  def scan(node,kind):return [node] if node['type']==kind else [c for child in node.get('content',[]) for c in scan(child,kind)]
  def strip_comments(node):
   result={k:v for k,v in node.items() if k not in ('marks','content')}
   marks=[m for m in node.get('marks',[]) if m['type']!='comment']
   if marks:result['marks']=marks
   if 'attrs' in result and 'commentIds' in result['attrs']:result['attrs']={k:v for k,v in result['attrs'].items() if k!='commentIds'}
   if 'content' in node:
    children=[]
    for child in node['content']:
     child=strip_comments(child)
     if children and child['type']=='text' and children[-1]['type']=='text' and child.get('marks',[])==children[-1].get('marks',[]):children[-1]['text']+=child['text']
     else:children.append(child)
    result['content']=children
   return result
  def select_text(locator,start,end):
   locator.click();locator.evaluate('''(element,[start,end])=>{const walker=document.createTreeWalker(element,NodeFilter.SHOW_TEXT);const nodes=[];let n;while(n=walker.nextNode())nodes.push(n);let current=0,a,b;for(const n of nodes){if(!a&&current+n.length>=start)a=[n,start-current];if(current+n.length>=end){b=[n,end-current];break;}current+=n.length;}getSelection().setBaseAndExtent(a[0],a[1],b[0],b[1]);}''',[start,end])
   expect(mod.locator('[data-document-capture-fragment]')).to_be_enabled()
  try:
   login(student,'student');login(mod,'moderator');go(student,'/research/new/');ready(student)
   student.locator('#id_title').fill(TITLE);student.locator('#id_abstract').fill('Вымышленная работа для проверки Markdown и замечаний к раздельным фрагментам.');student.locator('#id_keywords').fill('редактор, Markdown, замечания')
   categories=student.locator('#id_section option').evaluate_all('(items)=>items.filter(x=>x.value).map(x=>x.value)');student.locator('#id_section').select_option(categories[0])
   prose=student.locator('.document-prose');prose.click();prose.press_sequentially('**Жирный при вводе** ')
   assert scan(state(student)['body'],'text')[0].get('marks')==[{'type':'bold'}]
   prose.press('Enter');paste(student,MD)
   body=state(student)['body'];types={n['type'] for n in body['content']}
   assert {'heading','blockquote','orderedList','taskList','table','codeBlock','horizontalRule'}<=types,types
   marks={m['type'] for n in scan(body,'text') for m in n.get('marks',[])};assert {'bold','italic','strike','code','link'}<=marks,marks
   assert not student.evaluate('Boolean(window.untrusted_executed)');assert not prose.locator('script').count();assert not scan(body,'image')
   saved(student);record('Typing **text** formats immediately; Markdown paste supports six headings, styling, links, lists, tasks, tables, code and rules without executing HTML or fetching remote images')
   assert not student.locator('[data-document-image-alt]').count();assert not student.locator('[data-document-image-before],[data-document-image-after]').count()
   prose.press('Control+End');prose.press('Enter')
   for index in range(2):
    student.get_by_role('button',name='Изображение',exact=True).click();side=student.locator('[data-document-insert-side]');expect(side).to_be_hidden()
    student.locator('[data-document-insert-layout]').select_option('wrap');expect(side).to_be_visible();student.locator('[data-document-insert-layout]').select_option('block');expect(side).to_be_hidden()
    student.locator('[data-document-image-input]').set_input_files(str(img));expect(prose.locator('img.document-image')).to_have_count(index+1)
    panel=student.locator('[data-document-image-description]');expect(panel).to_be_visible();expect(student.locator('[data-document-image-float]')).to_be_hidden()
    assert prose.locator('img.document-image').nth(index).evaluate('e=>getComputedStyle(e).marginTop')=='0px'
    student.locator('[data-document-image-layout]').select_option('wrap');expect(student.locator('[data-document-image-float]')).to_be_visible();student.locator('[data-document-image-layout]').select_option('block');expect(student.locator('[data-document-image-float]')).to_be_hidden()
    student.locator('[data-document-image-close]').click();prose.press('Enter');prose.press_sequentially('Текст между изображениями остаётся самостоятельным. ');prose.press('Enter')
   saved(student);body_before=state(student)['body'];work_id=re.search(r'/research/([0-9a-f-]+)/',student.url).group(1);report['work_id']=work_id
   student.reload();ready(student);assert strip_comments(state(student)['body'])==strip_comments(body_before)
   record('Image controls have wrap Yes/No and show side only for Yes; removed extra buttons/alt field; block images have no top gap; Markdown and two local images survive autosave and reload')
   go(student,f'/research/{work_id}/submit/');student.locator('#id_confirm').check();student.get_by_role('button',name='Подтвердить отправку',exact=True).click()
   go(mod,f'/research/{work_id}/decision/');ready(mod);original=state(mod)['body'];reviewed_version_id=mod.locator('[name=version_pk]').input_value()
   first=mod.locator('.document-prose p').filter(has_text='ПЕРВЫЙ_ФРАГМЕНТ.').first
   first.scroll_into_view_if_needed();glyphs=first.evaluate('''p=>{const n=p.firstChild,lines=[];for(let i=0;i<n.length;i++){const r=document.createRange();r.setStart(n,i);r.setEnd(n,i+1);const b=r.getBoundingClientRect();if(!b.width)continue;let line=lines.find(l=>Math.abs(l.y-b.y)<1);if(!line){line={y:b.y,height:b.height,chars:[]};lines.push(line);}line.chars.push({left:b.left,right:b.right,i});}return lines;}''')
   assert len(glyphs)>3;begin=glyphs[1]['chars'][1];end=glyphs[2]['chars'][-2]
   mod.mouse.move(begin['left']+.5,glyphs[1]['y']+glyphs[1]['height']/2);mod.mouse.down();mod.mouse.move(end['right']-.5,glyphs[2]['y']+glyphs[2]['height']/2,steps=12);mod.mouse.up()
   pending=first.locator('.document-selection-range');expect(pending.first).to_be_visible();selected=''.join(pending.all_text_contents());expected=first.text_content()[begin['i']:end['i']+1];assert selected==expected,(selected,expected)
   styles=pending.first.evaluate('e=>({padding:getComputedStyle(e).paddingTop,background:getComputedStyle(e).backgroundImage,line:getComputedStyle(e).lineHeight})');assert styles['padding']=='0px' and 'linear-gradient' in styles['background']
   assert min(r['y'] for r in pending.evaluate_all('(els)=>els.flatMap(e=>[...e.getClientRects()].map(r=>({y:r.y})))'))>=glyphs[1]['y']-1
   mod.locator('[data-document-capture-fragment]').click()
   last=mod.locator('.document-prose p').filter(has_text='ПОСЛЕДНИЙ_ФРАГМЕНТ.').first;select_text(last,0,len('ПОСЛЕДНИЙ_ФРАГМЕНТ.'));mod.locator('[data-document-capture-fragment]').click()
   for image in mod.locator('.document-prose img.document-image').all():
    image.click();expect(mod.locator('[data-document-capture-fragment]')).to_be_enabled();mod.locator('[data-document-capture-fragment]').click()
   assert state(mod)['body']==original
   mod.locator('[data-document-add-comment]').click();mod.locator('[data-document-comment-input]').fill('Одно замечание к двум раздельным фрагментам и двум иллюстрациям.');assert state(mod)['body']==original
   mod.locator('[data-document-comment-save]').click();review=state(mod);assert len(review['comments'])==1
   identity=review['comments'][0]['id'];images=scan(review['body'],'image');assert len(images)==2 and all(image['attrs']['commentIds']==[identity] for image in images)
   gap=mod.locator('.document-prose p').filter(has_text='ПРОМЕЖУТОК_НЕ_ВЫДЕЛЯТЬ.').first;assert not gap.locator('[data-comment-id],.document-selection-range').count()
   assert strip_comments(review['body'])==strip_comments(original)
   mod.locator('[data-comment-card] .document-comment-quote').click();assert not gap.locator('.document-selection-range').count()
   record('A physical two-line selection underlays glyphs without touching the upper line; one comment targets separated text and two images while the gap and original JSON stay unchanged',comment_id=identity)
   mod.locator('#id_action').select_option('CHANGES_REQUESTED');mod.locator('#id_comment').fill('Исправьте отмеченные раздельные фрагменты.');mod.locator('#id_confirm').check();mod.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click();assert not mod.locator('.errorlist').count(),mod.locator('.errorlist').all_text_contents()
   go(student,f'/research/{work_id}/edit/');ready(student);returned=state(student);assert len(returned['comments'])==1;assert all(image['attrs']['commentIds']==[identity] for image in scan(returned['body'],'image'))
   student.locator('[data-comment-card] input[type=checkbox]').click();assert not student.locator('[data-comment-card]').count();assert all(not image['attrs']['commentIds'] for image in scan(state(student)['body'],'image'));saved(student)
   go(student,f'/research/{work_id}/submit/');expect(student.get_by_role('button',name='Подтвердить отправку',exact=True)).to_be_enabled()
   record('The same multi-fragment note returns to the student, resolves all anchors together and permits resubmission only after resolution')
   student.locator('#id_confirm').check();student.get_by_role('button',name='Подтвердить отправку',exact=True).click()
   restore_link=f'/research/{work_id}/versions/{reviewed_version_id}/restore-review/'
   go(student,f'/research/{work_id}/recall/');student.locator('#id_confirm').check();student.get_by_role('button',name='Отозвать в черновик',exact=True).click()
   go(student,restore_link);student.locator('#id_confirm').check();student.get_by_role('button',name='Восстановить текст и замечания',exact=True).click()
   go(student,f'/research/{work_id}/edit/');ready(student);restored=state(student)
   assert len(restored['comments'])==1 and not restored['comments'][0]['resolved']
   assert all(image['attrs']['commentIds']==[identity] for image in scan(restored['body'],'image'))
   assert strip_comments(restored['body'])==strip_comments(original)
   student.locator('[data-comment-card] input[type=checkbox]').click();saved(student)
   go(student,f'/research/{work_id}/submit/');student.locator('#id_confirm').check();student.get_by_role('button',name='Подтвердить отправку',exact=True).click()
   go(mod,f'/research/{work_id}/decision/');ready(mod);mod.locator('#id_action').select_option('APPROVED');mod.locator('#id_confirm').check();mod.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click()
   go(guest,f'/research/public/{work_id}/');reader=guest.locator('[data-document-readonly-content]').first
   for selector in ['h1','h6','table','pre code','ul.document-task-list','blockquote','img.document-image']:
    assert reader.locator(selector).count(),selector
   assert not reader.locator('[data-comment-id],[data-comment-ids]:not([data-comment-ids=""])').count()
   for width in [1440,768,390,320]:
    guest.set_viewport_size({'width':width,'height':1000});assert guest.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
   assert report['javascript_errors']==[],report['javascript_errors']
   record('Restoring the reviewed copy restores all separated anchors; after correction, publication renders Markdown and both images at 320–1440px without private notes')
   report['status']='passed';save()
  except Exception as e:
   try:(OUT/'failed-body.json').write_text(json.dumps(state(student),ensure_ascii=False,indent=2))
   except Exception:pass
   report['status']='failed';report['failure']=repr(e);save()
   for name,page in pages.items():
    try:page.screenshot(path=str(SHOTS/f'failure-{name}.png'),full_page=True)
    except Exception:pass
   raise
  finally:browser.close()
if __name__=='__main__':run()
