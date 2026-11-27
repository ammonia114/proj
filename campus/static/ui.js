export const $ = (query, root = document) => root.querySelector(query);
export const $$ = (query, root = document) => [...root.querySelectorAll(query)];
export const main = $("#main");
export const ctx = {csrf: "", account: null, areas: [], maps: [], tags: [], amap: null, compose: null, tick: null};
export const escape = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[char]));
export const fmt = (value, dateOnly = false) => value ? new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", dateStyle: "medium", ...(dateOnly ? {} : {timeStyle: "short"}),
}).format(new Date(value * 1000)) : "—";
export const route = (path, params) => {
    const qs = new URLSearchParams(params || {});
    const url = `#${path}${qs.size ? "?" + qs : ""}`;
    if (location.hash === url) window.dispatchEvent(new HashChangeEvent("hashchange"));
    else location.hash = url;
};
export const itemLink = (kind, id) => `#item/${kind}/${id}`;
export const peerLink = number => `#private/peer/${number}`;
export const accountLabel = (number, nickname) => nickname ? `${nickname} #${number}` : `#${number}`;
export const planImage = (plan, alt) => `<div class="plan-art${plan.source ? " campus-guide" : ""}"><img src="${escape(plan.url)}" alt="${escape(alt)}"></div>`;
export const kindName = kind => kind === "found" ? "招领" : "寻物";
export const availabilityName = state => ({expired: "已过期", hidden: "已下架", withdrawn: "已撤回"}[state] || "");
export const option = (value, label, selected) => `<option value="${escape(value)}"${String(value) === String(selected ?? "") ? " selected" : ""}>${escape(label)}</option>`;
export const metaLine = parts => `<span class="meta">${parts.filter(Boolean).map(part => `<span>${escape(part)}</span>`).join("")}</span>`;
export function areas(selected, handoff = false, placeholder = "请选择校园地点") {
    return option("", placeholder, selected) + ctx.areas.filter(area => !handoff || area.handoff)
        .map(area => option(area.id, area.name, selected)).join("");
}
export const formObject = form => Object.fromEntries(new FormData(form));

const headingTrace = `<svg class="heading-trace" viewBox="0 0 480 120" preserveAspectRatio="xMaxYMax meet" aria-hidden="true" focusable="false">
    <path pathLength="1" d="M480 24H352L312 64H236L180 120"/><path pathLength="1" d="M480 56H392L356 92H306"/><path pathLength="1" d="M480 88H434"/>
    <circle cx="302" cy="92" r="4"/><circle cx="430" cy="88" r="4"/></svg>`;
export function heading(title, subtitle = "", actions = "") {
    return `<section class="page-heading">${headingTrace}<div><h1>${escape(title)}</h1>${subtitle ? `<p class="muted">${escape(subtitle)}</p>` : ""}</div>${actions ? `<div class="heading-actions">${actions}</div>` : ""}</section>`;
}
export const empty = (title, hint = "") => `<div class="empty"><strong>${escape(title)}</strong>${hint ? `<p>${escape(hint)}</p>` : ""}</div>`;

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
let viewKey;
export function animateView(key, force = false) {
    const name = force || key !== viewKey ? "view-enter" : "view-refresh";
    if (key !== undefined) viewKey = key;
    main.classList.remove("view-enter", "view-refresh");
    void main.offsetWidth;
    main.classList.add(name);
}

export async function api(path, {method = "GET", data, signal} = {}) {
    const headers = {Accept:"application/json"};
    const options = {method, headers, signal, credentials:"same-origin"};
    if (method !== "GET") headers["X-CSRF-Token"] = ctx.csrf;
    if (data instanceof FormData) options.body = data;
    else if (data !== undefined) {
        headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(data);
    }
    const response = await fetch("/api" + path, options);
    const output = await response.json().catch(() => ({}));
    if (!response.ok) {
        const error = new Error(output.error || "请求暂时无法完成。");
        error.status = response.status;
        error.maintenance = output.maintenance === true;
        throw error;
    }
    return output;
}
export const isAdminLogin = value => value.trim().toLowerCase() === "admin";

export function updateEmailLogin(form, {emailEnabled, adminEnabled, busy = false, maintenance = false}) {
    const administrator = isAdminLogin(form.elements.email.value);
    $("[data-login-otp]",form).hidden = administrator || !emailEnabled;
    $("[data-login-password]",form).hidden = !administrator;
    form.elements.code.disabled = administrator || !emailEnabled;
    form.elements.password.disabled = !administrator;
    const note = $("[data-login-note]",form);
    note.hidden = administrator ? adminEnabled : emailEnabled;
    note.textContent = administrator ? "管理员凭据尚未配置。" : maintenance ?
        "站点维护中，管理员可以登录。" : "邮箱验证码暂不可用。可使用恢复码，或输入管理员账号。";
    const button = $('button[type="submit"]',form);
    button.textContent = administrator ? "登录管理后台" : "验证并登录";
    button.disabled = busy || !(administrator ? adminEnabled : emailEnabled);
}

export async function enterAdmin(password) {
    await api("/admin/login", {method:"POST", data:{username:"admin", password}});
    location.assign("/admin");
}

export async function saveProfile(data) {
    const result = await api("/account/profile", {method:"PATCH", data});
    ctx.account = result.account;
    return result.account;
}
let toastTimer;
export function toast(message, failure = false) {
    const element = $("#toast");
    clearTimeout(toastTimer);
    element.textContent = message;
    element.className = failure ? "shown failure" : "shown";
    toastTimer = setTimeout(() => element.className = failure ? "failure" : "", 4200);
}
export function handleButton(element, task) {
    element.addEventListener("click", async () => {
        element.disabled = true;
        try { await task(); } catch (error) { toast(error.message, true); }
        finally { element.disabled = false; }
    });
}
export function submit(form, task) {
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.submitter || $('button[type="submit"]', form);
        const errorBox = $(".form-error", form);
        if (errorBox) errorBox.textContent = "";
        if (button) button.disabled = true;
        try { await task(form); }
        catch (error) {
            if (errorBox) errorBox.textContent = error.message;
            else toast(error.message, true);
        } finally { if (button) button.disabled = false; }
    });
}
let dialogCleanup;
let closingTimer;
function finishClose(dialog) {
    clearTimeout(closingTimer);
    closingTimer = null;
    dialog.classList.remove("closing");
    if (dialog.open) dialog.close();
}
export function modal(title, contents, cleanup) {
    const dialog = $("#dialog");
    if (closingTimer) finishClose(dialog);
    if (dialogCleanup) dialogCleanup();
    dialogCleanup = cleanup;
    dialog.setAttribute("aria-label", title);
    const body = $("#dialog-body");
    body.innerHTML = `<div class="modal-title"><h2>${escape(title)}</h2><button type="button" class="icon-button" aria-label="关闭">×</button></div>${contents}`;
    $(".modal-title button", body).onclick = closeModal;
    body.classList.remove("swap");
    if (!dialog.open) dialog.showModal();
    else {
        void body.offsetWidth;
        body.classList.add("swap");
    }
    return body;
}
export function closeModal() {
    if (dialogCleanup) {
        dialogCleanup();
        dialogCleanup = null;
    }
    const dialog = $("#dialog");
    if (!dialog.open || closingTimer) return;
    if (reducedMotion.matches) { dialog.close(); return; }
    dialog.classList.add("closing");
    closingTimer = setTimeout(() => finishClose(dialog), 170);
}
$("#dialog").addEventListener("cancel", event => { event.preventDefault(); closeModal(); });
$("#dialog").addEventListener("click", event => {
    if (event.target !== event.currentTarget) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeModal();
});
export function recoveryNotice(code, continuation) {
    const panel = modal("保存恢复码", `<p>使用此恢复码可恢复账号。恢复成功后，旧设备会话和此恢复码会失效。</p><p class="recovery-code">${escape(code)}</p><button type="button" class="button primary" id="recovery-done">完成</button>`);
    $("#recovery-done", panel).onclick = () => { closeModal(); continuation?.(); };
}
export function report(kind, id) {
    const isPost = kind === "found" || kind === "lost";
    const reasons = ["虚假或误导信息", "重复发布或垃圾信息", "泄露个人信息", "其他违规内容", "其他"];
    const category = isPost ? `<label>举报原因<select name="category" required>${option("", "请选择原因")}
        ${reasons.map(reason => option(reason, reason)).join("")}</select></label>` : "";
    const panel = modal(isPost ? "举报帖子" : "举报内容", `<form class="stack">${category}
        <label>${isPost ? "补充说明" : "举报原因"}<textarea name="reason" rows="4" maxlength="${isPost ? 740 : 800}" ${isPost ? "" : "required"}></textarea></label>
        <div class="form-error" role="alert"></div><button type="submit" class="button primary">提交举报</button></form>`);
    const form = $("form", panel);
    if (isPost) form.elements.category.onchange = () => {
        form.elements.reason.required = form.elements.category.value === "其他";
    };
    submit(form, async () => {
        const description = form.elements.reason.value.trim();
        const selected = form.elements.category?.value;
        if (selected === "其他" && !description) throw new Error("请选择具体原因或填写补充说明。");
        const reason = [selected, description].filter(Boolean).join("：");
        await api("/reports", {method:"POST", data:{reason, kind, target_id:id}});
        closeModal();
        toast("举报已提交");
    });
}
export function refMarkup(ref) {
    if (!ref) return "";
    if (ref.state !== "visible") return `<span class="ref">${escape(ref.label)}</span>`;
    return `<a class="ref" href="${itemLink(ref.kind, ref.id)}"><b>${kindName(ref.kind)}</b>${escape(ref.label)}</a>`;
}
export function pager(page, next, previous = page > 1) {
    return `<nav class="pager" aria-label="翻页"><button type="button" class="button" data-page="${page-1}" ${previous ? "" : "disabled"}>上一页</button><span>第<b>${page}</b>页</span>
        <button type="button" class="button" data-page="${page+1}" ${next ? "" : "disabled"}>下一页</button></nav>`;
}
