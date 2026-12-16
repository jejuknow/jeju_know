(() => {
  const section = document.querySelector('#reviews');
  if (!section) return;

  for (const toast of section.querySelectorAll('.review-toast')) {
    const dismiss = () => toast.remove();
    setTimeout(dismiss, 3200);
    window.addEventListener('pagehide', dismiss, {once:true});
  }

  const own = section.querySelector('.review-own');
  if (own) {
    const read = own.querySelector('.review-read');
    const edit = own.querySelector('[data-review-edit]');
    const form = own.querySelector('.review-editor');
    const error = form.querySelector('.review-error');

    edit.addEventListener('click', () => {
      // Always start from the saved card, including after cancelling an invalid draft.
      form.elements.rating.value = read.querySelector('[data-score]').dataset.score;
      form.elements.content.value = read.querySelector('.review-text').textContent;
      if (form.elements.recommended_menu) {
        form.elements.recommended_menu.value = read.querySelector('.review-menu span')?.textContent || '';
      }
      read.hidden = true;
      form.hidden = false;
      form.elements.content.focus();
    });
    form.querySelector('[data-review-cancel]').addEventListener('click', () => {
      form.reset();
      error.hidden = true;
      form.hidden = true;
      read.hidden = false;
      edit.focus();
    });
  }

  for (const form of section.querySelectorAll('[data-review-form]')) {
    const button = form.querySelector('[data-pending]');
    const label = button.textContent;
    const error = form.querySelector('.review-error');
    if (error) {
      // Native constraints still work when scripts are disabled.
      form.noValidate = true;
      form.addEventListener('submit', event => {
        const {rating, content, recommended_menu: menu} = form.elements;
        let field, message;
        if (!rating.value) {
          field = rating[0];
          message = '별점을 선택해주세요.';
        } else if (content.value.trim().length < 2 || content.value.length > 1000) {
          field = content;
          message = '리뷰 내용을 2자 이상 1,000자 이하로 입력해주세요.';
        } else if (menu && menu.value.length > 100) {
          field = menu;
          message = '추천 메뉴는 100자 이내로 입력해주세요.';
        }
        if (field) {
          event.preventDefault();
          error.textContent = message;
          error.hidden = false;
          field.focus();
        }
      });
      form.addEventListener('input', () => { error.hidden = true; });
    }
    form.addEventListener('submit', event => {
      if (event.defaultPrevented) return;
      if (button.disabled || (form.matches('.review-delete') && !confirm('리뷰를 삭제할까요?'))) {
        event.preventDefault();
        return;
      }
      button.disabled = true;
      button.textContent = button.dataset.pending;
    });
    window.addEventListener('pageshow', () => {
      button.disabled = false;
      button.textContent = label;
    });
  }
})();
