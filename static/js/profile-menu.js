// The account menu behind the header avatar.
//
// A disclosure, not a modal: the card hangs below the icon, the page behind
// stays usable, and a click anywhere else or Escape closes it. Focus moves to
// the first item on open and returns to the avatar on Escape. Without the
// script the button does nothing; the page keeps its other links.

(function () {
  "use strict";

  var trigger = document.querySelector("[data-profile-menu-open]");
  var menu = document.getElementById("profile-menu");

  if (!trigger || !menu) {
    return;
  }

  function close() {
    if (menu.hidden) return;
    menu.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  }

  function open() {
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    var first = menu.querySelector("a, button");
    if (first) first.focus();
  }

  trigger.addEventListener("click", function (event) {
    event.stopPropagation();
    if (menu.hidden) {
      open();
    } else {
      close();
    }
  });

  // A click on the page, or on another header link, closes the card.
  document.addEventListener("click", function (event) {
    if (!menu.hidden && !menu.contains(event.target)) {
      close();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !menu.hidden) {
      close();
      trigger.focus();
    }
  });
})();
