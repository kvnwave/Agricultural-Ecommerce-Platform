// The visible screen height, as a CSS variable (`--app-vh`).
//
// On iOS Safari the address bar and the bottom toolbar float over the page, and
// `100dvh` does not always shrink to make room for the bottom one: a composer
// placed at the layout bottom ends up behind it. `visualViewport.height` is the
// truth, so the body takes its minimum height from here, and a full-height page
// (`min-h-dvh` replaced by `--app-vh`) ends above the toolbar. The same number
// shrinks when the keyboard opens, so a pinned composer rides above it.
(function () {
  "use strict";

  var root = document.documentElement;
  var viewport = window.visualViewport;

  function fit() {
    var height = viewport ? viewport.height : window.innerHeight;
    if (height > 0) {
      root.style.setProperty("--app-vh", height + "px");
    }
  }

  fit();
  window.addEventListener("resize", fit);
  window.addEventListener("orientationchange", fit);
  if (viewport) {
    viewport.addEventListener("resize", fit);
    viewport.addEventListener("scroll", fit);
  }
})();
