// Instant marketplace search: a debounced result refresh plus an
// autocomplete list for the browse page's search box.
//
// The filter sheet runs on the same form: its handle pair, its live count and
// its Clear all are conveniences over fields that already submit.
//
// The page still works without this file: the form submits normally and the
// server renders the same results.

(function () {
  "use strict";

  var form = document.getElementById("browse-filters");
  var input = document.getElementById("search-input");
  var suggestions = document.getElementById("search-suggestions");
  var results = document.getElementById("listing-results");
  var status = document.getElementById("search-status");
  var dialog = document.getElementById("filter-dialog");
  // A page may offer more than one way in: the category page has the
  // location row and the strip's Filter button.
  var openFilters = document.querySelectorAll("[data-open-filters]");
  var panel = document.getElementById("search-panel");

  if (!form || !input || !suggestions || !results) {
    return;
  }

  var resultTimer = null;
  var latestRequest = 0;

  function field(name) {
    return form.elements.namedItem(name);
  }

  // The filters live in a native dialog; the same form submits either way.
  function closeFilters() {
    if (dialog && dialog.open) dialog.close();
  }

  // --- The filter sheet -------------------------------------------------

  var sheet = {
    priceMin: dialog && dialog.querySelector("[data-price-min]"),
    priceMax: dialog && dialog.querySelector("[data-price-max]"),
    minBox: document.getElementById("filter-min-price"),
    maxBox: document.getElementById("filter-max-price"),
    card: dialog && dialog.querySelector("[data-price-card]"),
    chipMin: dialog && dialog.querySelector("[data-chip-min]"),
    chipMax: dialog && dialog.querySelector("[data-chip-max]"),
    clear: dialog && dialog.querySelector("[data-clear-filters]"),
    countWrap: dialog && dialog.querySelector("[data-filter-count-wrap]"),
    count: dialog && dialog.querySelector("[data-filter-count]"),
    total: dialog && dialog.querySelector("[data-result-total]"),
    location: document.getElementById("filter-location"),
    locationList: dialog && dialog.querySelector("[data-location-list]"),
  };

  // A band narrower than the slider's own ends is a real filter; the full
  // band is not, so a visitor who never touches the price keeps free listings.
  function bandActive() {
    if (!sheet.priceMin) return false;
    return (
      Number(sheet.priceMin.value) > Number(sheet.priceMin.min) ||
      Number(sheet.priceMax.value) < Number(sheet.priceMax.max)
    );
  }

  function drawBand() {
    if (!sheet.card || !sheet.priceMin) return;
    var low = Number(sheet.priceMin.min);
    var high = Number(sheet.priceMax.max);
    var span = high - low || 1;
    var from = ((Number(sheet.priceMin.value) - low) / span) * 100;
    var to = ((Number(sheet.priceMax.value) - low) / span) * 100;

    // Custom properties through the CSSOM: the CSP blocks inline styles, not
    // the style object.
    sheet.card.style.setProperty("--from", Math.min(from, to).toFixed(2) + "%");
    sheet.card.style.setProperty("--to", Math.max(from, to).toFixed(2) + "%");

    // A chip that would sit on an end chip is noise, so the end carries it.
    if (sheet.chipMin) {
      sheet.chipMin.textContent = "₱" + sheet.priceMin.value;
      sheet.chipMin.hidden = Number(sheet.priceMin.value) <= low;
    }
    if (sheet.chipMax) {
      sheet.chipMax.textContent = "₱" + sheet.priceMax.value;
      sheet.chipMax.hidden = Number(sheet.priceMax.value) >= high;
    }
  }

  function syncBoxes() {
    if (!sheet.minBox || !sheet.priceMin) return;
    sheet.minBox.value = bandActive() ? sheet.priceMin.value : "";
    sheet.maxBox.value = bandActive() ? sheet.priceMax.value : "";
  }

  function boxToHandles() {
    if (!sheet.priceMin) return;
    var low = Number(sheet.priceMin.min);
    var high = Number(sheet.priceMin.max);
    var min = sheet.minBox.value.trim();
    var max = sheet.maxBox.value.trim();
    if (min !== "") {
      sheet.priceMin.value = String(Math.min(Math.max(Number(min), low), high));
    }
    if (max !== "") {
      sheet.priceMax.value = String(Math.min(Math.max(Number(max), low), high));
    }
    if (Number(sheet.priceMin.value) > Number(sheet.priceMax.value)) {
      var swap = sheet.priceMin.value;
      sheet.priceMin.value = sheet.priceMax.value;
      sheet.priceMax.value = swap;
    }
    drawBand();
    updateCount();
  }

  function activeFilters() {
    var count = 0;
    ["category", "condition", "pricing"].forEach(function (name) {
      var control = field(name);
      if (control && control.value) count += 1;
    });
    var location = field("location");
    if (location && location.value.trim()) count += 1;
    if (bandActive()) count += 1;
    return count;
  }

  function updateCount() {
    if (!sheet.count) return;
    var count = activeFilters();
    sheet.count.textContent = String(count);
    if (sheet.countWrap) sheet.countWrap.hidden = count === 0;
  }

  function updateRowValues() {
    if (!dialog) return;
    ["category", "condition", "pricing", "location"].forEach(function (name) {
      var control = field(name);
      var target = dialog.querySelector('[data-row-value="' + name + '"]');
      if (!control || !target) return;
      var text = control.value.trim();
      if (control.tagName === "SELECT") {
        text = control.value ? control.options[control.selectedIndex].text.trim() : "";
      }
      target.textContent = text || target.getAttribute("data-empty");
    });
  }

  function refreshSheet() {
    drawBand();
    syncBoxes();
    updateRowValues();
    updateCount();
  }

  function refreshSoon() {
    window.clearTimeout(resultTimer);
    resultTimer = window.setTimeout(refreshResults, 250);
  }

  if (dialog) {
    Array.prototype.forEach.call(openFilters, function (button) {
      button.addEventListener("click", function () {
        if (!dialog.open) dialog.showModal();
        refreshSheet();
      });
    });
    Array.prototype.forEach.call(
      dialog.querySelectorAll("[data-close-filters]"),
      function (button) {
        button.addEventListener("click", closeFilters);
      }
    );
    // A click on the backdrop lands on the dialog element itself.
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) closeFilters();
    });

    Array.prototype.forEach.call(dialog.querySelectorAll("select"), function (select) {
      select.addEventListener("change", function () {
        refreshSheet();
        refreshResults();
      });
    });

    refreshSheet();
  }

  if (sheet.priceMin && sheet.priceMax) {
    sheet.priceMin.addEventListener("input", function () {
      if (Number(sheet.priceMin.value) > Number(sheet.priceMax.value)) {
        sheet.priceMin.value = sheet.priceMax.value;
      }
      refreshSheet();
      refreshSoon();
    });
    sheet.priceMax.addEventListener("input", function () {
      if (Number(sheet.priceMax.value) < Number(sheet.priceMin.value)) {
        sheet.priceMax.value = sheet.priceMin.value;
      }
      refreshSheet();
      refreshSoon();
    });
  }

  if (sheet.minBox && sheet.maxBox) {
    [sheet.minBox, sheet.maxBox].forEach(function (box) {
      box.addEventListener("input", function () {
        boxToHandles();
        refreshSoon();
      });
    });
  }

  if (sheet.clear) {
    sheet.clear.addEventListener("click", function () {
      ["category", "condition", "pricing"].forEach(function (name) {
        var control = field(name);
        if (control) control.value = "";
      });
      var location = field("location");
      if (location) location.value = "";
      hidePlaces();
      if (sheet.priceMin) {
        sheet.priceMin.value = sheet.priceMin.min;
        sheet.priceMax.value = sheet.priceMax.max;
      }
      refreshSheet();
      refreshResults();
    });
  }

  // --- The location row's place list ------------------------------------

  var placeTimer = null;

  function hidePlaces() {
    if (!sheet.locationList) return;
    sheet.locationList.hidden = true;
    sheet.locationList.innerHTML = "";
  }

  function fetchPlaces() {
    if (!sheet.location || !sheet.locationList) return;
    var query = sheet.location.value.trim();
    var url = sheet.location.getAttribute("data-suggest-url");
    if (query.length < 2 || !url) {
      hidePlaces();
      return;
    }

    fetch(url + "?q=" + encodeURIComponent(query), {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (payload) {
        var places = (payload && payload.suggestions) || [];
        if (!places.length || sheet.location.value.trim() !== query) {
          hidePlaces();
          return;
        }
        sheet.locationList.innerHTML = "";
        places.forEach(function (place) {
          var item = document.createElement("li");
          var button = document.createElement("button");
          button.type = "button";
          button.setAttribute("role", "option");
          button.className =
            "flex w-full items-baseline justify-between gap-2 px-3 py-2 text-left text-sm text-ink hover:bg-mist";
          button.textContent = place.label;
          if (place.kind) {
            var kind = document.createElement("span");
            kind.className = "shrink-0 text-xs text-mute";
            kind.textContent = place.kind;
            button.appendChild(kind);
          }
          button.addEventListener("click", function () {
            // The filter matches the place's own name, so the label's parents
            // do not have to appear in every listing's meet-up text.
            sheet.location.value = place.name;
            hidePlaces();
            refreshSheet();
            refreshResults();
          });
          item.appendChild(button);
          sheet.locationList.appendChild(item);
        });
        sheet.locationList.hidden = false;
      })
      .catch(hidePlaces);
  }

  if (sheet.location) {
    sheet.location.addEventListener("input", function () {
      window.clearTimeout(placeTimer);
      updateRowValues();
      placeTimer = window.setTimeout(fetchPlaces, 180);
    });
    sheet.location.addEventListener("blur", function () {
      window.setTimeout(hidePlaces, 150);
    });
  }

  // --- The saved-search panel -------------------------------------------

  // The saved-search panel sits under the pill. Focus shows it, a typed
  // character or Escape closes it, and so does a click anywhere else, because
  // it covers the category strip while it is open.
  function openPanel() {
    if (panel) panel.classList.remove("hidden");
  }

  function closePanel() {
    if (panel) panel.classList.add("hidden");
  }

  if (panel) {
    input.addEventListener("focus", openPanel);
    document.addEventListener("click", function (event) {
      if (event.target === input || panel.contains(event.target)) {
        return;
      }
      closePanel();
    });
  }

  var suggestUrl = input.getAttribute("data-suggest-url");
  var options = [];
  var activeIndex = -1;
  var suggestTimer = null;

  function searchUrl() {
    var url = new URL(window.location.href);
    var data = new FormData(form);
    [
      "q",
      "sort",
      "category",
      "condition",
      "pricing",
      "location",
      "min_price",
      "max_price",
    ].forEach(function (name) {
      var value = (data.get(name) || "").toString().trim();
      if (value) {
        url.searchParams.set(name, value);
      } else {
        url.searchParams.delete(name);
      }
    });
    url.searchParams.delete("page");
    return url;
  }

  function hideSuggestions() {
    suggestions.classList.add("hidden");
    suggestions.innerHTML = "";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    options = [];
    activeIndex = -1;
  }

  function setActive(index) {
    var nodes = suggestions.querySelectorAll("[role='option']");
    if (!nodes.length) {
      return;
    }
    activeIndex = (index + nodes.length) % nodes.length;
    nodes.forEach(function (node, position) {
      var selected = position === activeIndex;
      node.classList.toggle("bg-mist", selected);
      node.setAttribute("aria-selected", selected ? "true" : "false");
      if (selected) {
        input.setAttribute("aria-activedescendant", node.id);
        node.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function choose(option) {
    if (!option) {
      return;
    }
    input.value = option.query;
    hideSuggestions();
    closePanel();
    refreshResults();
  }

  function renderSuggestions(payload) {
    options = payload.suggestions || [];
    if (!options.length) {
      hideSuggestions();
      return;
    }

    suggestions.innerHTML = "";
    options.forEach(function (option, index) {
      var item = document.createElement("li");
      item.id = "search-suggestion-" + index;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", "false");
      item.className =
        "flex cursor-pointer items-center justify-between gap-3 px-3.5 py-2 text-sm text-ink hover:bg-mist";

      var label = document.createElement("span");
      label.textContent = option.label;
      item.appendChild(label);

      if (option.kind === "category") {
        var hint = document.createElement("span");
        hint.className = "shrink-0 text-xs text-mute";
        hint.textContent = "Category";
        item.appendChild(hint);
      }

      // mousedown beats blur, so a click lands before the list is hidden.
      item.addEventListener("mousedown", function (event) {
        event.preventDefault();
        choose(option);
      });
      item.addEventListener("mouseenter", function () {
        setActive(index);
      });

      suggestions.appendChild(item);
    });

    suggestions.classList.remove("hidden");
    input.setAttribute("aria-expanded", "true");
    activeIndex = -1;
  }

  function fetchSuggestions() {
    var query = input.value.trim();
    if (query.length < 2 || !suggestUrl) {
      hideSuggestions();
      return;
    }

    var url = new URL(suggestUrl, window.location.origin);
    url.searchParams.set("q", query);

    fetch(url.toString(), {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (payload) {
        // Ignore a response for a query the visitor has already replaced.
        if (payload && input.value.trim() === payload.query) {
          renderSuggestions(payload);
        }
      })
      .catch(function () {
        hideSuggestions();
      });
  }

  function refreshResults() {
    var url = searchUrl();
    var requestId = ++latestRequest;

    if (status) {
      status.textContent = "Updating results\u2026";
    }

    fetch(url.toString(), {
      credentials: "same-origin",
      headers: { Accept: "text/html", "X-Listings-Fragment": "1" },
    })
      .then(function (response) {
        return response.ok ? response.text() : Promise.reject(response.status);
      })
      .then(function (html) {
        if (requestId !== latestRequest) {
          return;
        }
        results.innerHTML = html;
        // Script-inserted markup is not initialized by htmx; without this the
        // fresh cards' save hearts stop using hx-post until the next reload.
        if (window.htmx && window.htmx.process) {
          window.htmx.process(results);
        }
        window.history.replaceState(null, "", url.toString());

        // The true total, every page, so the sheet's button never shows the
        // 24 cards on this page as the whole answer.
        var total = results.querySelector("[data-result-count]");
        var count = total ? Number(total.textContent.trim()) : 0;
        if (sheet.total) sheet.total.textContent = String(count);
        if (status) {
          status.textContent = count === 1 ? "1 listing" : count + " listings";
        }
      })
      .catch(function () {
        if (status) {
          status.textContent = "Could not update results.";
        }
      });
  }

  input.addEventListener("input", function () {
    closePanel();
    window.clearTimeout(suggestTimer);
    window.clearTimeout(resultTimer);

    suggestTimer = window.setTimeout(fetchSuggestions, 120);
    resultTimer = window.setTimeout(refreshResults, 250);
  });

  input.addEventListener("keydown", function (event) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (suggestions.classList.contains("hidden")) {
        fetchSuggestions();
      } else {
        setActive(activeIndex + 1);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!suggestions.classList.contains("hidden")) {
        setActive(activeIndex - 1);
      }
    } else if (event.key === "Enter") {
      if (activeIndex >= 0 && options[activeIndex]) {
        event.preventDefault();
        choose(options[activeIndex]);
      }
    } else if (event.key === "Escape") {
      hideSuggestions();
      closePanel();
    }
  });

  input.addEventListener("blur", function () {
    // A click on an option is handled by its mousedown handler first.
    window.setTimeout(hideSuggestions, 100);
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    hideSuggestions();
    closePanel();
    closeFilters();
    refreshResults();
  });
})();
