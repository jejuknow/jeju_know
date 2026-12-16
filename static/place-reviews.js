(() => {
  const forms = document.querySelectorAll('[data-review-form]');
  for (const form of forms) {
    const button = form.querySelector('[data-pending]');
    const label = button.textContent;
    const ratings = form.querySelectorAll('[name=rating]');
    ratings.forEach(radio => {
      radio.addEventListener('invalid', () => radio.setCustomValidity('별점을 선택해주세요.'));
      radio.addEventListener('change', () => ratings.forEach(item => item.setCustomValidity('')));
    });
    form.addEventListener('submit', event => {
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
