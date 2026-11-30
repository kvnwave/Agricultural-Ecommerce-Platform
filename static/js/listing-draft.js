/*
 * Keep what a farmer typed into the create-listing form on this device.
 *
 * A farmer posting produce is often on a phone with a weak connection. The
 * form saves nothing until submit, so a refresh, a discarded tab, or a dropped
 * connection loses the description they just wrote. Every change is written to
 * localStorage after a short pause, and the next visit offers it back.
 *
 * Only text/select/radio/checkbox values are stored. Photos cannot survive a
 * reload, and the nearby-markets rows are rebuilt from the restored location.
 *
 * Pages carrying [data-clear-listing-draft] (the farmer dashboard, which is
 * where a successful create redirects) forget the draft. A failed POST never
 * reaches that page, which is exactly why the draft survives it.
 */
(function () {
  'use strict';

  var KEY_PREFIX = 'listingDraft:v1:';
  var PAYLOAD_VERSION = 1;
  var TTL_MS = 7 * 24 * 60 * 60 * 1000;
  var WRITE_DELAY_MS = 600;

  // Fields restored verbatim. Markets, photos and remove_images are absent on
  // purpose: the first is rebuilt from the location, the others are files.
  var VALUE_FIELDS = [
    'title',
    'category',
    'description',
    'price',
    'unit',
    'stock_quantity',
    'meetup_location',
    'meetup_notes',
    'status',
    'status_note'
  ];
  var CHECKED_FIELDS = [
    'is_free',
    'bulk_order',
    'direct_to_market',
    'delivery'
  ];

  function getStore() {
    try {
      var probe = '__listingDraftProbe__';
      window.localStorage.setItem(probe, '1');
      window.localStorage.removeItem(probe);
      return window.localStorage;
    } catch (error) {
      // Private browsing, disabled storage, or a full quota. The form keeps
      // working exactly as it did before; nothing is saved.
      return null;
    }
  }

  var store = getStore();
  if (!store) return;

  function remove(key) {
    try {
      store.removeItem(key);
    } catch (error) {
      store = null;
    }
  }

  var clearMarker = document.querySelector('[data-clear-listing-draft]');
  if (clearMarker) {
    var clearedOwner = clearMarker.getAttribute('data-clear-listing-draft');
    if (clearedOwner) remove(KEY_PREFIX + clearedOwner);
  }

  var form = document.getElementById('listing-form');
  if (!form) return;

  var owner = form.getAttribute('data-listing-draft-user');
  if (!owner) return; // The edit form carries no draft.

  var key = KEY_PREFIX + owner;
  var banner = document.getElementById('listing-draft-banner');
  var bannerMessage = document.getElementById('listing-draft-message');
  var restoreButton = banner
    ? banner.querySelector('[data-draft-restore]')
    : null;
  var discardButton = banner
    ? banner.querySelector('[data-draft-discard]')
    : null;
  var timer = null;
  var pending = false;
  var lastDraft = null;

  function byId(name) {
    return document.getElementById('id_' + name);
  }

  function readCondition() {
    var checked = form.querySelector('input[name="condition"]:checked');
    return checked ? checked.value : '';
  }

  function writeCondition(value) {
    if (!value) return;
    Array.prototype.forEach.call(
      form.querySelectorAll('input[name="condition"]'),
      function (radio) {
        radio.checked = radio.value === value;
      }
    );
  }

  function readFields() {
    var fields = { condition: readCondition() };
    VALUE_FIELDS.forEach(function (name) {
      var element = byId(name);
      if (element) fields[name] = element.value;
    });
    CHECKED_FIELDS.forEach(function (name) {
      var element = byId(name);
      if (element) fields[name] = element.checked;
    });
    return fields;
  }

  function applyFields(fields) {
    VALUE_FIELDS.forEach(function (name) {
      var element = byId(name);
      if (element && typeof fields[name] === 'string') {
        element.value = fields[name];
      }
    });
    CHECKED_FIELDS.forEach(function (name) {
      var element = byId(name);
      if (element && typeof fields[name] === 'boolean') {
        element.checked = fields[name];
      }
    });
    writeCondition(fields.condition);

    // The page's own script owns the price visibility and the market panel.
    // A change event is how it learns these values moved. The location event
    // reloads nearby markets for the restored place when the toggle is on.
    ['is_free', 'meetup_location'].forEach(function (name) {
      var element = byId(name);
      if (!element) return;
      element.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }

  // The form as the server rendered it. An untouched form never creates a
  // draft, and a draft identical to what is already on the page is not offered.
  var initial = JSON.stringify(readFields());

  function save() {
    pending = false;
    clearTimeout(timer);
    var serialized = JSON.stringify(readFields());
    if (serialized === initial) {
      // Nothing worth keeping. Leave anything already stored alone: a restore
      // followed by a small edit must not erase the farmer's text.
      return;
    }
    try {
      store.setItem(
        key,
        JSON.stringify({
          v: PAYLOAD_VERSION,
          savedAt: Date.now(),
          fields: JSON.parse(serialized)
        })
      );
    } catch (error) {
      // A full quota or revoked storage: stop trying, keep the form usable.
      store = null;
    }
  }

  function scheduleSave() {
    if (!store) return;
    pending = true;
    clearTimeout(timer);
    timer = setTimeout(save, WRITE_DELAY_MS);
  }

  function isPhotoInput(target) {
    return target === byId('images');
  }

  form.addEventListener('input', function (event) {
    if (!isPhotoInput(event.target)) scheduleSave();
  });
  form.addEventListener('change', function (event) {
    if (!isPhotoInput(event.target)) scheduleSave();
  });

  // A discarded tab or a locked phone can end the page without a submit, so
  // flush the last few words instead of waiting for the debounce.
  window.addEventListener('pagehide', function () {
    if (pending) save();
  });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden' && pending) save();
  });

  function readDraft() {
    var raw;
    try {
      raw = store.getItem(key);
    } catch (error) {
      return null;
    }
    if (!raw) return null;

    var payload = null;
    try {
      payload = JSON.parse(raw);
    } catch (error) {
      payload = null;
    }
    var valid =
      payload &&
      payload.v === PAYLOAD_VERSION &&
      payload.fields &&
      typeof payload.savedAt === 'number' &&
      Date.now() - payload.savedAt <= TTL_MS;
    if (!valid) {
      remove(key);
      return null;
    }
    return payload;
  }

  lastDraft = readDraft();
  if (lastDraft && banner) {
    // Cover a re-rendered form too: the server already put the submitted
    // values on the page, so there is nothing to offer.
    if (JSON.stringify(lastDraft.fields) !== initial) {
      banner.classList.remove('hidden');
    }
  }

  if (restoreButton && discardButton) {
    restoreButton.addEventListener('click', function () {
      if (!lastDraft) return;
      applyFields(lastDraft.fields || {});
      initial = JSON.stringify(readFields());
      pending = false;
      clearTimeout(timer);
      if (bannerMessage) {
        bannerMessage.textContent = 'Restored what you typed.';
      }
      restoreButton.remove();
      discardButton.remove();
    });

    discardButton.addEventListener('click', function () {
      remove(key);
      lastDraft = null;
      pending = false;
      clearTimeout(timer);
      if (banner) banner.classList.add('hidden');
    });
  }

  // "Clear details" means start over, so the stored draft goes with it.
  form.addEventListener('reset', function () {
    setTimeout(function () {
      remove(key);
      lastDraft = null;
      pending = false;
      clearTimeout(timer);
      initial = JSON.stringify(readFields());
      if (banner) banner.classList.add('hidden');
    }, 0);
  });
})();
