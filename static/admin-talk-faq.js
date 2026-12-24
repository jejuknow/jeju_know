(() => {
  const admin = document.querySelector('.faq-admin');
  const bulk = document.getElementById('faq-bulk');
  const checkAll = bulk.querySelector('[data-select-all]');
  const checks = [...admin.querySelectorAll('[data-row-select]')];
  const selected = () => checks.filter(box => box.checked).length;
  function reflect() {
    const n = selected();
    checkAll.indeterminate = n > 0 && n < checks.length;
    checkAll.checked = n > 0 && n === checks.length;
    bulk.querySelectorAll('button').forEach(button => { button.disabled = !n; });
    bulk.querySelector('[role=status]').textContent = n + '개 선택';
  }
  // The shared admin script applies "select all" and shows the confirmation dialog.
  admin.addEventListener('change', reflect);
  addEventListener('pageshow', reflect);
  bulk.addEventListener('submit', event => {
    const label = event.submitter.value === 'publish' ? '공개' : '비공개';
    bulk.dataset.confirm = '선택한 질문 ' + selected() + '개를 ' + label + '로 변경할까요?';
  });
  admin.querySelectorAll('[data-edit]').forEach(button => {
    button.addEventListener('click', () => {
      const panel = document.getElementById(button.getAttribute('aria-controls'));
      panel.hidden = !panel.hidden;
      button.setAttribute('aria-expanded', String(!panel.hidden));
      button.textContent = panel.hidden ? '수정' : '닫기';
    });
  });

  const dialog = document.getElementById('faq-preview');
  function preview(markup, form, file) {
    const doc = new DOMParser().parseFromString(markup, 'text/html');
    const item = doc.querySelector('.t-faq');
    if (!item) throw Error('미리보기를 준비할 수 없습니다.');
    item.addEventListener('toggle', () => item.querySelector('summary').setAttribute('aria-expanded', String(item.open)));
    const photo = form.querySelector('img');
    if (file?.size || (photo && !form.elements.remove.checked)) {
      const img = new Image();
      img.alt = '안내 이미지 미리보기';
      if (file?.size) {
        const url = URL.createObjectURL(file);
        dialog.addEventListener('close', () => URL.revokeObjectURL(url), {once:true});
        img.onerror = () => img.replaceWith('이 브라우저에서는 이미지 미리보기를 지원하지 않습니다.');
        img.src = url;
      } else img.src = photo.src;
      item.querySelector('.faq-links').before(img);
    }
    dialog.querySelector('[data-preview-content]').replaceChildren(item);
    dialog.showModal();
  }
  admin.querySelectorAll('[data-faq-editor]').forEach(form => {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (form.hasAttribute('aria-busy')) return;
      const action = event.submitter?.value === 'preview' ? 'preview' : 'save';
      const body = new FormData(form);
      body.set('action', action);
      const file = body.get('photos');
      if (action === 'preview') body.delete('photos');
      const message = form.querySelector('[role=alert]');
      message.hidden = true;
      form.setAttribute('aria-busy', 'true');
      const buttons = [...form.querySelectorAll('button')];
      buttons.forEach(b => { b.disabled = true; });
      let saved = false;
      try {
        const response = await fetch(form.getAttribute('action'), {method:'POST', body, headers:{'X-Requested-With':'fetch'}});
        if (response.redirected) throw Error('로그인을 확인한 뒤 다시 저장해주세요.');
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          if (data.field) form.elements.namedItem(data.field)?.focus();
          throw Error(data.detail || '저장하지 못했습니다. 입력 내용을 확인해주세요.');
        }
        if (action === 'preview') preview(await response.text(), form, file);
        else {
          const result = await response.json();
          if (!result.saved) throw Error('저장 결과를 확인해주세요.');
          saved = true;
          location.reload();
        }
      } catch (error) {
        message.textContent = error.message;
        message.hidden = false;
      } finally {
        if (!saved) {
          form.removeAttribute('aria-busy');
          buttons.forEach(b => { b.disabled = false; });
        }
      }
    });
  });
})();
