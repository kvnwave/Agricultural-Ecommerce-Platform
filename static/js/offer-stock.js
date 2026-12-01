// Warn about an offer larger than the listing's published stock.
//
// The offer panel is a server-rendered fragment that htmx replaces after every
// offer event, so both behaviours listen on the document instead of binding to
// a form that may already be gone: the buyer's live caution under the quantity
// field, and the farmer's confirmation dialog before accepting.
(function () {
  "use strict";

  function asNumber(value) {
    var parsed = parseFloat(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function publishedStock(form) {
    return form ? asNumber(form.getAttribute("data-listing-stock")) : null;
  }

  document.addEventListener("input", function (event) {
    var input = event.target.closest("[data-offer-quantity]");
    if (!input) {
      return;
    }
    var form = input.form;
    var warning = form ? form.querySelector("[data-offer-stock-warning]") : null;
    if (!warning) {
      return;
    }
    var stock = publishedStock(form);
    var quantity = asNumber(input.value);
    warning.hidden = !(
      stock !== null &&
      quantity !== null &&
      quantity > stock
    );
  });

  document.addEventListener("click", function (event) {
    var openButton = event.target.closest("[data-offer-accept]");
    if (openButton) {
      var dialog = document.getElementById("offer-stock-dialog");
      // Without <dialog> support the button stays a plain submit, which is
      // still a valid acceptance; the inline note has already warned.
      if (dialog && typeof dialog.showModal === "function") {
        event.preventDefault();
        dialog.showModal();
      }
      return;
    }

    var closeButton = event.target.closest("[data-offer-stock-close]");
    if (closeButton) {
      var open = closeButton.closest("dialog");
      if (open && typeof open.close === "function") {
        open.close();
      }
    }
  });
})();
