/* One copy of the server-rendered links and logout form on every public page. */
(() => {
  const toggle = document.getElementById('navToggle');
  const nav = document.getElementById('siteNav');
  const bar = document.querySelector('.member-bar .member-links');
  if (!toggle || !nav || !bar) return;
  const account = bar.querySelector('.utility-account');
  const brand = bar.querySelector('.utility-brand');
  const compact = matchMedia('(max-width:767px), (max-width:940px) and (max-height:500px)');
  const tablet = matchMedia('(max-width:900px)');

  function setOpen(open) {
    nav.classList.toggle('is-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? '메뉴 닫기' : '메뉴 열기');
    if (open) nav.scrollTop = 0;
  }
  function layout() {
    const hadFocus = nav.contains(document.activeElement) || toggle === document.activeElement;
    setOpen(false);
    // Tablets keep their account bar and the existing dropdown for brand links.
    if (compact.matches) nav.append(account);
    else bar.append(account);
    if (brand) {
      if (compact.matches || tablet.matches) nav.append(brand);
      else bar.prepend(brand);
    }
    if (hadFocus) {
      const target = compact.matches || tablet.matches ? toggle : nav.querySelector('a');
      target.focus({preventScroll:true});
    }
  }
  compact.addEventListener('change', layout);
  tablet.addEventListener('change', layout);
  layout();

  toggle.addEventListener('click', () => setOpen(!nav.classList.contains('is-open')));
  nav.addEventListener('click', event => {
    if (event.target.closest('a') && nav.classList.contains('is-open')) {
      setOpen(false);
      toggle.focus({preventScroll:true});
    }
  });
  nav.addEventListener('submit', () => setOpen(false));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && nav.classList.contains('is-open')) {
      setOpen(false);
      toggle.focus();
    }
  });
  function closeOutside(event) {
    if (nav.classList.contains('is-open') && !nav.contains(event.target) && !toggle.contains(event.target)) setOpen(false);
  }
  document.addEventListener('pointerdown', closeOutside);
  document.addEventListener('focusin', closeOutside);
})();
