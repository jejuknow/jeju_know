(() => {
  const track = document.getElementById('homeEvents');
  if (!track || track.childElementCount < 2) return;

  const controls = document.querySelector('#today .event-controls');
  if (controls) {
    const [previous, next] = controls.querySelectorAll('button');
    function updateButtons() {
      previous.disabled = track.scrollLeft <= 1;
      next.disabled = track.scrollWidth - track.clientWidth - track.scrollLeft <= 1;
    }
    function step(direction) {
      const [first, second] = track.children;
      const distance = second.getBoundingClientRect().left - first.getBoundingClientRect().left;
      track.scrollBy({
        left: direction * distance,
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
      });
    }
    previous.addEventListener('click', () => step(-1));
    next.addEventListener('click', () => step(1));
    track.addEventListener('scroll', updateButtons, {passive: true});
    new ResizeObserver(updateButtons).observe(track);
    controls.hidden = false;
    updateButtons();
  }

  // Leave touch scrolling and trackpads to the browser. Capture the mouse
  // only after a horizontal drag so a click still targets the original link.
  let start, dragged = false;
  track.addEventListener('pointerdown', event => {
    dragged = false;
    start = null;
    if (event.pointerType !== 'mouse' || event.button !== 0 || track.scrollWidth <= track.clientWidth) return;
    start = {id: event.pointerId, x: event.clientX, left: track.scrollLeft};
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
})();
