// The listing card's More options menu.
//
// <details> opens the menu without this file. This only closes an open menu on
// Escape or a click outside it (a disclosure, not a modal) and copies a
// listing's link from the menu's Copy link item.

(function () {
  "use strict";

  var OPEN_MENUS = "details.card-menu[open]";

  function closeMenu(menu) {
    menu.open = false;
  }

  function copyLink(button) {
    var path = button.getAttribute("data-copy-link");
    if (!path || !navigator.clipboard) {
      return;
    }
    var url = new URL(path, window.location.origin).href;
    var label = button.querySelector("[data-copy-label]");
    navigator.clipboard.writeText(url).then(
      function () {
        if (!label) {
          return;
        }
        var original = label.textContent;
        label.textContent = "Copied";
        window.setTimeout(function () {
          label.textContent = original;
        }, 2000);
      },
      function () {
        // Denied clipboard permission: leave the label alone.
      }
    );
  }

  document.addEventListener("click", function (event) {
    Array.prototype.forEach.call(
      document.querySelectorAll(OPEN_MENUS),
      function (menu) {
        if (!menu.contains(event.target)) {
          closeMenu(menu);
        }
      }
    );

    var target = event.target;
    if (!target || typeof target.closest !== "function") {
      return;
    }
    var copy = target.closest("[data-copy-link]");
    if (copy) {
      copyLink(copy);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") {
      return;
    }
    Array.prototype.forEach.call(
      document.querySelectorAll(OPEN_MENUS),
      closeMenu
    );
  });
})();
