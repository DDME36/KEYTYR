// KEYTYR dropdowns: every <select> gets a glass button and a styled option list that match the app, instead of the
// operating system's white menu (user request, 2026-11-23). The real <select> stays the source of truth: the page reads
// and writes select.value as before, and picking an option fires the usual input/change events.
const OPEN = new Set();
const nativeValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
const nativeIndex = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex');
let uid = 0;

export function closeAllSelects() { for (const close of [...OPEN]) close(); }

function enhance(select) {
  if (select.dataset.ktSelect || select.multiple || select.size > 1) return;
  select.dataset.ktSelect = '1';
  const id = `kt-select-${++uid}`;
  const wrap = document.createElement('span');
  wrap.className = 'kt-select' + (select.classList.contains('compact') ? ' compact' : '');
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'kt-select-button';
  button.setAttribute('role', 'combobox');
  button.setAttribute('aria-haspopup', 'listbox');
  button.setAttribute('aria-expanded', 'false');
  button.setAttribute('aria-controls', id);
  button.innerHTML = '<span class="kt-select-value"></span><svg class="kt-select-chevron" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const valueEl = button.firstChild;
  select.parentNode.insertBefore(wrap, select);
  wrap.append(select, button);
  select.tabIndex = -1;
  select.setAttribute('aria-hidden', 'true');
  select.classList.add('kt-select-native');
  // a <label> around the select still opens the list
  select.closest('label')?.addEventListener('click', e => { if (e.target === select.closest('label')) { e.preventDefault(); button.focus(); } });

  const list = document.createElement('div');
  list.id = id;
  list.className = 'kt-select-list';
  list.setAttribute('role', 'listbox');
  list.hidden = true;
  document.body.append(list);
  let active = -1;

  function sync() {
    const opt = select.options[select.selectedIndex];
    valueEl.textContent = opt ? opt.textContent : '';
    button.disabled = select.disabled;
    const label = select.getAttribute('aria-label') || select.closest('label')?.querySelector('span')?.textContent || '';
    if (label) {
      button.setAttribute('aria-label', `${label}: ${valueEl.textContent}`);
      list.setAttribute('aria-label', label);
    } else {
      button.removeAttribute('aria-label');
      list.removeAttribute('aria-label');
    }
    button.title = select.title || '';
  }
  // the page sets select.value / selectedIndex in code: keep the button label in step
  Object.defineProperty(select, 'value', { configurable: true, get() { return nativeValue.get.call(this); }, set(v) { nativeValue.set.call(this, v); sync(); } });
  Object.defineProperty(select, 'selectedIndex', { configurable: true, get() { return nativeIndex.get.call(this); }, set(v) { nativeIndex.set.call(this, v); sync(); } });
  new MutationObserver(sync).observe(select, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['disabled', 'aria-label', 'title'] });
  select.addEventListener('change', sync);

  function render() {
    list.innerHTML = '';
    const appendOpt = (opt, i) => {
      if (opt.hidden) return;
      const row = document.createElement('div');
      row.className = 'kt-select-option';
      row.setAttribute('role', 'option');
      row.id = `${id}-o${i}`;
      row.dataset.index = String(i);
      row.textContent = opt.textContent;
      row.setAttribute('aria-selected', String(i === select.selectedIndex));
      if (opt.disabled) row.setAttribute('aria-disabled', 'true');
      list.append(row);
    };
    const allOpts = [...select.options];
    for (const child of select.children) {
      if (child.tagName === 'OPTGROUP' && !child.hidden) {
        const hdr = document.createElement('div');
        hdr.className = 'kt-select-group';
        hdr.setAttribute('role', 'presentation');
        hdr.textContent = child.label || '';
        list.append(hdr);
        for (const opt of child.children) appendOpt(opt, allOpts.indexOf(opt));
      } else if (child.tagName === 'OPTION') {
        appendOpt(child, allOpts.indexOf(child));
      }
    }
  }
  const optionRows = () => [...list.querySelectorAll('.kt-select-option')];
  function highlight(i) {
    const rows = optionRows();
    if (!rows.length) { active = -1; return; }
    active = Math.max(0, Math.min(rows.length - 1, i));
    rows.forEach((r, n) => r.classList.toggle('active', n === active));
    const row = rows[active];
    if (row) { button.setAttribute('aria-activedescendant', row.id); row.scrollIntoView({ block: 'nearest' }); }
  }
  function place() {
    const r = button.getBoundingClientRect();
    const below = innerHeight - r.bottom - 8, above = r.top - 8;
    const up = below < Math.min(240, list.scrollHeight) && above > below;
    // the list carries the large-screen --ui-zoom (styles/studio-app.css): its own lengths are scaled by it, the button rect is not
    const z = parseFloat(getComputedStyle(list).zoom) || 1;
    list.style.minWidth = `${Math.round(r.width / z)}px`;
    list.style.maxHeight = `${Math.max(120, Math.min(340, (up ? above : below) / z))}px`;
    list.style.left = `${Math.round(Math.min(r.left, innerWidth - list.getBoundingClientRect().width - 8) / z)}px`;
    list.style.top = up ? '' : `${Math.round((r.bottom + 4) / z)}px`;
    list.style.bottom = up ? `${Math.round((innerHeight - r.top + 4) / z)}px` : '';
    list.classList.toggle('up', up);
  }
  function open() {
    if (button.disabled || !list.hidden) return;
    closeAllSelects();
    render();
    list.hidden = false;
    place();
    button.setAttribute('aria-expanded', 'true');
    wrap.classList.add('open');
    highlight(optionRows().findIndex(r => +r.dataset.index === select.selectedIndex));
    OPEN.add(close);
    addEventListener('resize', close, { once: true });
  }
  function close() {
    if (list.hidden) return;
    list.hidden = true;
    button.setAttribute('aria-expanded', 'false');
    button.removeAttribute('aria-activedescendant');
    wrap.classList.remove('open');
    OPEN.delete(close);
  }
  function choose(row) {
    if (!row || row.getAttribute('aria-disabled') === 'true') return;
    const i = +row.dataset.index;
    close();
    button.focus();
    if (i === select.selectedIndex) return;
    select.selectedIndex = i;
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }
  button.addEventListener('click', () => (list.hidden ? open() : close()));
  list.addEventListener('pointerdown', e => e.preventDefault());   // keep focus on the button
  list.addEventListener('click', e => choose(e.target.closest('.kt-select-option')));
  list.addEventListener('pointermove', e => { const row = e.target.closest('.kt-select-option'); if (row) highlight(optionRows().indexOf(row)); });
  let typed = '', typedAt = 0;
  button.addEventListener('keydown', e => {
    const rows = optionRows();
    if (list.hidden) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) { e.preventDefault(); open(); }
      return;
    }
    if (e.key === 'ArrowDown') { e.preventDefault(); highlight(active + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(active - 1); }
    else if (e.key === 'Home') { e.preventDefault(); highlight(0); }
    else if (e.key === 'End') { e.preventDefault(); highlight(rows.length - 1); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(rows[active]); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === 'Tab') close();
    else if (e.key.length === 1) {   // type to jump
      typed = (performance.now() - typedAt > 700 ? '' : typed) + e.key.toLowerCase(); typedAt = performance.now();
      const hit = rows.findIndex(r => r.textContent.toLowerCase().startsWith(typed));
      if (hit >= 0) highlight(hit);
    }
  });
  button.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== button) close(); }, 0));
  sync();
}

// enhance every select now and any added later
export function enhanceSelects(root = document) {
  for (const s of root.querySelectorAll('select')) enhance(s);
  new MutationObserver(records => {
    for (const r of records) for (const n of r.addedNodes) {
      if (n.nodeType !== 1) continue;
      if (n.matches?.('select')) enhance(n);
      else for (const s of n.querySelectorAll?.('select') || []) enhance(s);
    }
  }).observe(root.body || root, { childList: true, subtree: true });
  // the list floats on the page: scrolling the panel underneath would leave it behind, so it closes
  document.addEventListener('scroll', e => { if (!e.target.closest?.('.kt-select-list')) closeAllSelects(); }, true);
}
