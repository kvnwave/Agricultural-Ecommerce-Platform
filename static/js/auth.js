// Shared behaviour for the signed-out auth pages.

(function () {
  "use strict";

  // Keep the floating label and the format hint in sync with the control.
  document.querySelectorAll(".auth-field").forEach(function (field) {
    var control = field.querySelector(".auth-input");
    if (!control) {
      return;
    }

    var sync = function () {
      field.classList.toggle("is-filled", control.value.trim() !== "");
    };

    control.addEventListener("input", sync);
    control.addEventListener("change", sync);
    sync();
  });

  // Show or hide a password without losing the field's styling.
  document.querySelectorAll("[data-password-toggle]").forEach(function (button) {
    var input = document.getElementById(button.dataset.passwordToggle);
    if (!input) {
      return;
    }

    button.addEventListener("click", function () {
      var showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.setAttribute("aria-pressed", String(!showing));
      button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      input.focus();
    });
  });

  // Carry the chosen account type into the Google signup handshake.
  var googleSignup = document.querySelector("[data-google-signup-link]");
  var roleSelect = document.querySelector("select.auth-select");
  if (googleSignup && roleSelect) {
    var updateGoogleLink = function () {
      var role = roleSelect.value || "buyer";
      googleSignup.href = googleSignup.dataset.baseUrl.replace(
        /\/buyer\/?$/,
        "/" + role + "/"
      );
    };

    roleSelect.addEventListener("change", updateGoogleLink);
    updateGoogleLink();
  }
})();
