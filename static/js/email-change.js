// Email-change resend countdown.
//
// The server renders the resend button disabled with
// `data-resend-countdown="<seconds>"`, and enforces the same 60-second cooldown
// itself. This file only ticks the label down and re-enables the button once
// the cooldown is over. Without JavaScript the button stays disabled until the
// fragment is fetched again, which matches the server's rule.

(function () {
  "use strict";

  function start(root) {
    var buttons = (root || document).querySelectorAll("[data-resend-countdown]");
    Array.prototype.forEach.call(buttons, function (button) {
      if (button.dataset.counting === "1") {
        return;
      }
      var left = parseInt(button.getAttribute("data-resend-countdown"), 10);
      if (!left || left < 1) {
        return;
      }
      button.dataset.counting = "1";
      button.disabled = true;
      var label = button.querySelector("[data-countdown-label]") || button;
      var timer = window.setInterval(function () {
        left -= 1;
        if (left > 0) {
          label.textContent = "Send a new code in " + left + "s";
          return;
        }
        window.clearInterval(timer);
        button.disabled = false;
        button.dataset.counting = "";
        button.removeAttribute("data-resend-countdown");
        label.textContent = "Send a new code";
      }, 1000);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      start(document);
    });
  } else {
    start(document);
  }

  // The step is swapped into the dialog, so count again after each swap.
  document.addEventListener("htmx:afterSwap", function (event) {
    start((event.detail || {}).target || document);
  });
})();
