import {$, $$, animateView, api, closeModal, ctx, empty, enterAdmin, escape as e, fmt, formObject, handleButton, heading,
    isAdminLogin, main, modal, recoveryNotice, route, saveProfile, submit, toast, updateEmailLogin} from "./ui.js";
import {claimsPage, detailPage, listPage, publishPage, savedPage} from "./items-ui.js";
import {inbox, openMentions, privatePage, publicPage, refreshNotices} from "./messages-ui.js";
import {openMap} from "./map-ui.js";
import {createEntry} from "./entry.js";

let revision = 0;
let activation = 0;
let connecting = false;
let polling = false;
let ready = false;
let entranceDelay = 0;
const site = $$(".skip-link, .masthead, #main, .footer, #mention-widget");
const entrance = createEntry($("#entry"), {onConnect:() => connect(true), onSuccess:enterSite});

function showAccount(account) {
    ctx.account = account;
    $("#identity").textContent = account ? String(account.number) : "账号";
    $("#account-toggle").setAttribute("aria-label", account ? `账号 #${account.number}` : "账号菜单");
    $("#mention-widget").hidden = true;
    $("#private-unread").hidden = true;
    const url = new URL(location.href);
    if (account && url.searchParams.has("login")) {
        url.searchParams.delete("login");
        history.replaceState(null, "", url);
    }
}
function accountSuccess(result, message) {
    closeModal();
    showAccount(result.account);
    route("profile");
    toast(message);
    if (result.recovery) recoveryNotice(result.recovery);
    refreshNotices().catch(() => {});
}
function emailDialog(mode, initialEmail = "") {
    const bind = mode === "bind";
    if (bind && !ctx.email_enabled) { toast("服务器尚未配置邮件发送。", true); return; }
    const panel = modal(bind ? "绑定邮箱" : "邮箱登录", `<form class="stack">
      <label>邮箱地址<input type="${bind ? "email" : "text"}" name="email" value="${e(initialEmail)}" maxlength="254" inputmode="email" autocomplete="${bind ? "email" : "username"}" required></label>
      <div class="inline-controls" data-login-otp><label>六位验证码<input name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" required></label>
        <button type="button" class="button" id="send-code">发送验证码</button></div>
      ${bind ? "" : '<label data-login-password hidden>密码<input type="password" name="password" maxlength="500" autocomplete="current-password" required disabled></label><p class="muted" data-login-note hidden></p>'}
      <div class="form-error" role="alert"></div><button type="submit" class="button primary">${bind ? "验证并绑定" : "登录"}</button></form>`);
    const form = $("form",panel);
    if (!bind) {
        const update = () => {
            if (!isAdminLogin(form.elements.email.value)) form.elements.password.value = "";
            updateEmailLogin(form, {emailEnabled:ctx.email_enabled, adminEnabled:ctx.admin_enabled});
        };
        form.elements.email.addEventListener("input",update);
        update();
    }
    handleButton($("#send-code",panel), async () => {
        if (!form.elements.email.reportValidity()) return;
        await api("/email/send",{method:"POST",data:{email:form.elements.email.value,purpose:mode}});
        toast("验证码已发出");
    });
    submit(form, async () => {
        const data = formObject(form);
        if (!bind && isAdminLogin(data.email)) { await enterAdmin(data.password); return; }
        const result = await api("/email/verify",{method:"POST", data:{...data,purpose:mode}});
        if (result.switch_to) {
            const switchBox = modal("邮箱已绑定其他编号", `<p>该邮箱对应 #${result.switch_to}。切换后，两份账号的历史记录会各自保留。</p>
                <div class="actions"><button type="button" class="button primary" id="account-switch">切换到 #${result.switch_to}</button><button type="button" class="button" id="account-stay">留在当前账号</button></div>`);
            $("#account-stay",switchBox).onclick = closeModal;
            handleButton($("#account-switch",switchBox), async () => accountSuccess(
                await api("/email/switch",{method:"POST",data:{}}), "已切换账号"));
        } else accountSuccess(result,bind ? "邮箱绑定成功" : "邮箱登录成功");
    });
}
function recoverDialog() {
    const panel = modal("使用恢复码登录", `<form class="stack"><label>恢复码<input name="code" maxlength="45" autocomplete="off" required></label>
      <p class="muted">恢复成功后，该账号其他浏览器上的会话会失效。</p><div class="form-error" role="alert"></div>
      <button type="submit" class="button primary">恢复账号</button></form>`);
    submit($("form",panel), async form => accountSuccess(
        await api("/recover",{method:"POST",data:formObject(form)}),"账号已恢复"));
}
async function profile(active) {
    const info = await api("/account");
    if (!active()) return;
    const data = info.account;
    ctx.account = data;
    const credit = Math.max(0, Math.min(100, Number(data.credit) || 0));
    main.innerHTML = heading("账号与信用") + `<div class="profile-layout"><section class="sheet aside-panel stack profile-account">
        <div class="id-plate"><span>账号编号</span><strong>#${data.number}</strong></div>
        <form id="account-profile" class="stack">
            <label>昵称<input name="nickname" maxlength="24" value="${e(data.nickname)}"></label>
            <label>公开联系方式<input name="contact" maxlength="160" value="${e(data.contact)}" placeholder="选填，例如 QQ 或公开邮箱"></label>
            <div class="form-error" role="alert"></div><button type="submit" class="button primary">保存资料</button>
        </form>
        <dl class="spec"><div><dt>绑定邮箱</dt><dd>${e(data.email || "未绑定")}</dd></div></dl>
        <div class="actions">
            <button type="button" class="button${data.email ? "" : " primary"}" id="email-bind">${data.email ? "更换绑定邮箱" : "绑定邮箱"}</button>
            <button type="button" class="button" id="email-login">邮箱登录</button>
            <button type="button" class="button" id="recovery-login">恢复码登录</button>
            <button type="button" class="button" id="recovery-rotate">重新生成恢复码</button>
            <button type="button" class="button danger" id="account-logout">退出登录</button></div>
        ${data.email_enabled ? "" : '<p class="muted">邮件服务等待服务器配置。</p>'}
    </section><section class="sheet aside-panel profile-credit"><div class="score"><strong>${data.credit}</strong><span>信用分</span></div>
        <div class="meter" role="img" aria-label="信用分 ${data.credit} / 100" style="--value:${credit}"><span></span></div><h2>信用记录</h2>
        ${info.credit_events.length ? `<ul class="record-list">${info.credit_events.map(event => `<li><div><strong>${e(event.reason)}</strong><time>${fmt(event.created_at)}</time></div><strong class="mono">${event.delta >= 0 ? "+" : ""}${event.delta}</strong></li>`).join("")}</ul>` :
        empty("暂无信用变动")}</section></div>`;
    $("#email-bind").onclick = () => emailDialog("bind",data.email);
    submit($("#account-profile"),async form => {
        const saved = await saveProfile(formObject(form));
        form.elements.nickname.value = saved.nickname;
        form.elements.contact.value = saved.contact;
        toast("资料已保存");
    });
    $("#email-login").onclick = () => emailDialog("login");
    $("#recovery-login").onclick = recoverDialog;
    handleButton($("#account-logout"),async () => {
        await api("/account/logout",{method:"POST",data:{}});
        history.replaceState(null,"",location.pathname);
        await connect(true);
    });
    handleButton($("#recovery-rotate"),async () => {
        if (!window.confirm("重新生成会使当前恢复码失效。确定继续？")) return;
        const result = await api("/account/recovery",{method:"POST",data:{}});
        recoveryNotice(result.recovery);
    });
}
let indicatorPlaced = false;
function placeIndicator(animate = indicatorPlaced) {
    const bar = $(".nav-indicator");
    if (!bar) return;
    const active = $("[data-nav][aria-current]");
    if (!active) { bar.style.opacity = "0"; return; }
    bar.classList.toggle("instant", !animate);
    bar.style.opacity = "1";
    bar.style.width = `${active.offsetWidth}px`;
    bar.style.transform = `translateX(${active.offsetLeft}px)`;
    if (!animate) {
        void bar.offsetWidth;
        bar.classList.remove("instant");
    }
    indicatorPlaced = true;
}
async function render() {
    if (!ready) return;
    const ver = ++revision;
    const active = () => ver === revision;
    ctx.tick = null;
    const [path, params] = (location.hash.slice(1) || "publish").split("?",2);
    const query = new URLSearchParams(params);
    const parts = path.split("/");
    const page = parts[0];
    for (const nav of $$("[data-nav]")) {
        const match = nav.dataset.nav === (["item","edit"].includes(page) ? parts[1] : page);
        if (match) nav.setAttribute("aria-current","page"); else nav.removeAttribute("aria-current");
    }
    placeIndicator();
    // During the entry hand-off the page waits until the overlay has mostly faded before rising in.
    main.style.setProperty("--view-delay", `${entranceDelay}ms`);
    entranceDelay = 0;
    main.setAttribute("aria-busy","true");
    try {
        if (page === "found" || page === "lost") await listPage(page,query,active);
        else if (page === "item" || page === "edit") await detailPage(parts[1],parts[2],active,page === "edit");
        else if (page === "favorites" || page === "my-items") await savedPage(page,query,active);
        else if (page === "profile") await profile(active);
        else if (["chat","private"].includes(page) && !ctx.account.chat_allowed) {
            main.innerHTML = heading(page === "chat" ? "公共聊天" : "私信") +
                `<section class="sheet aside-panel stack login-panel"><p>绑定邮箱并设置昵称后，即可使用公共聊天和私信。</p>
                <div class="actions"><a class="button primary" href="#profile">打开账号设置</a></div></section>`;
        }
        else if (page === "chat") await publicPage(query,active);
        else if (page === "private") {
            if (parts.length > 1) await privatePage(parts,active); else await inbox(active);
        } else if (page === "claims") await claimsPage(active);
        else publishPage(undefined,query);
        if (active()) window.scrollTo(0,0);
    } catch (error) {
        if (active()) {
            if (error.status === 401 || error.maintenance) {
                void connect(true);
                return;
            }
            main.innerHTML = heading("页面暂时无法打开") + `<section class="sheet">${empty(error.message)}<div class="actions aside-panel"><a class="button" href="#publish">返回发布</a></div></section>`;
        }
    } finally {
        if (active()) {
            main.setAttribute("aria-busy","false");
            animateView(path);
        }
    }
}
async function poll() {
    if (!ready || document.body.classList.contains("entry-blocked") || document.hidden || polling) return;
    const current = activation;
    polling = true;
    try {
        const [notices] = await Promise.allSettled([refreshNotices(),ctx.tick?.()]);
        if (current === activation && notices.status === "rejected" && (notices.reason.status === 401 || notices.reason.maintenance)) {
            void connect(true);
        }
    } finally {
        polling = false;
    }
}

async function enterSite(result, message, animate = true, focus = animate) {
    const current = ++activation;
    showAccount(result.account);
    const flight = animate ? entrance.exit() : null;
    document.body.classList.add("entry-reveal");
    ready = true;
    entranceDelay = animate && !matchMedia("(prefers-reduced-motion: reduce)").matches ? 620 : 0;
    const rendered = render();
    if (flight) await flight;
    if (current !== activation) return;

    entrance.hide();
    document.body.classList.remove("entry-blocked", "entry-reveal");
    for (const element of site) element.inert = false;
    if (focus) main.focus({preventScroll:true});
    if (message) toast(message);
    if (result.recovery) recoveryNotice(result.recovery);
    await rendered;
    poll();
}

async function connect(focus = false) {
    if (connecting) return;
    connecting = true;
    ++activation;
    ++revision;
    ready = false;
    showAccount(null);
    closeModal();
    $("#account-menu").open = false;
    document.body.classList.add("entry-blocked");
    document.body.classList.remove("entry-reveal");
    for (const element of site) element.inert = true;
    entrance.loading();
    let initial;
    try {
        initial = await api("/bootstrap");
    } catch (error) {
        entrance.failed(error);
        return;
    } finally {
        connecting = false;
    }
    Object.assign(ctx,initial);
    if (initial.account) {
        await enterSite(initial, undefined, false, focus);
    } else {
        const directLogin = new URLSearchParams(location.search).get("login") === "1";
        entrance.offer({emailAvailable:initial.email_enabled, adminAvailable:initial.admin_enabled,
            paused:initial.maintenance === true, directLogin, focus});
    }
}

window.addEventListener("hashchange", () => {
    $("#account-menu").open = false;
    render();
});
document.addEventListener("click", event => {
    if (!event.target.closest("#account-menu")) $("#account-menu").open = false;
});
$("#open-map").onclick = () => openMap();
handleButton($("#mention-widget"),() => openMentions(true));
document.addEventListener("visibilitychange",poll);
window.addEventListener("resize",() => placeIndicator(false));
setInterval(poll,4500);

void connect();
