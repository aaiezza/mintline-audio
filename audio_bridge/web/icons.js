export function icon(name) {
  const mark = document.createElement('span');
  mark.className = 'control-icon';
  mark.dataset.icon = name;
  mark.setAttribute('aria-hidden', 'true');
  return mark;
}

export function setButton(button, glyph, label, accessibleLabel = label) {
  button.querySelector('.control-icon').dataset.icon = glyph;
  const text = button.querySelector('.button-label');
  if (text) text.textContent = label;
  button.setAttribute('aria-label', accessibleLabel);
  if (!text || label !== accessibleLabel) button.title = accessibleLabel;
}
