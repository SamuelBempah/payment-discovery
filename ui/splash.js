// Plays the logo intro, then zooms through it into the app. Click or any key skips it.
(function () {
  var splash = document.getElementById("splash");
  if (!splash) return;
  var started = Date.now();
  var MIN_MS = 2000; // let the animation finish before leaving
  var gone = false;
  function remove() {
    if (splash.parentNode) splash.parentNode.removeChild(splash);
  }
  function leave() {
    if (gone) return;
    gone = true;
    splash.classList.add("leaving");
    document.body.classList.remove("splashing");
    splash.addEventListener("animationend", function (e) {
      if (e.target === splash) remove();
    });
    setTimeout(remove, 1200); // safety net
  }
  function later() {
    var wait = Math.max(0, MIN_MS - (Date.now() - started));
    setTimeout(leave, wait);
  }
  if (document.readyState === "complete") later();
  else window.addEventListener("load", later);
  splash.addEventListener("click", leave);
  window.addEventListener("keydown", leave, { once: true });
})();
