(() => {
  'use strict';
  const editor = document.querySelector('[data-plant-editor]');
  if (!editor) return;
  editor.classList.add('has-plant-js');

  const languages = editor.querySelector('[data-local-names]');
  if (languages) {
    const rows = languages.querySelector('[data-local-name-rows]');
    const template = languages.querySelector('[data-local-name-template]');
    const total = languages.querySelector('input[name="localnames-TOTAL_FORMS"]');
    const add = languages.querySelector('[data-add-local-name]');
    const limit = languages.querySelector('[data-language-limit]');
    const updateLimit = () => {
      const full = Number(total.value) >= 50;
      add.disabled = full;
      limit.hidden = !full;
    };
    const setupRow = (row) => {
      const select = row.querySelector('select');
      const custom = row.querySelector('[data-custom-language]');
      const deletion = row.querySelector('input[name$="-DELETE"]');
      if (select && custom) {
        const updateLanguage = () => { custom.hidden = select.value !== '__other__'; };
        select.addEventListener('change', updateLanguage);
        updateLanguage();
      }
      if (deletion && deletion.checked) row.hidden = true;
      row.querySelector('[data-remove-local-name]')?.addEventListener('click', () => {
        if (!deletion) return;
        deletion.checked = true;
        row.hidden = true;
        add.focus();
      });
    };
    rows.querySelectorAll('[data-local-name-row]').forEach(setupRow);
    add.addEventListener('click', () => {
      const next = Number(total.value);
      if (next >= 50) return;
      const fragment = template.content.cloneNode(true);
      fragment.querySelectorAll('*').forEach((node) => {
        for (const attribute of ['name', 'id', 'for']) {
          if (node.hasAttribute(attribute)) node.setAttribute(attribute, node.getAttribute(attribute).replaceAll('__prefix__', String(next)));
        }
      });
      const row = fragment.querySelector('[data-local-name-row]');
      setupRow(row);
      rows.appendChild(fragment);
      total.value = String(next + 1);
      updateLimit();
      row.querySelector('select')?.focus();
    });
    updateLimit();
  }

  const input = editor.querySelector('[data-image-input]');
  const previews = editor.querySelector('[data-image-previews]');
  const status = editor.querySelector('[data-image-status]');
  // A regular multiple-file picker remains usable when DataTransfer is absent.
  if (!input || !previews || typeof DataTransfer === 'undefined') return;
  const maxImages = Number(editor.dataset.maxImages) || 3;
  const existingCount = () => Array.from(editor.querySelectorAll('[data-existing-image]'))
    .filter((item) => !item.querySelector('input[name$="-DELETE"]')?.checked).length;
  const limitMessage = () => `A plant can have up to ${maxImages} images. Remove an existing or selected image to add another.`;
  let selected = [];
  let objectUrls = [];
  const sync = () => {
    const transfer = new DataTransfer();
    selected.forEach((file) => transfer.items.add(file));
    input.files = transfer.files;
    objectUrls.forEach((url) => URL.revokeObjectURL(url));
    objectUrls = [];
    previews.replaceChildren();
    selected.forEach((file, index) => {
      const item = document.createElement('div');
      item.className = 'plant-gallery-item';
      const image = document.createElement('img');
      const url = URL.createObjectURL(file);
      objectUrls.push(url);
      image.src = url;
      image.alt = `New image ${index + 1}`;
      const filename = document.createElement('p');
      filename.className = 'plant-image-filename';
      filename.textContent = file.name;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = 'Remove image';
      remove.setAttribute('aria-label', `Remove ${file.name}`);
      remove.addEventListener('click', () => { selected.splice(index, 1); sync(); input.focus(); });
      item.append(image, filename, remove);
      previews.appendChild(item);
    });
    const count = existingCount() + selected.length;
    status.textContent = count > maxImages ? limitMessage() :
      selected.length ? `${selected.length} new image${selected.length === 1 ? '' : 's'} ready to save. ${count} of ${maxImages} images selected.` : '';

  };
  input.addEventListener('change', () => {
    const additions = Array.from(input.files);
    const combined = selected.concat(additions).filter((file, index, files) => files.findIndex((other) => other.name === file.name && other.size === file.size && other.lastModified === file.lastModified) === index);
    if (combined.some((file) => file.size > 10 * 1024 * 1024)) {
      sync();
      status.textContent = "Each image must be 10 MB or smaller. Choose a smaller file.";
      return;
    }
    if (combined.reduce((size, file) => size + file.size, 0) > 25 * 1024 * 1024) {
      sync();
      status.textContent = "Choose up to 25 MB of new images per save. Save these before adding more.";
      return;
    }
    if (existingCount() + combined.length > maxImages) {
      sync();
      status.textContent = limitMessage();
      return;
    }
    selected = combined;
    sync();
  });
  editor.querySelectorAll('[data-existing-image] input[name$="-DELETE"]').forEach((checkbox) => {
    checkbox.addEventListener('change', sync);
  });
  editor.addEventListener('submit', (event) => {
    if (existingCount() + selected.length > maxImages) {
      event.preventDefault();
      status.textContent = limitMessage();
      input.focus();
    }
  });
  window.addEventListener('pagehide' , () => objectUrls.forEach((url) => URL.revokeObjectURL(url)), {once: true});
})();
