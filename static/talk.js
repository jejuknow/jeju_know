(() => {
  const header = document.querySelector('.site-header');
  const main = document.querySelector('.talk');
  if (!main) return;
  const faqList = main.querySelector('.faq-list');
  const size = () => {
    const height = header?.offsetHeight || 0;
    const visible = faqList && height ? Math.max(0, Math.min(height, header.getBoundingClientRect().bottom)) : height;
    if (main.style.getPropertyValue('--talk-top') !== visible + 'px') main.style.setProperty('--talk-top', visible + 'px');
  };
  size();
  if (faqList) addEventListener('scroll', size, {passive:true});
  if (header) new ResizeObserver(size).observe(header);
  document.querySelector('[data-back]')?.addEventListener('click', () => history.back());
  const search = main.querySelector('form.t-search:not([data-picker])');
  const chosen = search?.querySelector('input:checked')?.closest('label');
  function showSelected() {
    if (!chosen) return;
    const strip = chosen.parentElement;
    if (chosen.offsetLeft < strip.scrollLeft || chosen.offsetLeft + chosen.offsetWidth > strip.scrollLeft + strip.clientWidth) {
      strip.scrollTo({left:chosen.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2,
        behavior:faqList && !matchMedia('(prefers-reduced-motion: reduce)').matches ? 'smooth' : 'instant'});
    }
  }
  showSelected();
  if (faqList) document.fonts.ready.then(showSelected);
  search?.addEventListener('submit', () => {
    search.setAttribute('aria-busy','true');
    search.querySelector('.t-query .primary-inline').textContent='검색 중…';
  });
  search?.addEventListener('change', e => {
    if (e.target.type !== 'search') search.requestSubmit();
  });
  const write = main.querySelector('.t-write');
  let last = scrollY;
  if (write) addEventListener('scroll', () => {
    if (Math.abs(scrollY - last) < 8) return;
    write.classList.toggle('small', scrollY > last && scrollY > 120);
    last = scrollY;
  }, {passive:true});
  main.addEventListener('submit', async e => {
    const form = e.target;
    if (form.dataset.ask && !confirm(form.dataset.ask)) e.preventDefault();
    if (!form.hasAttribute('data-like')) return;
    e.preventDefault();
    const button = form.querySelector('button');
    if (button.disabled) return;
    button.disabled = true;
    try {
      const res = await fetch(form.action, {method:'POST',body:new FormData(form),headers:{'X-Requested-With':'fetch'}});
      const data = await res.json();
      if (!res.ok) return alert(data.detail);
      button.setAttribute('aria-pressed', String(data.liked));
      button.textContent = (data.liked ? '♥ ' : '♡ ') + data.count;
      form.elements.liked.value = data.liked ? '0' : '1';
    } catch { alert('정보를 불러오지 못했어요. 다시 시도해주세요.'); }
    finally { button.disabled = false; }
  });
  const more = main.querySelector('.t-more');
  const feed = main.querySelector('.t-feed');
  // Keep just page numbers and scroll position, never member-specific HTML.
  let pages = 1;
  async function loadMore() {
    const a = more.querySelector('a');
    if (!a || more.ariaBusy === 'true') return false;
    more.setAttribute('aria-busy','true');
    a.textContent = '불러오는 중…';
    try {
      const res = await fetch(a.href);
      if (!res.ok) throw Error();
      const doc = new DOMParser().parseFromString(await res.text(),'text/html');
      feed.append(...doc.querySelector('.t-feed').children);
      more.replaceChildren(...doc.querySelector('.t-more').children);
      pages++;
      return true;
    } catch {
      a.textContent = '정보를 불러오지 못했어요. 다시 시도';
      return false;
    } finally { more.removeAttribute('aria-busy'); }
  }
  more?.addEventListener('click', e => { if (e.target.closest('a')) {e.preventDefault();loadMore();} });
  if (feed) {
    const remember = () => history.replaceState({pages, y:scrollY}, '');
    feed.addEventListener('click', e => {
      remember();
      const link = e.target.closest('a');
      if (!link || !link.pathname.startsWith(location.pathname+'/')) return;
      // A fast tap may follow the server-rendered link before the detail JS runs.
      // Store only numbers and public paths, without query text or user data.
      try {
        sessionStorage.setItem('talkPosition',JSON.stringify({from:link.pathname,
          list:location.pathname, pages, y:scrollY, time:Date.now()}));
      } catch { /* storage disabled */ }
    }, true);
    addEventListener('pagehide', remember);
    addEventListener('pageshow', async e => {
      let position=history.state;
      try {
        const prev=JSON.parse(sessionStorage.getItem('talkPosition'));
        sessionStorage.removeItem('talkPosition');
        if (!position && prev && prev.list===location.pathname && Date.now()-prev.time<1800000 &&
            document.referrer && new URL(document.referrer).origin===location.origin &&
            new URL(document.referrer).pathname===prev.from) position=prev;
      } catch { /* history state still works without storage */ }
      if (e.persisted || !position?.pages) return;
      while (pages < position.pages && await loadMore()) {}
      scrollTo({top:position.y,behavior:'instant'});
    });
  }
  const back = main.querySelector('[data-list-back]');
  if (back && document.referrer) {
    const previous = new URL(document.referrer);
    if (previous.origin === location.origin && previous.pathname === back.pathname) {
      back.href = previous.href;
      if (history.length>1) back.addEventListener('click', e => {
        if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); history.back(); }
      });
    }
  }
  // Do not revive a former member's draft or an approval-only view from bfcache.
  addEventListener('pageshow', e => {
    if (e.persisted && !feed) location.reload();
    if (search) {
      search.removeAttribute('aria-busy');
      search.querySelector('.t-query .primary-inline').textContent='검색';
    }
  });
})();
