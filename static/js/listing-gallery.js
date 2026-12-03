/*
  Listing photo strip.

  The track already moves on its own: a swipe, the arrow keys once it has
  focus, and the thumbnail anchors, which work because `#photo-N` scrolls the
  nearest scroll container. This script only adds what CSS cannot: reveal the
  arrows, keep a "2 / 5" counter, ring the current thumbnail, and point the
  full-size link at the photo on screen.
*/
(function () {
  "use strict";

  var REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setupGallery(section) {
    var track = section.querySelector("[data-gallery-track]");
    if (!track) return;

    var slides = Array.prototype.slice.call(
      track.querySelectorAll("[data-gallery-slide]")
    );
    // A single photo needs none of this, and neither does the empty state.
    if (slides.length < 2) return;

    var counter = section.querySelector("[data-gallery-counter]");
    var fullLink = section.querySelector("[data-gallery-full]");
    var previous = section.querySelector("[data-gallery-prev]");
    var next = section.querySelector("[data-gallery-next]");
    var thumbs = Array.prototype.slice.call(
      section.querySelectorAll("[data-gallery-jump]")
    );

    var current = -1;

    function frameWidth() {
      return track.clientWidth || 1;
    }

    function show(index) {
      var last = slides.length - 1;
      index = Math.max(0, Math.min(last, index));
      if (index === current) return;
      current = index;

      if (counter) {
        counter.textContent = index + 1 + " / " + slides.length;
      }
      if (fullLink) {
        var image = slides[index].querySelector("img");
        if (image) fullLink.href = image.currentSrc || image.src;
      }
      thumbs.forEach(function (thumb, position) {
        if (position === index) {
          thumb.setAttribute("aria-current", "true");
        } else {
          thumb.removeAttribute("aria-current");
        }
      });
      if (previous) previous.disabled = index === 0;
      if (next) next.disabled = index === last;
    }

    function readPosition() {
      show(Math.round(track.scrollLeft / frameWidth()));
    }

    function goTo(index) {
      track.scrollTo({
        left: index * frameWidth(),
        behavior: REDUCED_MOTION.matches ? "auto" : "smooth",
      });
    }

    // `show()` returns immediately when the photo has not changed, so reading
    // the position on every scroll event is cheap; a scroll event already
    // arrives at most once per frame, and a queued animation frame would leave
    // the counter stale in a background tab.
    track.addEventListener("scroll", readPosition, { passive: true });

    if (previous) {
      previous.hidden = false;
      previous.addEventListener("click", function () {
        goTo(current - 1);
      });
    }

    if (next) {
      next.hidden = false;
      next.addEventListener("click", function () {
        goTo(current + 1);
      });
    }

    // The anchor is the no-JavaScript behaviour; with the script the photo
    // slides in instead of the page jumping to the fragment.
    thumbs.forEach(function (thumb, index) {
      thumb.addEventListener("click", function (event) {
        event.preventDefault();
        goTo(index);
      });
    });

    show(0);
  }

  document.querySelectorAll("[data-gallery]").forEach(setupGallery);
})();
