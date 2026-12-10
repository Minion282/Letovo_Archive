// Keep selected-object tools beside their target while the page scrolls.
export function pinInspector(panel, target) {
  if (!panel || panel.hidden || !target) return;
  const rect=target.getBoundingClientRect();
  const width=Math.min(260,innerWidth*.46);
  const header=document.querySelector('.site-header')?.getBoundingClientRect().bottom||0;
  const top=Math.max(header+8,Math.min(rect.top,innerHeight-Math.min(panel.scrollHeight,innerHeight*.7)-12));
  panel.style.setProperty('--inspector-left',Math.max(8,Math.min(rect.right+12,innerWidth-width-12))+'px');
  panel.style.setProperty('--inspector-top',top+'px');
}
