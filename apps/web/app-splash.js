/* MELODEX in-app launch splash.

   Shown only inside the Android app (its browser identity carries "MELODEXApp"), never in a
   normal browser. It plays the glass logo reveal, then fades away once the page has loaded.
   It cannot trap anyone: there is a hard time limit, a tap dismisses it, and any error
   removes it. It is shown once per app launch, not on every page change. */
(function () {
    "use strict";

    var MIN_MS = 1400;     // let the reveal finish
    var MAX_MS = 4500;     // never keep anyone waiting longer than this
    var FADE_MS = 500;
    var SEEN_KEY = "melodex_splash_seen";

    // True only for the Android app. The site is loaded remotely, so the app marks itself in its user agent.
    function insideApp() {
        return /\bMELODEXApp\b/.test(window.navigator.userAgent || "");
    }

    // One splash per app launch: sessionStorage is cleared when the app is closed, but survives page changes.
    function alreadyShown() {
        try { return window.sessionStorage.getItem(SEEN_KEY) === "1"; } catch (e) { return false; }
    }
    function markShown() {
        try { window.sessionStorage.setItem(SEEN_KEY, "1"); } catch (e) { /* storage may be blocked; harmless */ }
    }

    if (!insideApp() || alreadyShown()) return;

    var started = Date.now();
    var splash = document.createElement("div");
    splash.className = "mlx-splash";
    splash.setAttribute("role", "presentation");
    splash.setAttribute("aria-hidden", "true");
    splash.innerHTML = '<div class="mlx-splash-inner"><div class="mlx-splash-mark">M</div><div class="mlx-splash-name">MELODEX</div></div>';

    var gone = false;
    function dismiss() {
        if (gone) return;
        gone = true;
        markShown();
        splash.classList.add("mlx-splash-out");
        window.setTimeout(function () {
            if (splash.parentNode) splash.parentNode.removeChild(splash);
        }, FADE_MS + 50);
    }
    function dismissWhenReady() {
        var wait = Math.max(0, MIN_MS - (Date.now() - started));
        window.setTimeout(dismiss, wait);
    }

    try {
        // The script is deferred, so the body exists; fall back to the root if not.
        (document.body || document.documentElement).appendChild(splash);
        splash.addEventListener("click", dismiss);
        window.setTimeout(dismiss, MAX_MS);                         // hard limit
        window.addEventListener("error", dismiss);                  // never trap the user on a script error
        if (document.readyState === "complete") {
            dismissWhenReady();
        } else {
            window.addEventListener("load", dismissWhenReady, { once: true });
        }
    } catch (e) {
        dismiss();
    }
})();
