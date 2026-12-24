(() => {
  const list = document.querySelector('.faq-list');
  if (!list) return;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const clear = document.querySelector('.faq-clear');
  if (clear) {
    const input = clear.form.elements.q;
    const update = () => { clear.hidden = !input.value; };
    update();
    input.addEventListener('input', update);
    clear.addEventListener('click', () => {
      input.value = '';
      update();
      input.focus();
      if (new URLSearchParams(location.search).get('q')) clear.form.requestSubmit();
    });
  }
  list.querySelectorAll('details').forEach(item => {
    const summary = item.querySelector('summary');
    item.addEventListener('toggle', () => summary.setAttribute('aria-expanded', String(item.open)));
    // Native details still works without animation, keyboard or script support.
    const answer = item.querySelector('.t-answer');
    let closing;
    summary.addEventListener('click', event => {
      if (!item.open || reduce.matches || !answer.animate) return;
      event.preventDefault();
      if (closing) {
        closing.cancel();
        closing = null;
        return;
      }
      closing = answer.animate([{opacity:1}, {opacity:0,transform:'translateY(-4px)'}], {duration:170});
      closing.onfinish = () => { item.open = false; closing = null; };
    });
  });
  function reveal() {
    const id = location.hash.slice(1);
    const item = /^faq-\d+$/.test(id) ? document.getElementById(id) :
      (location.pathname.startsWith('/talk/faq/') ? list.querySelector('details[open]') : null);
    if (!item) return;
    item.open = true;
    requestAnimationFrame(() => item.scrollIntoView({block:'start', behavior:reduce.matches ? 'instant' : 'smooth'}));
  }
  addEventListener('hashchange', reveal);
  document.fonts.ready.then(reveal);
  list.addEventListener('click', async event => {
    const link = event.target.closest('[data-copy]');
    if (!link) return;
    event.preventDefault();
    const status = link.parentElement.querySelector('[role=status]');
    link.parentElement.querySelector('input')?.remove();
    try {
      await navigator.clipboard.writeText(link.href);
    } catch {
      const field = document.createElement('input');
      field.value = link.href;
      field.readOnly = true;
      field.setAttribute('aria-label','질문 링크');
      link.parentElement.append(field);
      field.focus();
      field.select();
      let copied = false;
      try { copied = document.execCommand('copy'); } catch { /* Manual copy remains available. */ }
      if (!copied) {
        status.textContent = '아래 링크를 직접 복사해주세요.';
        return;
      }
      field.remove();
      link.focus();
    }
    status.textContent = '링크가 복사되었습니다.';
    setTimeout(() => { status.textContent = ''; }, 3000);
  });
})();
