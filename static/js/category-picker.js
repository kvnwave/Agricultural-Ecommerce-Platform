/* Branded category picker ------------------------------------------------
   Each `[data-category-picker]` field wraps a native select over the whole
   taxonomy, which is a long scroll on a phone. The visible control is a
   button showing the chosen category; it opens a panel with a search field
   and the matches. The options already in the select are the only source, so
   there is no second copy of the taxonomy and no request while typing.
   Choosing writes the select's value and fires `change`, so the reference
   panel still refreshes. Without JavaScript the select is shown untouched.

   A page may hold more than one picker, so every field is enhanced on its
   own and the option ids carry the field's index.
*/
(function () {
  // The list scrolls, so opening shows a readable slice and typing narrows it.
  var DEFAULT_RESULTS = 30;

  function enhance(field, instance) {
    var select = field.querySelector('select');
    var trigger = field.querySelector('[data-picker-trigger]');
    var label = field.querySelector('[data-category-label]');
    var panel = field.querySelector('.picker-panel');
    var search = field.querySelector('[data-picker-search]');
    var list = field.querySelector('[data-picker-list]');
    var empty = field.querySelector('[data-picker-empty]');

    if (!select || !trigger || !label || !panel || !search || !list) return;

    var optionId = 'category-option-' + instance + '-';

    var entries = [];
    Array.prototype.forEach.call(select.options, function (option) {
      if (!option.value) return;
      entries.push({
        value: option.value,
        label: option.textContent.trim(),
        search: option.textContent.toLowerCase(),
      });
    });

    function syncLabel() {
      var chosen = select.options[select.selectedIndex];
      if (chosen && chosen.value) {
        label.textContent = chosen.textContent.trim();
        label.classList.remove('text-mute');
      } else {
        label.textContent = 'Select a category';
        label.classList.add('text-mute');
      }
    }

    function close(returnFocus) {
      panel.classList.add('hidden');
      trigger.setAttribute('aria-expanded', 'false');
      if (returnFocus) trigger.focus();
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
        search.removeAttribute('aria-activedescendant');
        return;
      }
      button.classList.add('is-active');
      button.setAttribute('aria-selected', 'true');
      search.setAttribute('aria-activedescendant', button.id);
    }

    function choose(entry) {
      select.value = entry.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
      syncLabel();
      close(true);
    }

    function render(matches) {
      list.textContent = '';
      matches.forEach(function (entry, index) {
        var item = document.createElement('li');
        var button = document.createElement('button');
        button.type = 'button';
        button.id = optionId + index;
        button.className = 'picker-option';
        button.dataset.value = entry.value;
        button.setAttribute('role', 'option');
        button.setAttribute('aria-selected', 'false');
        button.textContent = entry.label;
        button.addEventListener('click', function () {
          choose(entry);
        });
        item.appendChild(button);
        list.appendChild(item);
      });
      list.classList.toggle('hidden', matches.length === 0);
      if (empty) empty.classList.toggle('hidden', matches.length !== 0);
      markActive(null);
    }

    function open() {
      search.value = '';
      render(entries.slice(0, DEFAULT_RESULTS));
      panel.classList.remove('hidden');
      trigger.setAttribute('aria-expanded', 'true');
      // A saved choice is where the farmer left off, so it starts highlighted.
      var chosen = select.options[select.selectedIndex];
      if (chosen && chosen.value) {
        var current = list.querySelector('[data-value="' + chosen.value + '"]');
        if (current) {
          markActive(current);
          current.scrollIntoView({ block: 'nearest' });
        }
      }
      search.focus();
    }

    trigger.addEventListener('click', function () {
      if (panel.classList.contains('hidden')) {
        open();
      } else {
        close(true);
      }
    });

    search.addEventListener('input', function () {
      var query = search.value.trim().toLowerCase();
      if (!query) {
        render(entries.slice(0, DEFAULT_RESULTS));
        return;
      }
      render(
        entries
          .filter(function (entry) {
            return entry.search.indexOf(query) !== -1;
          })
          .slice(0, DEFAULT_RESULTS)
      );
    });

    search.addEventListener('keydown', function (event) {
      var buttons = list.querySelectorAll('button');

      if (event.key === 'Escape') {
        event.preventDefault();
        close(true);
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
        // Never submit the listing while the picker is open.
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
      if (!field.contains(event.target)) close(false);
    });

    // The visible button owns the field label once the panel is in play.
    var fieldLabel = field.querySelector('label[for="' + select.id + '"]');
    if (fieldLabel) fieldLabel.setAttribute('for', trigger.id);

    // A required control that is visually hidden blocks the browser's own
    // submit check and cannot show its message; the server still requires the
    // category, so the button announces the requirement instead.
    select.required = false;
    trigger.setAttribute('aria-required', 'true');
    select.setAttribute('tabindex', '-1');
    select.setAttribute('aria-hidden', 'true');
    var picker = trigger.closest('.picker');
    if (picker) picker.classList.add('is-enhanced');
    syncLabel();
  }

  Array.prototype.forEach.call(
    document.querySelectorAll('[data-category-picker]'),
    enhance
  );
})();
