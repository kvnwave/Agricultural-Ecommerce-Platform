// Live save counts for the listing cards, and live membership for the saved
// grid.
//
// The like control is an htmx form that swaps only itself, so the card footer
// label ("1 save" / "2 saves") is carried over from the fresh partial's
// `data-likes-label`. The script never builds that text itself, so the server
// stays the only place that pluralizes. The saved page's
// grid is server-rendered: after a toggle it is refetched as a fragment, so
// the server still decides which cards, which page and which empty state.
//
// Without this file nothing breaks: the form posts normally and the response
// redirects to a freshly rendered page.

(function () {
  "use strict";

  var CHANNEL_NAME = "listing-likes";
  var SAVED_FRAGMENT_HEADER = "X-Saved-Fragment";
  var channel = null;
  var refreshInFlight = false;
  var refreshQueued = false;
  // htmx replaces the like form before `htmx:afterSwap` fires, which takes any
  // focus the clicked heart had. Remember it while the old markup still exists.
  var focusInSavedRegion = false;

  try {
    if (window.BroadcastChannel) {
      channel = new window.BroadcastChannel(CHANNEL_NAME);
    }
  } catch (error) {
    channel = null;
  }

  function savedRegion() {
    return document.getElementById("saved-results");
  }

  function setStatus(message) {
    var status = document.querySelector("[data-saved-status]");
    if (status) {
      status.textContent = message;
    }
  }

  // The form itself carries the new state, so a fresh swap is the only source
  // of truth for the count: no client-side incrementing.
  function freshForm(id) {
    return document.querySelector(
      '[data-listing-like][data-listing-id="' + id + '"]'
    );
  }

  function updateSaves(id, label) {
    if (typeof label !== "string" || !label) {
      return;
    }
    document
      .querySelectorAll('[data-listing-saves="' + id + '"]')
      .forEach(function (node) {
        node.textContent = label;
      });
  }

  function refreshSaved() {
    var region = savedRegion();
    if (!region || !window.fetch) {
      return;
    }
    if (refreshInFlight) {
      refreshQueued = true;
      return;
    }
    refreshInFlight = true;

    // The card holding focus was just replaced, so the region takes focus back
    // instead of dropping the keyboard user onto the document body.
    var activeInside = focusInSavedRegion;
    focusInSavedRegion = false;

    window
      .fetch(window.location.href, {
        credentials: "same-origin",
        headers: { Accept: "text/html", "X-Saved-Fragment": "1" },
      })
      .then(function (response) {
        return response.ok ? response.text() : Promise.reject(response.status);
      })
      .then(function (html) {
        var current = savedRegion();
        if (!current) {
          return;
        }
        current.innerHTML = html;
        // The refreshed grid's like forms are new elements: htmx only
        // initializes what it swapped itself, not what a script inserted.
        if (window.htmx && window.htmx.process) {
          window.htmx.process(current);
        }
        if (activeInside) {
          current.focus();
        }
        setStatus("Saved listings updated.");
      })
      .catch(function () {
        setStatus("Could not update saved listings.");
      })
      .then(function () {
        refreshInFlight = false;
        if (refreshQueued) {
          refreshQueued = false;
          refreshSaved();
        }
      });
  }

  function broadcast(id, label, liked) {
    if (!channel) {
      return;
    }
    try {
      channel.postMessage({ listingId: id, label: label, liked: liked });
    } catch (error) {
      channel = null;
    }
  }

  document.addEventListener("htmx:beforeSwap", function () {
    var region = savedRegion();
    var active = document.activeElement;
    focusInSavedRegion = Boolean(
      region && active && active !== document.body && region.contains(active)
    );
  });

  document.addEventListener("htmx:afterSwap", function (event) {
    var elt = event.detail && event.detail.elt;
    if (!elt || typeof elt.getAttribute !== "function") {
      return;
    }
    var id = elt.getAttribute("data-listing-id");
    if (!id || !elt.hasAttribute("data-listing-like")) {
      return;
    }

    var form = freshForm(id);
    if (!form) {
      return;
    }
    var label = form.getAttribute("data-likes-label");
    var liked = form.getAttribute("data-liked") === "1";

    updateSaves(id, label);

    // On the saved page every card is saved, so an unsaved result means this
    // card no longer belongs in the grid.
    if (!liked && savedRegion()) {
      refreshSaved();
    } else {
      focusInSavedRegion = false;
    }

    broadcast(id, label, liked);
  });

  if (channel) {
    channel.addEventListener("message", function (event) {
      var data = event.data || {};
      if (!data.listingId) {
        return;
      }
      updateSaves(data.listingId, data.label);
      // Another tab saved or removed a listing: re-read the saved grid so a
      // save made there appears here without a reload.
      if (savedRegion()) {
        refreshSaved();
      }
    });
  }

  // Referenced so the header constant documents the contract in one place.
  void SAVED_FRAGMENT_HEADER;
})();
