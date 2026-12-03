// Browse appends the next page of cards when the bottom comes near, so the
// listing feed reads as one scroll instead of a stack of pages.
//
// The page ships one real link inside [data-listing-sentinel] (see
// templates/listings/_next_page.html). With this file an IntersectionObserver
// follows that link a screen early and appends what it returns; without this
// file the link pages the old way, and ?page=3 still renders page three alone.
//
// The response is the same fragment instant search uses (X-Listings-Fragment),
// so paging needs no view or URL of its own.
(function () {
  "use strict";

  var results = document.getElementById("listing-results");
  if (!results || !("IntersectionObserver" in window)) {
    return;
  }

  var loading = false;

  var observer = new IntersectionObserver(
    function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          load();
        }
      });
    },
    // Start before the link is visible, so a normal scroll never waits on it.
    { rootMargin: "600px 0px" }
  );

  function sentinel() {
    return results.querySelector("[data-listing-sentinel]");
  }

  function grid() {
    return results.querySelector("[data-listing-grid]");
  }

  function status(text) {
    var line = results.querySelector("[data-listing-status]");
    if (line) {
      line.textContent = text;
    }
  }

  // Appended cards carry htmx controls (the save heart, the More menu), which
  // only work once htmx has seen them.
  function processGrid() {
    if (window.htmx && window.htmx.process) {
      window.htmx.process(grid());
    }
  }

  function watch() {
    var node = sentinel();
    if (node) {
      observer.observe(node);
    }
  }

  function load() {
    var current = sentinel();
    if (!current || loading) {
      return;
    }
    var link = current.querySelector("a");
    if (!link) {
      return;
    }

    loading = true;
    status("Loading more listings\u2026");

    fetch(link.href, {
      credentials: "same-origin",
      headers: { Accept: "text/html", "X-Listings-Fragment": "1" },
    })
      .then(function (response) {
        return response.ok ? response.text() : Promise.reject(response.status);
      })
      .then(function (html) {
        // A filter change or a back navigation can replace the grid while this
        // page is in flight. The old sentinel is detached then, and its cards
        // belong to a list the visitor has already left.
        if (!current.isConnected) {
          return;
        }

        var page = new DOMParser().parseFromString(html, "text/html");
        var incoming = page.querySelector("[data-listing-grid]");
        var list = grid();
        if (list && incoming) {
          while (incoming.firstElementChild) {
            list.appendChild(incoming.firstElementChild);
          }
        }

        var next =
          page.querySelector("[data-listing-sentinel]") ||
          page.querySelector("[data-listing-end]");
        if (next) {
          current.replaceWith(next);
        } else {
          current.remove();
        }
        processGrid();

        if (sentinel()) {
          status(grid() ? grid().children.length + " listings shown" : "");
          watch();
        }
      })
      .catch(function () {
        // The link is still on the page, so a visitor can retry by hand.
        status("Could not load more listings.");
      })
      .then(function () {
        loading = false;
      });
  }

  watch();
})();
