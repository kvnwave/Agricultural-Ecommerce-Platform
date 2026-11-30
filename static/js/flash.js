// Notification enhancement. The messages themselves are rendered by
// `templates/partials/flash.html`; this script only adds behaviour:
//
// - the `js` class that reveals the dismiss buttons (hidden otherwise, so a
//   no-JavaScript visitor never sees a button that does nothing);
// - dismissal, and auto-hide after 3s for every level;
// - popups for htmx responses, appended to the same stack with the same
//   classes, roles, labels and sprite icons the server uses.
//
// Every level auto-hides, so a message never lingers over the page. Without
// this file every message is still visible in the same top-center slot, it
// just cannot be dismissed early.

(function () {
  "use strict";

  var AUTO_DISMISS_MS = 3000;
  var LEVELS = ["success", "error", "warning", "info"];
  var LABELS = {
    success: "Success",
    error: "Error",
    warning: "Warning",
    info: "Information"
  };
  var SVG_NS = "http://www.w3.org/2000/svg";

  document.documentElement.classList.add("js");

  function stack() {
    var existing = document.getElementById("flash-stack");
    if (existing) {
      return existing;
    }
    var created = document.createElement("div");
    created.id = "flash-stack";
    created.className = "flash-stack";
    document.body.appendChild(created);
    return created;
  }

  function icon(name) {
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("focusable", "false");
    var use = document.createElementNS(SVG_NS, "use");
    use.setAttribute("href", "#flash-icon-" + name);
    svg.appendChild(use);
    return svg;
  }

  function dismiss(item) {
    if (!item || item.classList.contains("is-leaving")) {
      return;
    }
    item.classList.add("is-leaving");
    var remove = function () {
      if (item.parentNode) {
        item.parentNode.removeChild(item);
      }
    };
    item.addEventListener("animationend", remove, { once: true });
    window.setTimeout(remove, 400);
  }

  // Every message closes itself; the close button is for closing it sooner.
  function schedule(item) {
    window.setTimeout(function () {
      dismiss(item);
    }, AUTO_DISMISS_MS);
  }

  // Mirrors the item markup in partials/flash.html.
  function addFlash(text, level) {
    level = LEVELS.indexOf(level) === -1 ? "info" : level;

    var item = document.createElement("div");
    item.className = "flash flash--" + level;
    item.setAttribute(
      "role",
      level === "error" || level === "warning" ? "alert" : "status"
    );
    item.setAttribute("data-flash", "");
    item.setAttribute("data-flash-level", level);

    var iconWrap = document.createElement("span");
    iconWrap.className = "flash-icon";
    iconWrap.setAttribute("aria-hidden", "true");
    iconWrap.appendChild(icon(level));

    var body = document.createElement("p");
    var label = document.createElement("span");
    label.className = "sr-only";
    label.textContent = LABELS[level] + ": ";
    body.appendChild(label);
    body.appendChild(document.createTextNode(text));

    var button = document.createElement("button");
    button.type = "button";
    button.className = "flash-dismiss";
    button.setAttribute("data-flash-dismiss", "");
    button.setAttribute("aria-label", "Dismiss");
    button.appendChild(icon("close"));

    item.appendChild(iconWrap);
    item.appendChild(body);
    item.appendChild(button);
    stack().appendChild(item);
    schedule(item);
    return item;
  }

  Array.prototype.forEach.call(
    document.querySelectorAll("[data-flash]"),
    function (item) {
      schedule(item);
    }
  );

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || typeof target.closest !== "function") {
      return;
    }
    var button = target.closest("[data-flash-dismiss]");
    if (!button) {
      return;
    }
    var item = button.closest("[data-flash]");
    if (item) {
      dismiss(item);
    }
  });

  // Seconds the server asked the client to wait, from an integer or an
  // HTTP-date `Retry-After`. Zero when absent or already past.
  function retryAfter(xhr) {
    if (!xhr || typeof xhr.getResponseHeader !== "function") {
      return 0;
    }
    var raw = xhr.getResponseHeader("Retry-After");
    if (!raw) {
      return 0;
    }
    var seconds = parseInt(raw, 10);
    if (!isNaN(seconds) && seconds > 0) {
      return seconds;
    }
    var when = Date.parse(raw);
    if (!isNaN(when)) {
      var delta = Math.ceil((when - Date.now()) / 1000);
      return delta > 0 ? delta : 0;
    }
    return 0;
  }

  function flashedFrom(xhr) {

    return Boolean(
      xhr &&
        typeof xhr.getResponseHeader === "function" &&
        xhr.getResponseHeader("X-Flash-Message")
    );
  }

  // A view that answers with htmx can attach the message to the response
  // instead of storing it for a page it never renders.
  document.addEventListener("htmx:afterRequest", function (event) {
    var xhr = (event.detail || {}).xhr;
    if (!flashedFrom(xhr)) {
      return;
    }
    addFlash(
      xhr.getResponseHeader("X-Flash-Message"),
      (xhr.getResponseHeader("X-Flash-Level") || "info").toLowerCase()
    );
  });

  // htmx does not swap a 4xx/5xx response, so without this the page would show
  // nothing when a save is throttled or refused.
  document.addEventListener("htmx:responseError", function (event) {
    var xhr = (event.detail || {}).xhr;
    if (flashedFrom(xhr)) {
      return;
    }
    if (xhr && xhr.status === 429) {
      var wait = retryAfter(xhr);
      addFlash(
        "Too many requests. Please slow down and try again." +
          (wait
            ? " Try again in " + wait + (wait === 1 ? " second." : " seconds.")
            : ""),
        "warning"
      );
      return;
    }
    addFlash("That did not go through. Please try again.", "error");
  });

  document.addEventListener("htmx:sendError", function () {
    addFlash("That did not go through. Please try again.", "error");
  });

  // The red stroke comes from the wrapper's `.field-error` class; this only
  // tells assistive technology the control is invalid.
  Array.prototype.forEach.call(
    document.querySelectorAll(".field-error"),
    function (wrapper) {
      var control = wrapper.querySelector("input, select, textarea");
      if (control && !control.hasAttribute("aria-invalid")) {
        control.setAttribute("aria-invalid", "true");
      }
    }
  );
})();
