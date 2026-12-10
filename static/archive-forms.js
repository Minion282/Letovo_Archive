// Category creation selects one topic mode for its entire archive division.
document.querySelectorAll('[data-division-topics-mode]').forEach(control => {
  const form = control.closest('form');
  const topics = form?.querySelector('[name="topics"]');
  if (!topics) return;
  const field = topics.closest('.field');
  const update = () => {
    const enabled = control.value === 'yes';
    topics.disabled = !enabled;
    if (field) field.hidden = !enabled;
  };
  control.addEventListener('change', update);
  update();
});
