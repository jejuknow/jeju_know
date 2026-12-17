(() => {
  const tolerance = 3;
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

  function initCarousel(section) {
    const track = section.querySelector('.home-carousel-track');
    if (!track) return;
    const controls = section.querySelector('.home-carousel-controls');
    const [previous, next] = controls.querySelectorAll('button');
    let frame, start, dragged = false;

    function update() {
      frame = null;
      const max = track.scrollWidth - track.clientWidth;
      const overflow = max > tolerance;
      track.classList.toggle('is-scrollable', overflow);
      controls.hidden = !overflow;
      previous.disabled = !overflow || track.scrollLeft <= tolerance;
      next.disabled = !overflow || track.scrollLeft >= max - tolerance;
    }
    function scheduleUpdate() {
      if (!frame) frame = requestAnimationFrame(update);
    }
    function step(direction) {
      track.scrollBy({
        left: direction * track.clientWidth * 0.75,
        behavior: reducedMotion.matches ? 'instant' : 'smooth'
      });
    }
    previous.addEventListener('click', () => step(-1));
    next.addEventListener('click', () => step(1));
    track.addEventListener('scroll', scheduleUpdate, {passive: true});
    track.addEventListener('load', scheduleUpdate, true);
    new ResizeObserver(scheduleUpdate).observe(track);
    update();

    // Leave touch and trackpad scrolling native. Capture only a real mouse drag.
    track.addEventListener('pointerdown', event => {
      dragged = false;
      start = null;
      if (event.pointerType !== 'mouse' || event.button !== 0 || controls.hidden) return;
      start = {id: event.pointerId, x: event.clientX, left: track.scrollLeft};
    });
    track.addEventListener('dragstart', event => {
      if (start) event.preventDefault(); // Do not drag the image or link out of the page.
    });
    track.addEventListener('pointermove', event => {
      if (!start || event.pointerId !== start.id || !(event.buttons & 1)) return;
      const delta = event.clientX - start.x;
      if (!dragged) {
        if (Math.abs(delta) < 8) return;
        dragged = true;
        track.setPointerCapture(event.pointerId);
        track.classList.add('is-dragging');
      }
      track.scrollLeft = start.left - delta;
    });
    function finish(event) {
      if (start?.id !== event.pointerId) return;
      start = null;
      track.classList.remove('is-dragging');
      // Only suppress the click dispatched immediately after this pointerup.
      if (dragged) setTimeout(() => { dragged = false; }, 0);
    }
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
      track.addEventListener(type, finish);
    }
    track.addEventListener('click', event => {
      if (dragged && event.detail) {
        event.preventDefault();
        event.stopPropagation();
      }
    }, true);
  }

  document.querySelectorAll('[data-home-carousel]').forEach(initCarousel);
})();
