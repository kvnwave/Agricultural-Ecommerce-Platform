// Instant marketplace search: a debounced result refresh plus an
// autocomplete list for the browse page's search box.
//
// The page still works without this file: the form submits normally and the
// server renders the same results. This only removes the page reload.

(function () {
  "use strict";

  var form = document.getElementById("browse-filters");
  var input = document.getElementById("search-input");
  var suggestions = document.getElementById("search-suggestions");
  var results = document.getElementById("listing-results");
  var status = document.getElementById("search-status");
  var dialog = document.getElementById("filter-dialog");
  var openFilters = document.querySelector("[data-open-filters]");
  var panel = document.getElementById("search-panel");

  if (!form || !input || !suggestions || !results) {
    return;
  }

  // The filters live in a native dialog; the same form submits either way.
  function closeFilters() {
    if (dialog && dialog.open) dialog.close();
  }

  if (dialog) {
    if (openFilters) {
      openFilters.addEventListener("click", function () {
        if (!dialog.open) dialog.showModal();
      });
    }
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
  }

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
  var resultTimer = null;
  var latestRequest = 0;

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

        var cards = results.querySelectorAll("article").length;
        if (status) {
          status.textContent =
            cards === 1 ? "1 listing" : cards + " listings";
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
