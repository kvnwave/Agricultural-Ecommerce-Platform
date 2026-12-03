/* Searchable category picker ---------------------------------------------
   The listing form's Category field is one native select over the whole
   taxonomy, which is a long scroll on a phone. A search box above it narrows
   that list: the options already in the DOM are the only source, so there is
   no second copy of the taxonomy and no request while typing. Choosing a
   match writes the select's value and fires `change`, so the reference panel
   still refreshes. Without JavaScript the select behaves as it always has.
*/
(function () {
  var select = document.getElementById('id_category');
  var input = document.getElementById('category-search');
  var list = document.getElementById('category-options');

  if (!select || !input || !list) return;

  var MAX_RESULTS = 8;

  // One entry per real option: the empty "---------" choice is not a category.
  var entries = [];
  Array.prototype.forEach.call(select.options, function (option) {
    if (!option.value) return;
    var group = option.parentNode && option.parentNode.tagName === 'OPTGROUP'
      ? option.parentNode.label
      : '';
    entries.push({
      value: option.value,
      label: option.textContent.trim(),
      group: group,
      search: (option.textContent + ' ' + group).toLowerCase(),
    });
  });

  function close() {
    list.classList.add('hidden');
    list.textContent = '';
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function choose(entry) {
    select.value = entry.value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
    input.value = '';
    close();
    input.focus();
  }

  function markActive(button) {
    Array.prototype.forEach.call(
      list.querySelectorAll('button'),
      function (other) {
        other.classList.remove('is-active');
        other.setAttribute('aria-selected', 'false');
      }
    );
    if (!button) {
      input.removeAttribute('aria-activedescendant');
      return;
    }
    button.classList.add('is-active');
    button.setAttribute('aria-selected', 'true');
    input.setAttribute('aria-activedescendant', button.id);
  }

  function render(matches) {
    list.textContent = '';
    matches.forEach(function (entry, index) {
      var item = document.createElement('li');
      var button = document.createElement('button');
      button.type = 'button';
      button.id = 'category-option-' + index;
      button.setAttribute('role', 'option');
      button.setAttribute('aria-selected', 'false');

      var name = document.createElement('span');
      name.className = 'block text-sm font-medium';
      name.textContent = entry.label;
      button.appendChild(name);

      if (entry.group) {
        var parent = document.createElement('span');
        parent.className = 'block text-xs text-mute';
        parent.textContent = entry.group;
        button.appendChild(parent);
      }

      button.addEventListener('click', function () {
        choose(entry);
      });

      item.appendChild(button);
      list.appendChild(item);
    });

    list.classList.remove('hidden');
    input.setAttribute('aria-expanded', 'true');
    markActive(null);
  }

  input.addEventListener('input', function () {
    var query = input.value.trim().toLowerCase();
    if (!query) {
      close();
      return;
    }
    var matches = entries.filter(function (entry) {
      return entry.search.indexOf(query) !== -1;
    }).slice(0, MAX_RESULTS);
    if (!matches.length) {
      close();
      return;
    }
    render(matches);
  });

  input.addEventListener('keydown', function (event) {
    var buttons = list.querySelectorAll('button');

    if (event.key === 'Escape') {
      close();
      return;
    }

    if (!buttons.length) return;

    var active = list.querySelector('button.is-active');
    var index = active ? Array.prototype.indexOf.call(buttons, active) : -1;

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      index = (index + 1) % buttons.length;
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      index = (index - 1 + buttons.length) % buttons.length;
    } else if (event.key === 'Enter') {
      // Never submit the listing while the picker is open; one match is
      // chosen directly, otherwise the arrow keys pick the row first.
      event.preventDefault();
      if (index < 0 && buttons.length === 1) index = 0;
      if (index >= 0) buttons[index].click();
      return;
    } else {
      return;
    }

    markActive(buttons[index]);
  });

  document.addEventListener('click', function (event) {
    if (event.target !== input && !list.contains(event.target)) close();
  });
})();
