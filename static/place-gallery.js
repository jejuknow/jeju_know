(() => {
  const gallery = document.querySelector('[data-place-gallery]');
  if (!gallery) return;

  const viewer = gallery.querySelector('.photo-viewer');
  const track = gallery.querySelector('.detail-visual .photo-track');
  const enlarged = viewer.querySelector('.photo-track');
  const slides = [...track.children];
  const thumbs = [...gallery.querySelectorAll('.photo-rail button')];
  const more = gallery.querySelector('.photo-rail [aria-haspopup]');
  let current = 0;
  let opener;

  function select(index, scroll = true) {
    if (index < 0 || index >= slides.length) return;
    const active = viewer.open ? enlarged : track;
    if (scroll) active.scrollLeft = index * active.getBoundingClientRect().width;
    const focusedSlide = slides[current] === document.activeElement;
    slides[current].tabIndex = -1;
    current = index;
    slides[current].tabIndex = 0;
    if (focusedSlide) slides[current].focus({preventScroll: true});
    thumbs.forEach((button, i) => {
      const selected = button === more ? current >= i + 1 : current === i + 1;
      if (selected) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
      if (button !== more) button.setAttribute('aria-pressed', String(selected));
    });
    for (const count of gallery.querySelectorAll('.photo-count')) {
      count.textContent = (current + 1) + ' / ' + slides.length;
    }
    // Keep keyboard control when the focused arrow reaches the end of the strip.
    const focused = document.activeElement;
    for (const prev of gallery.querySelectorAll('.photo-prev')) prev.disabled = current === 0;
    for (const next of gallery.querySelectorAll('.photo-next')) next.disabled = current === slides.length - 1;
    if (focused?.matches('.photo-arrow:disabled')) {
      active.parentElement.querySelector('.photo-arrow:enabled').focus({preventScroll: true});
    }
  }

  function open(index, trigger) {
    opener = trigger;
    if (!enlarged.childElementCount) {
      for (const slide of slides) {
        const image = new Image();
        image.loading = 'lazy';
        image.draggable = false;
        image.alt = slide.firstElementChild.alt;
        image.src = slide.firstElementChild.getAttribute('src');
        enlarged.append(image);
      }
    }
    viewer.showModal();
    select(index);
  }

  slides.forEach((slide, i) => {
    slide.tabIndex = -1;
    if (!viewer.showModal) return;
    slide.setAttribute('aria-haspopup', 'dialog');
    slide.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      open(i, slide);
    });
  });
  thumbs.forEach((button, i) => button.addEventListener('click', () => {
    if (button === more && viewer.showModal) open(i + 1, button);
    else select(i + 1);
  }));

  for (const strip of [track, enlarged]) {
    strip.addEventListener('scroll', () => {
      if (viewer.open !== (strip === enlarged)) return;
      const width = strip.getBoundingClientRect().width;
      const index = Math.round(strip.scrollLeft / width);
      if (width && index !== current) select(index, false);
    }, {passive: true});
  }
  for (const button of gallery.querySelectorAll('.photo-arrow')) {
    button.addEventListener('click', () => select(current + (button.matches('.photo-prev') ? -1 : 1)));
  }
  gallery.addEventListener('keydown', event => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    select(current + (event.key === 'ArrowLeft' ? -1 : 1));
  });
  viewer.querySelector('.photo-close').addEventListener('click', () => viewer.close());
  viewer.addEventListener('close', () => {
    select(current);
    const target = opener === more && more.offsetWidth ? more : slides[current];
    target.focus({preventScroll: true});
  });
  gallery.classList.add('is-ready');
  select(0);
})();
