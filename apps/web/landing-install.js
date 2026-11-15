/* MELODEX welcome page: the "Install the app on Android" button.

   Android Chrome can install a web app with one tap, but only after it fires
   its own install event, which can take a while or never happen. So the button
   is always there for Android visitors: one tap opens the real install prompt
   when Chrome has offered it, and otherwise it shows the menu steps instead of
   being disabled. iPhone has no install API, so it never shows here (the
   floating banner explains the Safari steps). Decisions come from pwa.js. */
(function () {
    "use strict";

    function setup() {
        var installer = window.MELODEXS_INSTALL;
        var box = document.getElementById("landingInstall");
        var button = document.getElementById("landingInstallButton");
        var list = document.getElementById("landingInstallSteps");
        var copy = document.getElementById("landingInstallCopy");
        if (!installer || !box || !button || !list) return;
        if (installer.isStandalone() || installer.platform() !== "android") return;

        box.classList.remove("hidden");

        function showSteps() {
            var advice = installer.advice();
            list.textContent = "";
            advice.steps.forEach(function (text) {
                var li = document.createElement("li");
                li.textContent = text;
                list.appendChild(li);
            });
            list.classList.toggle("hidden", !advice.steps.length);
            // In a browser that cannot install, the first step is "Copy link":
            // give the visitor a real button for it, right here.
            if (copy) {
                copy.classList.toggle("hidden", !advice.steps.some(function (t) { return /Copy link/.test(t); }));
            }
        }

        if (copy) {
            copy.addEventListener("click", function () { installer.copyLink(copy); });
        }

        button.addEventListener("click", function () {
            if (installer.canPrompt()) {
                installer.promptInstall().then(function (outcome) {
                    if (outcome === "accepted") {
                        button.textContent = "Installed. Open it from your home screen";
                        button.disabled = true;
                        list.classList.add("hidden");
                        if (copy) copy.classList.add("hidden");
                    } else if (outcome === "dismissed") {
                        showSteps();
                    }
                });
                return;
            }
            // Chrome has not offered the one-tap prompt (yet): show how instead.
            if (list.classList.contains("hidden")) {
                showSteps();
            } else {
                list.classList.add("hidden");
                if (copy) copy.classList.add("hidden");
            }
        });
    }

    // pwa.js is deferred, so MELODEXS_INSTALL exists only once the DOM is ready.
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setup);
    } else {
        setup();
    }
})();
