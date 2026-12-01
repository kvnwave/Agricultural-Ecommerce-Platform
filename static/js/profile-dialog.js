// Edit-profile modal. The profile form is rendered once, in
// `templates/accounts/accounts.html`, and this script only adds behaviour:
//
// - the Settings tab renders the dialog open and in the page flow, so the form
//   works without JavaScript; here that open dialog is upgraded to a real
//   modal (backdrop, Escape, focus trap) and its in-flow class is removed;
// - every `[data-open-edit-profile]` button opens the same dialog;
// - every `[data-close-edit-profile]` link closes it. Those links point at a
//   query string, so without this file they still leave the form.
//
// Without this file the Settings tab shows the same form below the panel.

(function () {
  "use strict";

  var dialog = document.getElementById("edit-profile");
  if (!dialog || typeof dialog.showModal !== "function") {
    return;
  }

  // `showModal()` runs its own focusing steps (the first focusable element is
  // the Close link), so move focus to the first field on the next frame.
  function focusFirstField() {
    var field = dialog.querySelector("input, select, textarea");
    if (field) {
      window.requestAnimationFrame(function () {
        field.focus();
      });
    }
  }

  function open() {
    if (dialog.open) {
      return;
    }
    dialog.showModal();
    focusFirstField();
  }

  // A form with errors is rendered on the Settings tab, which opens the dialog
  // server-side so the errors are visible; make it modal and keep it open.
  if (dialog.open) {
    dialog.classList.remove("profile-dialog--static");
    dialog.close();
    dialog.showModal();
    focusFirstField();
  }

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || typeof target.closest !== "function") {
      return;
    }

    if (target.closest("[data-open-edit-profile]")) {
      event.preventDefault();
      open();
      return;
    }

    if (target.closest("[data-close-edit-profile]")) {
      event.preventDefault();
      dialog.close();
    }
  });

  // A click on the backdrop is dispatched to the dialog element itself; the
  // panel inside it covers the dialog's own box.
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) {
      dialog.close();
    }
  });
})();
