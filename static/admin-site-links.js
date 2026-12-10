(() => {
  'use strict';
  const form = document.querySelector('[data-site-link-form]');
  if (!form) return;
  const type = form.elements.link_type, url = form.elements.url;
  type.addEventListener('change', () => {
    const internal = type.value === 'internal';
    form.elements.open_new_tab.checked = !internal;
    url.placeholder = internal ? '/contact' : 'https://...';
    document.getElementById('siteLinkUrlHelp').textContent = internal ?
      '내부 페이지는 /contact처럼 /로 시작하는 경로를 입력해주세요.' :
      '외부 링크는 https://로 시작하는 주소를 입력해주세요.';
    url.setCustomValidity('');
  });
  url.addEventListener('input', () => url.setCustomValidity(''));
  form.addEventListener('submit', event => {
    const value = url.value.trim(), internal = type.value === 'internal';
    let valid = !/[\s<>"'\\\x00-\x1f\x7f]/.test(value);
    try {
      const parsed = new URL(value, location.origin);
      valid = valid && (internal ? value.startsWith('/') && !value.startsWith('//') && parsed.origin === location.origin :
        parsed.protocol === 'https:' && value.startsWith('https://') && !parsed.username && !parsed.password);
    } catch { valid = false; }
    if (!valid) {
      event.preventDefault(); url.setCustomValidity('유효한 주소를 입력해주세요.'); url.reportValidity();
    }
  });
})();
