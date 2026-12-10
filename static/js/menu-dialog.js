// A centred popup that holds a list of links, opened from a button.
//
// The category page's Category control is the first user: a list of parent
// categories opened from the filter strip. The links inside carry the filters
// already set, so a tap moves the page and the popup need not close itself.
//
// A native dialog brings the focus trap, Escape and a backdrop of its own; the
// page works without this file too, because the links are in the markup.

(function () {
  "use strict";

  function wire(dialog, openSelector, closeSelector) {
    if (!dialog) return;

    Array.prototype.forEach.call(
      document.querySelectorAll(openSelector),
      function (button) {
        button.addEventListener("click", function () {
          if (!dialog.open) dialog.showModal();
        });
      }
    );

    Array.prototype.forEach.call(
      dialog.querySelectorAll(closeSelector),
      function (button) {
        button.addEventListener("click", function () {
          dialog.close();
        });
      }
    );

    // A click on the backdrop lands on the dialog element itself.
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close();
    });
  }

  wire(
    document.getElementById("category-menu"),
    "[data-open-category-menu]",
    "[data-close-category-menu]"
  );
})();
