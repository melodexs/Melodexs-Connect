/* MELODEX install page (the page the QR code opens).

   Shows exactly one card for the device in front of it:
     installed already  -> confirmation
     Android            -> one-tap install when Chrome offers it, else steps
     iPhone / iPad      -> Safari steps, or "open in Safari" from other browsers
     anything else      -> a QR code to scan with a phone
   The decisions come from pwa.js (MELODEXS_INSTALL), the same rules as the
   floating banner and the welcome page button. */
(function () {
    "use strict";

    function show(id) {
        var el = document.getElementById(id);
        if (el) el.classList.remove("hidden");
        return el;
    }
    function fill(list, steps) {
        list.textContent = "";
        steps.forEach(function (text) {
            var li = document.createElement("li");
            li.textContent = text;
            list.appendChild(li);
        });
    }

    function setup() {
        var installer = window.MELODEXS_INSTALL;
        if (!installer) { show("instDesktop"); return; }

        if (installer.isStandalone()) { show("instDone"); return; }

        var platform = installer.platform();

        if (platform === "ios") {
            var advice = installer.advice();
            show("instIos");
            fill(document.getElementById("instIosSteps"), advice.steps);
            if (advice.needsSafari) {
                document.getElementById("instIosTitle").textContent = "Open this page in Safari first";
                document.getElementById("instIosLead").textContent =
                    "This browser can't add MELODEX to your home screen. Only Safari can:";
                var copy = document.getElementById("instIosCopy");
                copy.classList.remove("hidden");
                copy.addEventListener("click", function () { installer.copyLink(copy); });
            }
            return;
        }

        if (platform === "android") {
            show("instAndroid");
            var button = document.getElementById("instButton");
            var steps = document.getElementById("instSteps");
            var lead = document.getElementById("instAndroidLead");
            var copyBtn = document.getElementById("instCopy");
            copyBtn.addEventListener("click", function () { installer.copyLink(copyBtn); });

            function showSteps() {
                var a = installer.advice();
                fill(steps, a.steps);
                steps.classList.toggle("hidden", !a.steps.length);
                copyBtn.classList.toggle("hidden", !a.steps.some(function (t) { return /Copy link/.test(t); }));
            }
            button.addEventListener("click", function () {
                if (installer.canPrompt()) {
                    installer.promptInstall().then(function (outcome) {
                        if (outcome === "accepted") {
                            button.textContent = "Installed. Open it from your home screen";
                            button.disabled = true;
                            steps.classList.add("hidden");
                            copyBtn.classList.add("hidden");
                        } else if (outcome === "dismissed") {
                            lead.textContent = "No problem. You can also install from the browser menu:";
                            showSteps();
                        }
                    });
                    return;
                }
                // Chrome has not offered the one-tap prompt (yet): show how instead of a dead button.
                lead.textContent = "Follow these steps:";
                showSteps();
            });
            return;
        }

        show("instDesktop");
    }

    // pwa.js is deferred, so MELODEXS_INSTALL only exists once the DOM is ready.
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setup);
    } else {
        setup();
    }
})();
