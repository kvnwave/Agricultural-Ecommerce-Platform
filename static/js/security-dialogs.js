// Settings dialogs for Email, Username, and Password.
//
// Each row's link keeps its href to the full page, so a visitor without
// JavaScript still navigates there. With this file and htmx, the link loads the
// form into an empty <dialog> instead, and this script only adds behaviour:
//
// - the swapped-in fragment opens its dialog as a real modal (backdrop,
//   Escape, focus trap) and focus moves to its first field;
// - the × and Cancel buttons close it;
// - a click on the backdrop closes it;
// - `security-done` (sent by the view in HX-Trigger once the change is saved)
//   closes the dialog. `security-changed` (email actions) keeps it open so the
//   refreshed address list stays in view.
//
// The Security card refreshes itself through htmx (`hx-trigger` on the section),
// not from this file.

(function () {
  "use strict";

  var DIALOG_IDS = [
    "security-email",
    "security-username",
    "security-password",
    "security-google"
  ];

  function dialogs() {
    return DIALOG_IDS.map(function (id) {
      return document.getElementById(id);
    }).filter(Boolean);
  }

  function focusFirstField(dialog) {
    var field = dialog.querySelector("input, textarea, select");
    if (!field) {
      return;
    }
    window.requestAnimationFrame(function () {
      field.focus();
      if (typeof field.select === "function" && field.type !== "radio") {
        field.select();
      }
    });
  }

  function open(dialog) {
    if (dialog.open) {
      return;
    }
    dialog.showModal();
    focusFirstField(dialog);
  }

  function closeAll() {
    dialogs().forEach(function (dialog) {
      if (dialog.open) {
        dialog.close();
      }
    });
  }

  // The dialog's body is swapped in by htmx; open it once the content is there.
  document.addEventListener("htmx:afterSwap", function (event) {
    var target = (event.detail || {}).target;
    if (!target || typeof target.closest !== "function") {
      return;
    }
    var dialog = target.closest("dialog[id^='security-']");
    if (!dialog) {
      return;
    }
    if (dialog.open) {
      // Fresh errors or an updated address list: keep it open, but put the
      // caret back in the form the visitor just submitted.
      focusFirstField(dialog);
    } else {
      open(dialog);
    }
  });

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || typeof target.closest !== "function") {
      return;
    }

    var trigger = target.closest("[data-security-dialog]");
    if (trigger) {
      // htmx owns the request; this only opens the now-empty dialog so the
      // fragment has somewhere visible to land.
      var dialog = document.getElementById(trigger.getAttribute("data-security-dialog"));
      if (dialog && !dialog.open) {
        dialog.showModal();
      }
      return;
    }

    if (target.closest("[data-close-security-dialog]")) {
      event.preventDefault();
      var openDialog = target.closest("dialog");
      if (openDialog) {
        openDialog.close();
      }
    }
  });

  dialogs().forEach(function (dialog) {
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
  });

  // The view answers a saved change with HX-Trigger: security-done.
  document.body.addEventListener("security-done", closeAll);

  // A failed request leaves an empty dialog behind; the flash stack already
  // explains what happened, so close it instead of showing a blank panel.
  document.addEventListener("htmx:responseError", function (event) {
    var target = (event.detail || {}).target;
    if (target && typeof target.closest === "function" && target.closest("dialog")) {
      closeAll();
    }
  });
})();
