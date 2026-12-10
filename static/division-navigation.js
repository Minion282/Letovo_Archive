(() => {
  'use strict';

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const desktop = document.querySelector('.desktop-division-scroll');
  const controls = [...document.querySelectorAll('[data-division-direction]')];
  let pendingUpdate = 0;

  function updateControls() {
    pendingUpdate = 0;
    if (!desktop || !desktop.clientWidth) return;
    const overflowing = desktop.scrollWidth > desktop.clientWidth + 1;
    for (const button of controls) {
      button.hidden = !overflowing;
      button.disabled = button.dataset.divisionDirection === '-1'
        ? desktop.scrollLeft <= 1
        : desktop.scrollLeft + desktop.clientWidth >= desktop.scrollWidth - 1;
    }
  }

  function scheduleUpdate() {
    if (!pendingUpdate) pendingUpdate = requestAnimationFrame(updateControls);
  }

  // Adjust only the section list, so opening the menu or tabbing through links
  // does not unexpectedly move the page behind the sticky header.
  function reveal(list, link, centered = false) {
    if (!link || !list.clientWidth || !list.clientHeight) return;
    const outer = list.getBoundingClientRect();
    const inner = link.getBoundingClientRect();
    const horizontal = list.classList.contains('desktop-division-scroll');
    const start = horizontal ? inner.left - outer.left : inner.top - outer.top;
    const size = horizontal ? inner.width : inner.height;
    const viewport = horizontal ? list.clientWidth : list.clientHeight;
    let delta = 0;
    if (centered) delta = start - (viewport - size) / 2;
    else if (start < 0) delta = start;
    else if (start + size > viewport) delta = start + size - viewport;
    if (horizontal) list.scrollLeft += delta;
    else list.scrollTop += delta;
    scheduleUpdate();
  }

  for (const list of document.querySelectorAll('.division-scroll')) {
    list.addEventListener('focusin', (event) => {
      const link = event.target.closest('.header-division-link');
      if (link) reveal(list, link);
    });
    list.addEventListener('keydown', (event) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const links = [...list.querySelectorAll('.header-division-link')];
      const index = links.indexOf(document.activeElement);
      if (index < 0) return;
      const horizontal = list.classList.contains('desktop-division-scroll');
      const previous = horizontal ? 'ArrowLeft' : 'ArrowUp';
      const next = horizontal ? 'ArrowRight' : 'ArrowDown';
      let destination;
      if (event.key === previous) destination = Math.max(0, index - 1);
      if (event.key === next) destination = Math.min(links.length - 1, index + 1);
      if (event.key === 'Home') destination = 0;
      if (event.key === 'End') destination = links.length - 1;
      if (destination !== undefined) {
        event.preventDefault();
        links[destination].focus({preventScroll: true});
        reveal(list, links[destination]);
      }
    });
  }

  if (desktop) {
    desktop.addEventListener('scroll', scheduleUpdate, {passive: true});
    for (const button of controls) {
      button.addEventListener('click', () => desktop.scrollBy({
        left: Number(button.dataset.divisionDirection) * Math.max(170, desktop.clientWidth - 170),
        behavior: reducedMotion.matches ? 'auto' : 'smooth',
      }));
    }
    const resized = () => {
      scheduleUpdate();
      reveal(desktop, desktop.querySelector('[aria-current="page"]'));
    };
    if ('ResizeObserver' in window) new ResizeObserver(resized).observe(desktop);
    window.addEventListener('resize', resized, {passive: true});
    requestAnimationFrame(() => {
      updateControls();
      requestAnimationFrame(() => reveal(desktop, desktop.querySelector('[aria-current="page"]'), true));
    });
  }

  const menu = document.querySelector('.mobile-menu');
  if (menu) {
    menu.addEventListener('toggle', () => {
      if (!menu.open) return;
      const list = menu.querySelector('.mobile-division-scroll');
      if (list) requestAnimationFrame(() => reveal(list, list.querySelector('[aria-current="page"]'), true));
    });
    menu.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && menu.open) {
        menu.open = false;
        menu.querySelector('summary').focus();
      }
    });
    document.addEventListener('pointerdown', (event) => {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
  }
})();
