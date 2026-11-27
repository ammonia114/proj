import {$, $$, accountLabel, api, areas, availabilityName, closeModal, ctx, empty, escape as e, fmt, formObject, handleButton, heading,
    itemLink, kindName, main, metaLine, modal, option, pager, peerLink, report, route, saveProfile, submit, toast} from "./ui.js";
import {mapPoint, openMap, pointLabel} from "./map-ui.js";

const tagOptions = selected => option("", "请选择分类", selected) + ctx.tags.map(tag => option(tag, tag, selected)).join("");
const postPath = item => `/items/${item.kind}/${item.id}`;
const timeLines = item => [
    item.date_start && (item.date_start === item.date_end ? item.date_start : `${item.date_start} 至 ${item.date_end}`),
    item.time_text,
].filter(Boolean);
const lines = (values, fallback) => values.length
    ? values.map((value, index) => `<span${index ? ' class="sub"' : ""}>${e(value)}</span>`).join("") : `<span>${e(fallback)}</span>`;
const claimLabels = {pending:"待核验", approved:"待交接", rejected:"已退回", withdrawn:"已撤回", complete:"交接完成"};
const required = '<i class="req" aria-hidden="true">*</i><span class="sr-only">（必填）</span>';
const flagIcon = '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M3.5 14.5V2M3.5 2.5h8.5l-1.8 3 1.8 3H3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>';

function pointFields(point) {
    return `<input name="longitude" type="hidden" value="${e(point?.longitude)}">
        <input name="latitude" type="hidden" value="${e(point?.latitude)}">`;
}

const pointSummary = '<div class="selected-point" hidden><span role="status"></span><button type="button" class="text-button" data-clear-point>移除地图选点</button></div>';
const formPoint = form => mapPoint({longitude:form.elements.longitude.value, latitude:form.elements.latitude.value});

function showFormPoint(form) {
    const summary = $(".selected-point",form);
    const point = formPoint(form);
    summary.hidden = !point;
    $("[role=status]",summary).textContent = point ? "已选地图位置 " + pointLabel(point) : "";
}

function applyLocation(form, selection) {
    form.elements.area_id.value = selection.id || "";
    form.elements.longitude.value = selection.id ? "" : selection.longitude ?? "";
    form.elements.latitude.value = selection.id ? "" : selection.latitude ?? "";
    if ($(".selected-point",form)) showFormPoint(form);
}

function pointForm(form) {
    showFormPoint(form);
    form.elements.area_id.onchange = () => applyLocation(form, {id:form.elements.area_id.value});
    $("[data-clear-point]",form).onclick = () => applyLocation(form, {id:form.elements.area_id.value});
}

function formMarkup(item = {}) {
    const kind = item.kind || "lost";
    const locked = value => item.id && kind !== value ? "disabled" : "";
    return `<form id="item-form" class="sheet item-form">
        <fieldset class="row"><legend class="row-label">类型</legend>
            <div class="row-body"><div class="segmented">
                <label><input name="kind" type="radio" value="lost" ${kind === "lost" ? "checked" : ""} ${locked("lost")}><span>寻找物品</span></label>
                <label><input name="kind" type="radio" value="found" ${kind === "found" ? "checked" : ""} ${locked("found")}><span>招领物品</span></label>
            </div></div>
        </fieldset>
        <fieldset class="row"><legend class="row-label">时间${required}</legend>
            <div class="row-body">
                <div class="date-range">
                    <label><span class="sr-only">日期或起始日期</span><input name="date_start" type="date" value="${e(item.date_start)}"></label>
                    <span class="date-to" aria-hidden="true">至</span>
                    <label><span class="sr-only">结束日期（选填）</span><input name="date_end" type="date" value="${e(item.date_start !== item.date_end ? item.date_end : "")}"></label>
                </div>
                <label><span class="sr-only">文字时间说明</span><input name="time_text" maxlength="100" placeholder="或填写文字时间，如周二下午" value="${e(item.time_text)}"></label>
            </div>
        </fieldset>
        <fieldset class="row"><legend class="row-label">地点</legend>
            <div class="row-body">
                <div class="inline-controls"><select name="area_id" aria-label="校园地点">${areas(item.area_id)}</select><button type="button" class="button" id="choose-area">地图选点</button></div>
                ${pointFields(mapPoint(item))}${pointSummary}
                <label><span class="sr-only">补充或手填地点</span><input name="place" maxlength="160" placeholder="补充具体位置，或直接手填地点" value="${e(item.place)}"></label>
            </div>
        </fieldset>
        <div class="row"><label class="row-label" for="item-tag">分类${required}</label>
            <div class="row-body"><select id="item-tag" name="tag" required>${tagOptions(item.tag)}</select></div></div>
        <div class="row"><label class="row-label" for="item-features">特征${required}</label>
            <div class="row-body"><textarea id="item-features" name="features" rows="4" maxlength="1800" placeholder="例如颜色、外观和大致尺寸。可保留一项未公开特征供核验。" required>${e(item.features)}</textarea></div></div>
        <div class="row"><label class="row-label" for="item-image">图片</label>
            <div class="row-body"><label class="file-control"><input id="item-image" name="image" type="file" accept="image/jpeg,image/png,image/webp,image/gif"></label>
            ${item.image_url ? `<label class="check-row"><input type="checkbox" name="remove_image" value="1">移除当前图片</label>` : ""}</div></div>
        <div class="form-foot">
            <p class="identity" id="publish-identity"></p>
            <div class="form-error" role="alert"></div>
            <button type="submit" class="button primary publish-action">${item.id ? "保存修改" : "发布启事"}</button>
        </div>
    </form>`;
}
function prepareForm(root, item = {}) {
    const form = $("#item-form", root);
    let contactConfirmed = false;
    function showIdentity() {
        const account = ctx.account;
        $("#publish-identity",form).textContent = `以 ${accountLabel(account.number,account.nickname)} 发布`;
    }
    showIdentity();
    pointForm(form);
    $("#choose-area", root).onclick = () => openMap({
        selected:form.elements.area_id.value, point:formPoint(form), preferOnline:true,
        onSelect: selection => applyLocation(form, selection),
    });
    submit(form, async () => {
        if (!item.id && !ctx.account.contact && !contactConfirmed) {
            const panel = modal("建议设置联系方式", `<p>留下你愿意公开的联系方式，方便同学联系你。也可以直接发布。</p>
                <div class="actions"><button class="button primary" type="button" id="add-contact">设置联系方式</button>
                <button class="button" type="button" id="skip-contact">直接发布</button></div>`);
            $("#skip-contact",panel).onclick = () => {
                closeModal();
                contactConfirmed = true;
                form.requestSubmit();
            };
            $("#add-contact",panel).onclick = () => {
                const editor = modal("设置公开联系方式", `<form class="stack">
                    <label>公开联系方式<input name="contact" maxlength="160" required placeholder="例如 QQ 或公开邮箱"></label>
                    <p class="muted">保存后会显示在你发布的有效启事详情中。</p>
                    <div class="form-error" role="alert"></div><button type="submit" class="button primary">保存并返回发布</button></form>`);
                submit($("form",editor),async contactForm => {
                    await saveProfile(formObject(contactForm));
                    closeModal();
                    showIdentity();
                    toast("联系方式已保存，可以继续发布");
                });
            };
            return;
        }
        contactConfirmed = false;
        const formData = new FormData(form);
        const kind = formData.get("kind");
        const result = await api(item.id ? postPath(item) : `/items/${kind}`, {method:item.id ? "PATCH" : "POST", data:formData});
        if (item.id) {
            toast("修改已保存");
            route(`item/${kind}/${item.id}`);
            return;
        }
        form.reset();
        applyLocation(form, {id:form.elements.area_id.value});
        const panel = modal("发布成功", `<p>这条${kindName(kind)}启事已发布。</p><div class="actions">
            <a class="button primary" href="${itemLink(kind, result.id)}" data-close>查看启事</a>
            <button type="button" class="button" data-close>继续发布</button></div>${similarMarkup(result.similar, "dialog-similar")}`);
        $$("[data-close], .similar a", panel).forEach(link => link.addEventListener("click", closeModal));
    });
}

export function publishPage(item, query) {
    const defaultKind = query?.get("kind") === "found" ? "found" : "lost";
    const book = ctx.maps.find(entry => entry.kind === "plan");
    const preview = book ? `<aside class="publish-aside"><button type="button" class="map-preview" id="side-map" aria-label="打开校园地图">
            <span class="map-preview-art"><span class="plan-art${book.source ? " campus-guide" : ""}"><img src="${e(book.url)}" alt=""></span></span>
            <span class="map-preview-label">校园地图<i class="arrow" aria-hidden="true"></i></span></button></aside>` : "";
    main.innerHTML = heading(item ? "编辑启事" : "发布启事") + (item ?
        `<div class="edit-panel">${formMarkup(item)}</div>` :
        `<div class="publish-layout${preview ? "" : " single"}">${formMarkup({kind:defaultKind})}${preview}</div>`);
    prepareForm(main, item);
    const map = $("#side-map");
    if (map) map.onclick = () => openMap();
}

function tile(item, index = 0) {
    const known = Boolean(item.tag);
    const state = availabilityName(item.availability);
    const visible = item.availability === "visible";
    const author = accountLabel(item.user_id,item.author_nickname);
    return `<article class="tile" style="--i:${index}">
        ${known ? `<a class="tile-main" href="${itemLink(item.kind, item.id)}">
          <div class="tile-image">${item.image_url ? `<img src="${e(item.image_url)}" alt="物品图片" loading="lazy">` : ""}</div>
          <div class="tile-info"><div class="tile-head"><span class="tag">${e(item.tag)}</span><span class="tile-state">${e(state || item.status_label)}</span></div>
            <p class="tile-text">${e(item.features)}</p></div>
        </a>` : `<div class="tile-main"><div class="tile-image"></div><div class="tile-info"><div class="tile-head"><span class="tag muted">${e(state)}</span></div></div></div>`}
        <div class="tile-meta">${known ? `<a href="${item.user_id === ctx.account.number ? "#profile" : peerLink(item.user_id)}" title="${e(author)}">${e(author)}</a>` : `<span>${kindName(item.kind)}</span>`}
          ${!item.own && visible ? `<button type="button" class="tile-report" data-item-report="${item.kind}/${item.id}" aria-label="举报帖子" title="举报">${flagIcon}</button>` : ""}</div>
        ${item.favorite || visible ? `<button type="button" class="favorite icon-button" data-favorite="${item.kind}/${item.id}"
            aria-label="${item.favorite ? "取消收藏" : "添加收藏"}" aria-pressed="${item.favorite}">${item.favorite ? "★" : "☆"}</button>` : ""}
    </article>`;
}
function bindItemActions(root, rerender = false) {
    $$("[data-item-report]", root).forEach(button => button.onclick = () => {
        const [kind, id] = button.dataset.itemReport.split("/");
        report(kind, Number(id));
    });
    $$("[data-favorite]", root).forEach(button => handleButton(button, async () => {
        const already = button.getAttribute("aria-pressed") === "true";
        const result = await api("/favorites/" + button.dataset.favorite, {method:already ? "DELETE" : "PUT"});
        if (rerender) {
            window.dispatchEvent(new HashChangeEvent("hashchange"));
        } else {
            button.setAttribute("aria-pressed", result.favorite);
            button.setAttribute("aria-label", result.favorite ? "取消收藏" : "添加收藏");
            button.textContent = button.classList.contains("favorite") ? (result.favorite ? "★" : "☆") : (result.favorite ? "★ 已收藏" : "☆ 收藏");
        }
    }));
}
function cardGrid(items, message) {
    return items.length ? `<div class="grid-scroll"><div class="card-grid">${items.map(tile).join("")}</div></div>` : `<div class="sheet grid-empty">${empty(message)}</div>`;
}

export async function listPage(kind, query, active) {
    const lost = kind === "lost";
    const result = await api("/items/" + kind + "?" + query);
    if (!active()) return;
    const get = key => e(query.get(key));
    const point = mapPoint({longitude:query.get("longitude"), latitude:query.get("latitude")});
    main.innerHTML = heading(lost ? "寻物启事" : "招领启事", "", `<a class="button primary" href="#publish?kind=${kind}">发布${kindName(kind)}</a>`)
        + `<form id="filters" class="toolbar">
        ${lost ? `<label class="toolbar-search"><span class="sr-only">关键词</span><input type="search" name="q" maxlength="100" placeholder="搜索特征、分类、地点或时间" value="${get("q")}"></label>` : ""}
        <div class="toolbar-fields">
          <label><span class="sr-only">分类</span><select name="tag">${option("", "全部分类", query.get("tag"))}${ctx.tags.map(tag => option(tag, tag, query.get("tag"))).join("")}</select></label>
          <label><span class="sr-only">区域</span><select name="area_id">${areas(query.get("area_id"), false, "全部区域")}</select></label>
          <label><span class="sr-only">地点</span><input name="place" maxlength="80" value="${get("place")}" placeholder="地点关键词"></label>
          ${lost ? `<div class="date-range"><label><span class="sr-only">起始日期</span><input type="date" name="date_start" value="${get("date_start")}"></label>
            <span class="date-to" aria-hidden="true">至</span><label><span class="sr-only">结束日期</span><input type="date" name="date_end" value="${get("date_end")}"></label></div>` : ""}
          <label><span class="sr-only">状态</span><select name="state">${Object.entries({active:"进行中", closed:"已结案", all:"全部状态"}).map(([v,l]) => option(v,l,query.get("state") || "active")).join("")}</select></label>
          <label><span class="sr-only">排序</span><select name="sort">${option("", lost ? "相关性与信用" : "信用优先", query.get("sort"))}${option("latest","最新发布",query.get("sort"))}</select></label>
        </div>
        ${pointFields(point)}
        <div class="toolbar-actions"><button type="submit" class="button primary">筛选</button><button type="button" class="button" id="filter-map">地图选点</button>
          ${point ? '<span class="muted">地图选点周边 300 米</span>' : ""}
          <a class="text-button" href="#${kind}">清空</a><span class="result-count"><b>${result.total}</b>条</span></div>
        <div class="form-error" role="alert"></div></form>
        ${cardGrid(result.items, "没有符合条件的启事")}
        ${pager(result.page, result.page < result.pages)}`;
    const form = $("#filters");
    function apply() {
        const data = formObject(form);
        if (data.date_start && data.date_end && data.date_end < data.date_start) throw new Error("结束日期不能早于开始日期。");
        route(kind, Object.fromEntries(Object.entries(data).filter(([,v]) => v)));
    }
    submit(form, apply);
    $$("select", form).forEach(select => select.onchange = () => {
        if (select.name === "area_id") applyLocation(form, {id:select.value});
        form.requestSubmit();
    });
    $("#filter-map").onclick = () => openMap({
        selected:form.elements.area_id.value, point:formPoint(form), preferOnline:true,
        onSelect: selection => { applyLocation(form, selection); form.requestSubmit(); },
    });
    $$("[data-page]", main).forEach(button => button.onclick = () => {
        const params = new URLSearchParams(query); params.set("page", button.dataset.page); route(kind, params);
    });
    bindItemActions(main);
}

export async function savedPage(name, query, active) {
    const favorited = name === "favorites";
    const result = await api(`/${name}?${query}`);
    if (!active()) return;
    main.innerHTML = heading(favorited ? "我的收藏" : "我的发布") + cardGrid(result.items, "这里还没有启事") + pager(result.page, result.more);
    $$("[data-page]", main).forEach(button => button.onclick = () => route(name,{page:button.dataset.page}));
    bindItemActions(main, favorited);
}

function similarMarkup(items, extra = "") {
    if (!items?.length) return "";
    return `<section class="similar${extra ? " " + extra : ""}"><h3>相似${kindName(items[0].kind)}</h3><ul>${items.map(item => `<li><a href="${itemLink(item.kind, item.id)}">
        <span class="tag">${e(item.tag)}</span><span class="similar-text">${e(item.features.slice(0, 90))}</span></a></li>`).join("")}</ul></section>`;
}
const claimButton = (action, label) => `<button type="button" class="button" data-claim-action="${action}">${label}</button>`;
function claimRecord(record, own) {
    const me = ctx.account.number;
    const pending = record.status === "pending";
    const approved = record.status === "approved";
    const buttons = [];
    if (pending) buttons.push(...(own ? [claimButton("approve", "通过核验"), claimButton("reject", "退回申请")] : [claimButton("withdraw", "撤回申请")]));
    if (approved && !record.owner_confirmed) buttons.push(claimButton("propose", record.handoff_at ? "修改安排" : "提出交接安排"));
    if (approved && !own && !record.owner_confirmed) buttons.push(claimButton("withdraw", "撤回申请"));
    if (approved && record.handoff_at && record.proposed_by !== me && !record.plan_confirmed) buttons.push(claimButton("confirm_plan", "确认交接安排"));
    if (approved && record.plan_confirmed && own && !record.owner_confirmed) buttons.push(claimButton("return", "确认已交出"));
    if (approved && !own && record.owner_confirmed) buttons.push(claimButton("receive", "确认已收到"));
    const point = mapPoint(record);
    const place = [record.area_name, record.place, point && "地图选点 " + pointLabel(point)].filter(Boolean).join("，");
    return `<article class="claim-card" data-claim-id="${record.id}"><header><strong>认领人 #${record.claimant}</strong><span class="tag">${claimLabels[record.status]}</span></header>
        <p class="message-body">${e(record.evidence)}</p>
        ${record.handoff_at ? `<p class="handoff"><span>交接安排</span>${e(record.handoff_at.slice(0,16).replace("T", " "))}${place ? `，${e(place)}` : ""}
        ${point ? '<button class="text-button" type="button" data-claim-map>在地图中查看</button>' : ""}</p>
        <p class="muted">${record.owner_confirmed ? "发布者已确认交出" : record.plan_confirmed ? "双方已确认安排" : "等待对方确认安排"}</p>` : ""}
        <div class="actions">${buttons.join("")}</div>
    </article>`;
}
function claimForm(item) {
    const panel = modal("申请认领", `<form class="stack"><label>请描述一项未公开的物品特征<textarea name="evidence" maxlength="800" rows="4" required></textarea></label>
        <div class="form-error" role="alert"></div><button class="button primary" type="submit">提交认领</button></form>`);
    submit($("form", panel), async form => {
        await api(postPath(item) + "/claims", {method:"POST", data:formObject(form)});
        closeModal(); toast("认领申请已提交"); route(`item/${item.kind}/${item.id}`);
    });
}
function proposalForm(item, claim) {
    const panel = modal("交接安排", `<form class="stack"><label>交接时间<input type="datetime-local" name="handoff_at" value="${e(claim.handoff_at.slice(0,16))}" required></label>
        <div class="inline-controls"><select name="area_id" aria-label="公共交接点">${areas(claim.area_id, true)}</select><button type="button" class="button" id="handoff-map">地图选点</button></div>
        ${pointFields(mapPoint(claim))}${pointSummary}
        <label>补充或手填公共交接点<input name="place" maxlength="160" value="${e(claim.place)}"></label><div class="form-error" role="alert"></div>
        <button type="submit" class="button primary">发送交接安排</button></form>`);
    const form = $("form", panel);
    pointForm(form);
    $("#handoff-map",panel).onclick = () => {
        const draft = formObject(form);
        openMap({handoff:true, selected:draft.area_id, point:mapPoint(draft), preferOnline:true, onSelect: selection => {
            applyLocation(form, selection);
            proposalForm(item, {...claim, ...formObject(form)});
        }});
    };
    submit(form, async () => {
        await api(`/claims/${claim.id}/action`, {method:"POST", data:{...formObject(form), action:"propose"}});
        closeModal(); route(`item/${item.kind}/${item.id}`);
    });
}

export async function detailPage(kind, id, active, edit = false) {
    if (!/^(found|lost)$/.test(kind) || !/^[0-9]+$/.test(id)) throw new Error("找不到该启事。");
    const item = await api(`/items/${kind}/${id}`);
    if (!active()) return;
    if (edit && item.own) { publishPage(item); return; }
    const point = mapPoint(item);
    const isPublic = item.availability === "visible";
    const closed = ["recovered","returned"].includes(item.status);
    const canClaim = isPublic && kind === "found" && !item.own && ["open","review"].includes(item.status) && !item.claims.some(row => row.status === "pending");
    const visitorActions = isPublic ? `<div class="action-stack">
        ${!item.own ? '<button class="button primary" id="contact-public" type="button">联系发布者</button><button class="button" id="contact-private" type="button">发私信</button>' : ""}
        ${canClaim ? '<button class="button" id="claim" type="button">申请认领</button>' : ""}
        <button class="button" type="button" aria-pressed="${item.favorite}" data-favorite="${item.kind}/${item.id}">${item.favorite ? "★ 已收藏" : "☆ 收藏"}</button>
        ${!item.own ? `<button type="button" class="text-button report-link" data-item-report="${item.kind}/${item.id}">举报帖子</button>` : ""}
      </div>` : "";
    const ownerActions = item.own ? `<div class="action-stack"><a class="button" href="#edit/${kind}/${id}">编辑</a>
        ${!closed ? '<button type="button" class="button" data-item-action="renew">续期</button>' : ""}
        ${isPublic && kind === "lost" && !closed ? '<button type="button" class="button" data-item-action="close">标记已找回</button>' : ""}
        <button type="button" class="button danger" data-item-action="withdraw">撤回</button></div>` : "";
    const aside = visitorActions + ownerActions + (item.similar.length ? `<div class="aside-block">${similarMarkup(item.similar)}</div>` : "");
    main.innerHTML = heading(`${kindName(kind)}详情`, "", `<a class="button" href="#${kind}">返回${kindName(kind)}列表</a>`) +
        `<div class="detail-layout${aside ? "" : " single"}"><article class="sheet detail-main">
        ${item.image_url ? `<figure class="detail-figure"><img class="detail-image" src="${e(item.image_url)}" alt="物品图片"></figure>` : ""}
        <div class="detail-content">
          <div class="detail-head"><span class="tag">${e(item.tag)}</span><span class="state">${e(availabilityName(item.availability) || item.status_label)}</span></div>
          <p class="detail-features message-body">${e(item.features)}</p>
          <dl class="spec">
            <div><dt>发生时间</dt><dd>${lines(timeLines(item), "—")}</dd></div>
            <div><dt>地点</dt><dd>${lines([item.area_name, item.place, point && "地图选点 " + pointLabel(point)].filter(Boolean), "未填写")}
              ${item.area_id || point ? '<button class="text-button" type="button" id="detail-map">在地图中查看</button>' : ""}</dd></div>
            <div><dt>发布者</dt><dd><a href="${item.own ? "#profile" : peerLink(item.user_id)}">${e(accountLabel(item.user_id,item.author_nickname))}</a></dd></div>
            <div><dt>到期日</dt><dd>${fmt(item.expires_at,true)}</dd></div>
            ${item.author_contact ? `<div><dt>联系方式</dt><dd class="message-body">${e(item.author_contact)}</dd></div>` : ""}
          </dl>
          ${item.claims?.length ? `<section class="claims"><h2>认领记录</h2>${item.claims.map(claim => claimRecord(claim,item.own)).join("")}</section>` : ""}
        </div></article>${aside ? `<aside class="detail-aside">${aside}</aside>` : ""}</div>`;
    const detailMap = $("#detail-map");
    if (detailMap) detailMap.onclick = () => openMap({selected:item.area_id, point});
    const ref = {kind:item.kind,id:item.id,label:item.tag,state:"visible"};
    for (const [button, destination] of [["#contact-public","chat"], ["#contact-private",`private/peer/${item.user_id}`]]) {
        const element = $(button);
        if (element) element.onclick = () => {
            ctx.compose = {destination, reference:ref, body:destination === "chat" ? `@${item.user_id} ` : ""};
            route(destination);
        };
    }
    if ($("#claim")) $("#claim").onclick = () => claimForm(item);
    bindItemActions(main);
    $$("[data-item-action]", main).forEach(button => handleButton(button, async () => {
        const action = button.dataset.itemAction;
        if (action === "withdraw" && !window.confirm("撤回后这条启事将不再公开。确定撤回？")) return;
        await api(postPath(item) + "/action", {method:"POST", data:{action}});
        if (action === "withdraw") route("my-items");
        else { toast(action === "renew" ? "已续期" : "已标记找回"); route(`item/${kind}/${id}`); }
    }));
    $$("[data-claim-action]", main).forEach(button => handleButton(button, async () => {
        const claim = item.claims.find(row => String(row.id) === button.closest("[data-claim-id]").dataset.claimId);
        const action = button.dataset.claimAction;
        if (action === "propose") { proposalForm(item,claim); return; }
        await api(`/claims/${claim.id}/action`, {method:"POST",data:{action,proposal:claim.proposal}});
        route(`item/${kind}/${id}`);
    }));
    $$("[data-claim-map]", main).forEach(button => button.onclick = () => {
        const claim = item.claims.find(row => String(row.id) === button.closest("[data-claim-id]").dataset.claimId);
        openMap({handoff:true, point:mapPoint(claim)});
    });
}

export async function claimsPage(active) {
    const result = await api("/claims");
    if (!active()) return;
    main.innerHTML = heading("我的认领") + `<div class="sheet">${result.items.length ? `<ul class="record-list">
        ${result.items.map(row => `<li><a href="${itemLink("found", row.item_id)}"><strong>${e(row.tag)}</strong>${metaLine([claimLabels[row.status], row.claimant === ctx.account.number ? "我申请的" : "我收到的"])}</a></li>`).join("")}</ul>` : empty("还没有认领记录")}</div>`;
}
