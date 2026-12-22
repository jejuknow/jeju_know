// A matching history entry can also restore the live map, collection filter or
// expanded list from the browser cache. Otherwise follow the safe HTML link.
(() => {
  const link = document.querySelector('.place-detail-nav a');
  if (!link || !window.navigation) return;
  link.addEventListener('click', event => {
    if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey) return;
    const previous = navigation.entries()[navigation.currentEntry.index - 1];
    if (!previous || previous.url !== link.href) return;
    event.preventDefault();
    navigation.traverseTo(previous.key).committed.catch(() => location.assign(link.href));
  });
})();
