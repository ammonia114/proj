import {$, $$, api, enterAdmin, formObject, isAdminLogin, updateEmailLogin} from "./ui.js";

export function createEntry(root, {onConnect, onSuccess}) {
    const welcome = $(".entry-welcome", root);
    const auth = $(".entry-auth", root);
    const load = $(".entry-load", root);
    const globe = $(".entry-globe", root);
    const graphic = $("#entry-globe", root);
    const footer = $(".entry-bottom", root);
    const hint = $(".entry-drag-hint", root);
    const pause = $("[data-entry-pause]", root);
    const login = $("[data-entry-login]", root);
    const guest = $("[data-entry-guest]", root);
    const back = $("[data-entry-back]", root);
    const retry = $("[data-entry-retry]", root);
    const loading = $("[data-entry-loading]", root);
    const email = $("[data-entry-email]", root);
    const recover = $("[data-entry-recover]", root);
    const maintenanceNote = $("[data-entry-maintenance]", root);
    const send = $("[data-entry-send]", root);
    const emailStatus = $("[data-entry-email-status]", root);
    const choiceError = $("[data-entry-choice-error]", root);
    const authError = $("[data-entry-auth-error]", root);
    const methods = $$("[data-entry-method]", root);
    const flightProperties = ["--flight-x", "--flight-y", "--flight-width",
        "--flight-scale-from", "--flight-scale-to", "--flight-travel", "--flight-opacity"];
    const operationButtons = [login, guest, back, ...methods, ...$$("button", email), ...$$("button", recover)];
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    let inFlight = false;
    let emailEnabled = false;
    let adminEnabled = false;
    let maintenance = false;
    let globeVersion = 0;
    let globeControl;
    let hintTimer;

    function view(name, focus) {
        root.dataset.view = name;
        welcome.inert = name !== "choice";
        auth.inert = name !== "auth";
        load.inert = name !== "loading";
        footer.inert = name === "loading" || name === "exit";
        graphic.setAttribute("tabindex", name === "auth" || name === "choice" ? "0" : "-1");
        focus?.focus({preventScroll:true});
    }
    function method(name) {
        for (const button of methods) button.setAttribute("aria-pressed", String(button.dataset.entryMethod === name));
        email.hidden = name !== "email";
        recover.hidden = name !== "recover";
        authError.textContent = "";
    }
    function updateControls() {
        for (const button of operationButtons) button.disabled = inFlight;
        guest.disabled = inFlight || maintenance;
        $('[data-entry-method="recover"]',root).disabled = inFlight || maintenance;
        send.disabled = inFlight || !emailEnabled;
        updateEmailLogin(email, {emailEnabled, adminEnabled, busy:inFlight, maintenance});
        for (const control of [email.elements.email, email.elements.code, email.elements.password, recover.elements.code]) {
            control.readOnly = inFlight;
        }
    }
    async function perform(section, feedback, task) {
        if (inFlight) return;
        inFlight = true;
        feedback.textContent = "";
        updateControls();
        section.setAttribute("aria-busy", "true");
        try { await task(); }
        catch (error) { feedback.textContent = error.message || "操作未完成，请重试。"; }
        finally {
            section.removeAttribute("aria-busy");
            inFlight = false;
            updateControls();
        }
    }
    // The drag hint fades once the visitor has tried the globe, moved on, or after a few seconds.
    function retireHint() {
        clearTimeout(hintTimer);
        hint.classList.add("is-done");
    }
    function openAuth() {
        root.dataset.board = "";
        retireHint();
        method("email");
        view("auth", $("#entry-auth-title", root));
    }
    function stopVisual() {
        ++globeVersion;
        globeControl?.stop();
        globeControl = undefined;
    }
    async function startVisual() {
        stopVisual();
        const version = globeVersion;
        try {
            const {mountEntryGlobe} = await import("./entry-globe.js");
            if (version === globeVersion) {
                globeControl = mountEntryGlobe(graphic, {
                    reducedMotion:motion.matches,
                    isPaused:() => root.hasAttribute("data-paused"),
                });
                root.dataset.ready = "";
            }
        } catch (error) {
            console.error("入口地球加载失败", error);
        }
    }

    login.addEventListener("click", openAuth);
    back.addEventListener("click", () => {
        choiceError.textContent = "";
        delete root.dataset.board;
        view("choice", login);
    });
    retry.addEventListener("click", onConnect);
    pause.addEventListener("click", () => {
        const paused = root.toggleAttribute("data-paused");
        pause.textContent = paused ? "继续动画" : "暂停动画";
        if (!paused) globeControl?.wake();
    });
    graphic.addEventListener("pointerdown", retireHint);
    graphic.addEventListener("keydown", event => {
        if (["ArrowLeft", "ArrowRight", "Home"].includes(event.key)) retireHint();
    });
    for (const button of methods) button.addEventListener("click", () => method(button.dataset.entryMethod));
    email.elements.email.addEventListener("input", () => {
        if (!isAdminLogin(email.elements.email.value)) email.elements.password.value = "";
        updateControls();
    });
    guest.addEventListener("click", () => {
        root.dataset.board = "";
        perform(welcome, choiceError, async () => {
            const result = await api("/visitor", {method:"POST", data:{}});
            await onSuccess(result);
        });
    });
    send.addEventListener("click", () => {
        if (!email.elements.email.reportValidity()) return;
        emailStatus.textContent = "";
        perform(auth, authError, async () => {
            await api("/email/send", {method:"POST", data:{email:email.elements.email.value, purpose:"login"}});
            emailStatus.textContent = "验证码已发送，请查收邮件。";
        }).then(() => {
            if (emailStatus.textContent && root.dataset.view === "auth") email.elements.code.focus();
        });
    });
    email.addEventListener("submit", event => {
        event.preventDefault();
        const data = formObject(email);
        if (isAdminLogin(data.email)) {
            if (adminEnabled) perform(auth, authError, () => enterAdmin(data.password));
            return;
        }
        if (!emailEnabled) return;
        perform(auth, authError, async () => {
            const result = await api("/email/verify", {method:"POST", data:{...data, purpose:"login"}});
            await onSuccess(result, "邮箱登录成功");
        });
    });
    recover.addEventListener("submit", event => {
        event.preventDefault();
        const data = formObject(recover);
        perform(auth, authError, async () => {
            const result = await api("/recover", {method:"POST", data});
            await onSuccess(result, "账号已恢复");
        });
    });
    motion.addEventListener("change", () => {
        if (["choice", "auth"].includes(root.dataset.view)) startVisual();
    });

    return {
        loading() {
            stopVisual();
            root.hidden = false;
            root.scrollTop = 0;
            delete root.dataset.board;
            delete root.dataset.ready;
            retry.hidden = true;
            loading.textContent = "正在打开站点…";
            view("loading");
        },
        failed(error) {
            loading.textContent = error.message || "暂时无法连接到站点。";
            retry.hidden = false;
            retry.focus();
        },
        offer({emailAvailable, adminAvailable, paused, directLogin, focus}) {
            emailEnabled = emailAvailable;
            adminEnabled = adminAvailable;
            maintenance = paused;
            maintenanceNote.hidden = !maintenance;
            email.reset();
            recover.reset();
            updateControls();
            emailStatus.textContent = "";
            choiceError.textContent = "";
            authError.textContent = "";
            hint.classList.remove("is-done");
            clearTimeout(hintTimer);
            hintTimer = setTimeout(retireHint, 8000);
            view("choice", focus ? $("#entry-title", root) : undefined);
            if (directLogin) openAuth();
            startVisual();
        },
        async exit() {
            const bounds = graphic.getBoundingClientRect();
            const animate = !motion.matches && root.hasAttribute("data-ready") && bounds.width > 0;
            if (animate) {
                const viewport = root.clientWidth;
                const width = Math.max(1, Math.round(bounds.width * 1.5));
                const end = Math.max(bounds.width * 4.8, 2.1 * viewport * 680 / 456);
                const flight = [
                    `${bounds.x + bounds.width / 2}px`, `${bounds.y + bounds.height / 2}px`, `${width}px`,
                    bounds.width / width, end / width, `${1.55 * viewport}px`, getComputedStyle(graphic).opacity,
                ];
                flightProperties.forEach((property, index) => globe.style.setProperty(property, flight[index]));
            }
            stopVisual();
            root.dataset.from = root.dataset.view;
            view("exit", root);
            if (animate) {
                const flight = globe.getAnimations().find(animation => animation.animationName === "entry-flight");
                if (flight) await flight.finished.catch(() => {});
            }
        },
        hide() {
            root.hidden = true;
            clearTimeout(hintTimer);
            delete root.dataset.from;
            for (const property of flightProperties) globe.style.removeProperty(property);
            stopVisual();
            graphic.replaceChildren();
        },
    };
}
