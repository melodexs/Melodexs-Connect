(() => {
    const DISMISSED_KEY = "melodexs_pwa_install_dismissed";
    let installPrompt = null;
    let banner = null;
    const listeners = [];

    function isStandalone() {
        return window.matchMedia("(display-mode: standalone)").matches ||
            window.navigator.standalone === true;
    }

    function platform() {
        const ua = window.navigator.userAgent;
        if (/iPhone|iPad|iPod/.test(ua) ||
            (window.navigator.platform === "MacIntel" && window.navigator.maxTouchPoints > 1)) {
            return "ios";
        }
        if (/Android/i.test(ua)) return "android";
        return "desktop";
    }

    // Decides what install help to show for a given browser. Pure on purpose
    // (user agent in, advice out) so it can be tested with real user agents.
    //
    // Why this exists: iPhone has no install API at all, so no website can
    // install itself with one tap. The only route is Safari > Share > Add to
    // Home Screen. And only Safari can do it: Chrome on iPhone, and the browsers
    // inside WhatsApp, Instagram, Facebook or TikTok cannot add a web app.
    function installAdvice(ua, canPrompt) {
        ua = String(ua || "");
        const ios = /iPhone|iPad|iPod/.test(ua);
        const android = /Android/i.test(ua);
        const inApp = /FBAN|FBAV|FB_IAB|Instagram|WhatsApp|Line\/|Snapchat|TikTok|musical_ly|Twitter|LinkedInApp|Messenger|MicroMessenger|; wv\)/i.test(ua);
        const iosOtherBrowser = ios && /CriOS|FxiOS|EdgiOS|OPiOS|GSA\//.test(ua);
        if (ios) {
            if (inApp || iosOtherBrowser) {
                return { kind: "ios-wrong-browser", needsSafari: true, steps: [
                    "Tap Copy link below.",
                    "Open Safari (the blue compass icon).",
                    "Paste the link in the address bar and go.",
                    "Then tap the Share icon, choose Add to Home Screen, and tap Add."
                ] };
            }
            return { kind: "ios-safari", needsSafari: false, steps: [
                "Tap the Share icon (a square with an arrow) at the bottom of Safari. On iPad it is at the top right.",
                "Scroll down and tap Add to Home Screen.",
                "Tap Add at the top right. MELODEX now opens from your home screen."
            ] };
        }
        if (android) {
            if (canPrompt) return { kind: "android-prompt", needsSafari: false, steps: [] };
            if (inApp) {
                return { kind: "android-wrong-browser", needsSafari: false, steps: [
                    "Tap Copy link below.",
                    "Open Chrome and paste the link in the address bar.",
                    "Tap the menu (three dots) and choose Install app or Add to Home screen."
                ] };
            }
            return { kind: "android-menu", needsSafari: false, steps: [
                "Tap the menu (three dots) at the top right of Chrome.",
                "Tap Install app or Add to Home screen.",
                "Tap Install."
            ] };
        }
        return { kind: "desktop", needsSafari: false, steps: [
            "Click the install icon at the right of the address bar, or open the browser menu and choose Install MELODEX."
        ] };
    }

    function wasDismissed() {
        try {
            return window.localStorage.getItem(DISMISSED_KEY) === "true";
        } catch {
            return false;
        }
    }

    function dismissPermanently() {
        try {
            window.localStorage.setItem(DISMISSED_KEY, "true");
        } catch {
            // The current page still hides the banner when storage is unavailable.
        }
        hideBanner();
    }

    function hideBanner() {
        if (banner) {
            banner.remove();
            banner = null;
        }
    }

    function notifyListeners() {
        listeners.forEach(fn => {
            try { fn(!!installPrompt); } catch { /* listener errors never break install UX */ }
        });
    }

    // Explicit install entry points (profile card, dashboard tiles) call this.
    // Returns "prompted" | "unavailable" | "dismissed" | "accepted".
    async function promptInstall() {
        if (!installPrompt) return "unavailable";
        installPrompt.prompt();
        const choice = await installPrompt.userChoice;
        installPrompt = null;
        notifyListeners();
        hideBanner();
        return choice && choice.outcome === "accepted" ? "accepted" : "dismissed";
    }

    window.MELODEXS_INSTALL = {
        platform: platform,
        isStandalone: isStandalone,
        canPrompt: () => !!installPrompt,
        onAvailabilityChange: fn => { listeners.push(fn); fn(!!installPrompt); },
        promptInstall: promptInstall,
        // What to tell this browser to do; the same rules the floating banner uses.
        advice: () => installAdvice(window.navigator.userAgent, !!installPrompt),
        copyLink: copyLink
    };

    function copyLink(button) {
        // Copy the page being viewed (the install page keeps its own address), not
        // always the home page. Drop any ?query or #fragment so the link stays clean.
        const url = window.location.origin + window.location.pathname;
        const done = ok => { button.textContent = ok ? "Link copied" : "Copy it from the address bar"; };
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(url).then(() => done(true), () => done(false));
                return;
            }
        } catch { /* fall through to the manual hint */ }
        done(false);
    }

    function showBanner(appleFallback = false) {
        if (isStandalone() || wasDismissed() || banner) {
            return;
        }
        const advice = installAdvice(window.navigator.userAgent, !!installPrompt);

        banner = document.createElement("aside");
        banner.className = "melodexs-install-banner";
        banner.setAttribute("role", "region");
        banner.setAttribute("aria-label", "Install MELODEX");

        const message = document.createElement("p");
        message.textContent = advice.needsSafari
            ? "To install MELODEX, open this page in Safari."
            : "Install MELODEX on your phone for faster access.";
        banner.append(message);

        // Numbered steps, hidden until the customer asks for them.
        const steps = document.createElement("ol");
        steps.className = "melodexs-install-steps";
        steps.hidden = true;
        advice.steps.forEach(text => {
            const item = document.createElement("li");
            item.textContent = text;
            steps.append(item);
        });

        if (advice.kind === "android-prompt") {
            // Chrome offered the real prompt: one tap installs.
            const installButton = document.createElement("button");
            installButton.type = "button";
            installButton.textContent = "Install MELODEX";
            installButton.addEventListener("click", async () => {
                const outcome = await promptInstall();
                if (outcome === "dismissed") {
                    dismissPermanently();
                }
            });
            banner.append(installButton);
        } else if (advice.steps.length) {
            // No browser can install with one tap here (iPhone never can), so
            // the button shows the exact steps instead of looking tappable and
            // doing nothing.
            if (advice.needsSafari) {
                const copyButton = document.createElement("button");
                copyButton.type = "button";
                copyButton.textContent = "Copy link";
                copyButton.addEventListener("click", () => copyLink(copyButton));
                banner.append(copyButton);
            }
            const howButton = document.createElement("button");
            howButton.type = "button";
            howButton.className = advice.needsSafari ? "melodexs-install-secondary" : "";
            howButton.textContent = "Show me how";
            howButton.setAttribute("aria-expanded", "false");
            howButton.addEventListener("click", () => {
                steps.hidden = !steps.hidden;
                howButton.setAttribute("aria-expanded", String(!steps.hidden));
                howButton.textContent = steps.hidden ? "Show me how" : "Hide steps";
            });
            banner.append(howButton);
        }

        const dismissButton = document.createElement("button");
        dismissButton.type = "button";
        dismissButton.className = "melodexs-install-dismiss";
        dismissButton.textContent = "Not now";
        dismissButton.setAttribute("aria-label", "Dismiss install message");
        dismissButton.addEventListener("click", dismissPermanently);
        banner.append(dismissButton);
        banner.append(steps);
        document.body.append(banner);
    }

    const style = document.createElement("style");
    style.textContent = `
        .melodexs-install-banner {
            position: fixed;
            z-index: 10000;
            inset: auto 16px max(16px, env(safe-area-inset-bottom)) 16px;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 12px;
            padding: 16px;
            border: 1px solid #C7D1DD;
            border-radius: 14px;
            background: #fff;
            box-shadow: 0 8px 32px rgba(10, 35, 70, .2);
            color: #10243e;
            font: 500 14px/1.45 Arial, sans-serif;
        }
        .melodexs-install-banner p { flex: 1 1 220px; margin: 0; }
        .melodexs-install-banner .melodexs-install-help { flex-basis: 100%; color: #43566f; }
        .melodexs-install-banner button {
            border: 0;
            border-radius: 8px;
            padding: 10px 14px;
            background: #0251B0;
            color: #fff;
            font: 700 14px Arial, sans-serif;
            cursor: pointer;
        }
        .melodexs-install-banner .melodexs-install-secondary {
            background: #fff;
            color: #0251B0;
            box-shadow: inset 0 0 0 1.5px #0251B0;
        }
        .melodexs-install-banner .melodexs-install-steps {
            flex-basis: 100%;
            margin: 0;
            padding: 0 0 0 20px;
            color: #10243e;
        }
        .melodexs-install-banner .melodexs-install-steps li { margin: 6px 0; }
        .melodexs-install-banner .melodexs-install-dismiss {
            padding-inline: 8px;
            background: transparent;
            color: #43566f;
        }
    `;
    document.head.append(style);

    window.addEventListener("beforeinstallprompt", event => {
        event.preventDefault();
        installPrompt = event;
        notifyListeners();
        showBanner(false);
    });

    window.addEventListener("appinstalled", () => {
        hideBanner();
        installPrompt = null;
        notifyListeners();
    });

    if (platform() === "ios" && !isStandalone()) {
        showBanner(true);
    }

    if ("serviceWorker" in navigator && window.location.protocol.startsWith("http")) {
        window.addEventListener("load", () => {
            navigator.serviceWorker.register("/sw.js").catch(() => {});
        }, { once: true });
    }
})();
