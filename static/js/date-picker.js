/* Branded calendar for "Available from" -----------------------------------
   The native date picker cannot carry the marketplace's colours, so the
   visible control is a button showing the chosen day and it opens a calendar
   drawn in the brand's own tokens. The real `<input type="date">` stays in
   the form: it holds the ISO value that submits, and without JavaScript it
   is the whole field, native picker included.
*/
(function () {
  var field = document.querySelector('[data-date-picker]');
  if (!field) return;

  var input = field.querySelector('input[type="date"]');
  var trigger = field.querySelector('[data-picker-trigger]');
  var label = field.querySelector('[data-date-label]');
  var panel = field.querySelector('.picker-panel');

  if (!input || !trigger || !label || !panel) return;

  var MONTHS = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];
  var WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];

  var today = startOfDay(new Date());
  var view = startOfMonth(today);

  function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  }

  function startOfMonth(date) {
    return new Date(date.getFullYear(), date.getMonth(), 1);
  }

  function iso(date) {
    var month = String(date.getMonth() + 1).padStart(2, '0');
    var day = String(date.getDate()).padStart(2, '0');
    return date.getFullYear() + '-' + month + '-' + day;
  }

  function parseValue() {
    var value = input.value;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    var parts = value.split('-').map(Number);
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function sameDay(a, b) {
    return (
      a.getFullYear() === b.getFullYear() &&
      a.getMonth() === b.getMonth() &&
      a.getDate() === b.getDate()
    );
  }

  function dayLabel(date) {
    return date.toLocaleDateString(undefined, {
      weekday: 'long',
      month: 'long',
      day: 'numeric',
      year: 'numeric',
    });
  }

  function shortDate(date) {
    return date.toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    });
  }

  function syncLabel() {
    var chosen = parseValue();
    if (chosen) {
      label.textContent = shortDate(chosen);
      label.classList.remove('text-mute');
    } else {
      label.textContent = 'Pick a date';
      label.classList.add('text-mute');
    }
  }

  function close(returnFocus) {
    panel.classList.add('hidden');
    trigger.setAttribute('aria-expanded', 'false');
    if (returnFocus) trigger.focus();
  }

  function pick(value) {
    input.value = value;
    input.dispatchEvent(new Event('change', { bubbles: true }));
    syncLabel();
    close(true);
  }

  function navButton(glyph, name, step) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'calendar-nav';
    button.setAttribute('aria-label', name);
    button.textContent = glyph;
    button.addEventListener('click', function () {
      view = new Date(view.getFullYear(), view.getMonth() + step, 1);
      render();
    });
    return button;
  }

  function render() {
    panel.textContent = '';

    var head = document.createElement('div');
    head.className = 'calendar-head';
    var title = document.createElement('span');
    title.className = 'calendar-title';
    title.setAttribute('aria-live', 'polite');
    title.textContent = MONTHS[view.getMonth()] + ' ' + view.getFullYear();
    head.appendChild(navButton('\u2039', 'Previous month', -1));
    head.appendChild(title);
    head.appendChild(navButton('\u203A', 'Next month', 1));

    var weekdays = document.createElement('div');
    weekdays.className = 'calendar-weekdays';
    WEEKDAYS.forEach(function (name) {
      var span = document.createElement('span');
      span.setAttribute('aria-hidden', 'true');
      span.textContent = name;
      weekdays.appendChild(span);
    });

    var grid = document.createElement('div');
    grid.className = 'calendar-grid';

    // Blank cells keep the first day under its weekday column.
    var lead = view.getDay();
    for (var blank = 0; blank < lead; blank += 1) {
      var spacer = document.createElement('span');
      spacer.setAttribute('aria-hidden', 'true');
      grid.appendChild(spacer);
    }

    var daysInMonth = new Date(
      view.getFullYear(),
      view.getMonth() + 1,
      0
    ).getDate();
    var chosen = parseValue();

    for (var day = 1; day <= daysInMonth; day += 1) {
      var date = new Date(view.getFullYear(), view.getMonth(), day);
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'calendar-day';
      button.textContent = String(day);
      button.dataset.iso = iso(date);
      button.setAttribute('aria-label', dayLabel(date));
      if (chosen && sameDay(date, chosen)) {
        button.classList.add('is-selected');
        button.setAttribute('aria-selected', 'true');
      }
      if (sameDay(date, today)) button.classList.add('is-today');
      button.addEventListener('click', function () {
        pick(this.dataset.iso);
      });
      grid.appendChild(button);
    }

    panel.appendChild(head);
    panel.appendChild(weekdays);
    panel.appendChild(grid);
  }

  function open() {
    var chosen = parseValue();
    view = startOfMonth(chosen || today);
    render();
    panel.classList.remove('hidden');
    trigger.setAttribute('aria-expanded', 'true');
    var focusDay =
      panel.querySelector('.calendar-day.is-selected') ||
      panel.querySelector('.calendar-day.is-today') ||
      panel.querySelector('.calendar-day');
    if (focusDay) focusDay.focus();
  }

  trigger.addEventListener('click', function () {
    if (panel.classList.contains('hidden')) {
      open();
    } else {
      close(true);
    }
  });

  panel.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
    }
  });

  document.addEventListener('click', function (event) {
    if (!field.contains(event.target)) close(false);
  });

  // The visible button carries the field label once it is the control.
  var fieldLabel = field.querySelector('label[for="' + input.id + '"]');
  if (fieldLabel) fieldLabel.setAttribute('for', trigger.id);

  // A required control that is visually hidden blocks the browser's own
  // submit check and cannot show its message; the server still requires the
  // day, so the button announces the requirement instead.
  input.required = false;
  trigger.setAttribute('aria-required', 'true');
  input.setAttribute('tabindex', '-1');
  input.setAttribute('aria-hidden', 'true');

  var picker = trigger.closest('.picker');
  if (picker) picker.classList.add('is-enhanced');
  syncLabel();
})();
