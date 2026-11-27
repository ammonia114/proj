import {$, $$, accountLabel, api, closeModal, ctx, empty, escape as e, fmt, formObject, handleButton, heading, main, metaLine, modal,
    peerLink, refMarkup, report, route, submit, toast} from "./ui.js";

function composer(draft, isPublic) {
    return `<form id="composer" class="composer">
      <div id="draft-reference"></div>
      <div class="inline-controls">
        <label class="sr-only" for="draft-body">消息正文</label><textarea name="body" id="draft-body" rows="2" maxlength="${isPublic ? 1200 : 2000}"
            placeholder="${isPublic ? "输入消息，可 @ 一位同学" : "输入私信内容"}">${e(draft.body)}</textarea>
        <button class="button primary" type="submit">发送</button>
      </div><div class="form-error" role="alert"></div>
    </form>`;
}
function formatDraft(draft) {
    const target = $("#draft-reference");
    target.innerHTML = draft.reference || draft.reply ? `<div class="draft-reference">
        ${draft.reference ? refMarkup(draft.reference) : `<span>回复 ${e(accountLabel(draft.reply.sender,draft.reply.sender_nickname))}</span>`}
        <button type="button" aria-label="移除引用" class="icon-button">×</button></div>` : "";
    const clear = $("button",target);
    if (clear) clear.onclick = () => { draft.reference = draft.reply = null; formatDraft(draft); };
}
function sendData(form, draft) {
    return {...formObject(form), ...(draft.reference ? {ref_kind:draft.reference.kind,ref_id:draft.reference.id} : {}),
        ...(draft.reply ? {reply_id:draft.reply.id} : {})};
}
function takeDraft(destination) {
    const draft = ctx.compose?.destination === destination ? ctx.compose : {body:""};
    if (ctx.compose === draft) ctx.compose = null;
    return draft;
}
function messageMarkup(message, isPublic, jump) {
    const mine = message.sender === ctx.account.number;
    const reply = message.reply;
    return `<article class="message-row${mine ? " own" : ""}${message.id === jump ? " highlighted" : ""}" data-message="${message.id}">
        <a class="avatar" href="${mine ? "#profile" : peerLink(message.sender)}" aria-label="编号 ${message.sender}">${String(message.sender).slice(-2)}</a>
        <div class="message-content">
          <div class="message-info"><a href="${mine ? "#profile" : peerLink(message.sender)}">${e(accountLabel(message.sender,message.sender_nickname))}</a><time>${fmt(message.created_at)}</time></div>
          <div class="bubble">
          ${reply ? (reply.sender ? `<a class="ref" href="#chat?jump=${reply.id}">回复 ${e(accountLabel(reply.sender,reply.sender_nickname))}</a>` : '<span class="ref">原消息不可查看</span>') : ""}
          ${refMarkup(message.reference)}${message.body ? `<p class="message-body">${e(message.body)}</p>` : ""}
          </div>
          <div class="message-controls">${isPublic ? `<button type="button" class="text-button" data-reply="${message.id}">回复</button>` : ""}
          ${!mine ? `<button type="button" class="text-button" data-report="${message.id}">举报</button>` : ""}</div>
        </div>
    </article>`;
}
function attachReporting(container, type) {
    container.addEventListener("click", event => {
        const button = event.target.closest("[data-report]");
        if (button) report(type, Number(button.dataset.report));
    });
}
function putMessages(container, messages, isPublic, jump, stickBottom = false) {
    const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 96;
    container.innerHTML = messages.length ? messages.map(message => messageMarkup(message,isPublic,jump)).join("") :
        empty(isPublic ? "还没有公开消息" : "发送第一条私信");
    if (stickBottom && nearBottom) container.scrollTop = container.scrollHeight;
}
function byId(values) {
    return [...values.values()].sort((a,b) => a.id - b.id);
}

export async function refreshNotices() {
    if (!ctx.account || document.hidden) return;
    const number = ctx.account.number;
    const data = await api("/notifications");
    if (ctx.account?.number !== number) return;
    const widget = $("#mention-widget");
    widget.hidden = !data.mentions;
    $("#mention-count").textContent = data.mention_unread;
    $("#mention-count").hidden = !data.mention_unread;
    $("#private-unread").textContent = data.private_unread;
    $("#private-unread").hidden = !data.private_unread;
    $("#account-toggle").setAttribute("aria-label", `账号 #${number}${data.private_unread ? "，" + data.private_unread + " 条未读私信" : ""}`);
}
export async function openMentions(direct = false, before) {
    const data = await api("/mentions" + (before ? "?before=" + before : ""));
    if (direct && data.earliest) { route("chat", {jump:data.earliest}); return; }
    const panel = modal("提及记录", data.messages.length ?
        `<ul class="record-list">${data.messages.map(record => `<li><a href="#chat?jump=${record.id}">
          <div><strong>${e(accountLabel(record.sender,record.sender_nickname))}</strong><span>${e(record.body.slice(0,100))}</span></div>${metaLine([record.read_at ? "已读" : "未读", fmt(record.created_at)])}</a></li>`).join("")}</ul>
          ${data.more ? '<button type="button" class="button" id="older-mentions">更早的提及</button>' : ""}` :
        empty("还没有提及记录"));
    $$("a", panel).forEach(link => link.onclick = closeModal);
    if ($("#older-mentions",panel)) handleButton($("#older-mentions",panel), () => openMentions(false,data.messages.at(-1).id));
}

export async function publicPage(query, active) {
    const jump = /^\d+$/.test(query.get("jump") || "") ? Number(query.get("jump")) : null;
    let start;
    try { start = await api("/chat" + (jump ? "?around=" + jump : "")); }
    catch (error) {
        if (jump && error.status === 404 && active()) {
            toast(error.message,true);
            route("chat");
            return;
        }
        throw error;
    }
    if (!active()) return;
    const data = new Map(start.messages.map(message => [message.id,message]));
    const draft = takeDraft("chat");
    main.innerHTML = heading("公共聊天", "",
        '<button type="button" class="button" id="chat-mentions">我的提及</button>') +
        `<section class="sheet chat-panel"><div class="chat-tools"><button type="button" class="text-button" id="chat-older" ${start.more ? "" : "hidden"}>加载更早消息</button>
        ${jump ? '<a class="text-button" href="#chat">回到最新消息</a>' : ""}</div>
        <div class="message-list" tabindex="0" aria-label="公共聊天记录"></div></section>${composer(draft,true)}`;
    const container = $(".message-list");
    const loading = $("#chat-older");
    const form = $("#composer");
    putMessages(container,byId(data),true,jump,true);
    if (jump) {
        const target = $(`[data-message="${jump}"]`,container);
        if (target) {
            container.scrollTop = target.offsetTop - container.offsetTop - 18;
            api(`/mentions/${jump}/read`,{method:"POST",data:{}}).then(refreshNotices).catch(() => {});
        }
    }
    formatDraft(draft);
    handleButton($("#chat-mentions"),() => openMentions());
    attachReporting(container,"chat");
    container.addEventListener("click", event => {
        const button = event.target.closest("[data-reply]");
        if (!button) return;
        const message = data.get(Number(button.dataset.reply));
        draft.reply = message;
        const entry = form.elements.body;
        if (!entry.value.startsWith("@" + message.sender)) entry.value = `@${message.sender} ${entry.value}`;
        formatDraft(draft);
        entry.focus();
    });
    handleButton(loading,async () => {
        const id = byId(data)[0]?.id;
        if (!id) return;
        const previous = await api("/chat?before=" + id);
        if (!active()) return;
        const height = container.scrollHeight;
        previous.messages.forEach(message => data.set(message.id,message));
        putMessages(container,byId(data),true,jump);
        container.scrollTop += container.scrollHeight - height;
        loading.hidden = !previous.more;
    });

    let cursor = start.cursor;
    let pending;
    async function poll() {
        if (pending) return pending;
        pending = (async () => {
            let next;
            do {
                next = await api("/chat?cursor=" + cursor);
                if (!active()) return;
                cursor = next.cursor;
                next.removed.forEach(id => data.delete(id));
                next.messages.forEach(message => { if (!jump || data.has(message.id)) data.set(message.id,message); });
                if (next.removed.length || next.messages.length) putMessages(container,byId(data),true,jump,!jump);
            } while (next.more);
        })().finally(() => pending = null);
        return pending;
    }
    ctx.tick = poll;
    submit(form,async () => {
        const result = await api("/chat",{method:"POST",data:sendData(form,draft)});
        form.reset(); form.elements.body.value = ""; draft.reference = draft.reply = null; formatDraft(draft);
        if (result.status === "pending") toast("消息已提交，审核通过后公开。");
        else if (jump) route("chat");
        else { await poll(); container.scrollTop = container.scrollHeight; }
    });
}
function conversationList(records) {
    if (!records.length) return empty("没有私信会话");
    return `<ul class="record-list inbox-list">${records.map(row => `<li><a href="#private/${row.id}">
        <span class="avatar" aria-hidden="true">${String(row.other).slice(-2)}</span><div><strong>${e(accountLabel(row.other,row.other_nickname))}</strong>
        <span>${e(row.body.slice(0,65) || "启事引用")}</span></div>
        <span>${row.unread ? `<b class="badge">${row.unread}</b>` : ""} <time>${fmt(row.created_at)}</time></span></a></li>`).join("")}</ul>`;
}
export async function inbox(active) {
    const result = await api("/private");
    if (!active()) return;
    let records = result.conversations;
    let hasMore = result.more;
    main.innerHTML = heading("私信") + `<section class="sheet inbox-panel">
        <form id="find-peer" class="inline-controls"><label class="sr-only" for="peer-number">对方编号</label>
          <input id="peer-number" name="number" placeholder="输入四位编号" inputmode="numeric" pattern="[1-9][0-9]{3}" maxlength="4" required>
          <button type="submit" class="button primary">查找同学</button><div class="form-error" role="alert"></div></form>
        <div id="inbox">${conversationList(records)}</div>
        <button type="button" class="button" id="older-inbox" ${hasMore ? "" : "hidden"}>更多会话</button></section>`;
    const form = $("#find-peer");
    submit(form,async () => {
        const number = form.elements.number.value;
        await api("/private/peer/" + number);
        route("private/peer/" + number);
    });
    const more = $("#older-inbox");
    handleButton(more,async () => {
        const last = records.at(-1);
        if (!last) return;
        const additional = await api("/private?before=" + last.last_id);
        if (!active()) return;
        const existing = new Set(records.map(row => row.id));
        records = [...records, ...additional.conversations.filter(row => !existing.has(row.id))];
        $("#inbox").innerHTML = conversationList(records);
        more.hidden = !additional.more;
    });
    ctx.tick = async () => {
        const next = await api("/private");
        if (!active()) return;
        const current = new Set(next.conversations.map(row => row.id));
        records = [...next.conversations, ...records.slice(40).filter(row => !current.has(row.id))];
        $("#inbox").innerHTML = conversationList(records);
        if (records.length <= 40) more.hidden = !next.more;
    };
}
export async function privatePage(parts, active) {
    const peer = parts[1] === "peer";
    const segment = peer ? parts[2] : parts[1];
    if (!/^\d+$/.test(segment || "")) throw new Error("会话链接无效。");
    let result = peer ? await api("/private/peer/" + segment) : await api("/private/" + segment);
    if (peer && result.id) result = await api("/private/" + result.id);
    if (!active()) return;
    let conversation = result.id;
    const other = result.other;
    let blocked = result.blocked;
    const draft = takeDraft(parts.join("/"));
    const data = new Map((result.messages || []).map(message => [message.id,message]));
    const blockLabel = () => blocked ? "解除屏蔽" : "屏蔽私信";
    main.innerHTML = heading(`与 ${accountLabel(other,result.other_nickname)} 的私信`,"",`<a class="button" href="#private">全部会话</a><button type="button" class="button" id="private-block">${blockLabel()}</button>`) +
        `<section class="sheet chat-panel"><div class="chat-tools"><button type="button" class="text-button" id="private-older" ${result.more ? "" : "hidden"}>加载更早消息</button></div>
        <div class="message-list" tabindex="0" aria-label="私信消息"></div></section>${composer(draft,false)}`;
    const container = $(".message-list");
    const form = $("#composer");
    const older = $("#private-older");
    putMessages(container,byId(data),false,null,true);
    formatDraft(draft);
    attachReporting(container,"private");
    const blockButton = $("#private-block");

    function showBlock() {
        blockButton.textContent = blockLabel();
        form.elements.body.disabled = blocked;
        $('button[type="submit"]',form).disabled = blocked;
    }
    showBlock();
    handleButton(blockButton,async () => {
        const updated = await api("/private/blocks/" + other,{method:blocked ? "DELETE" : "PUT"});
        blocked = updated.blocked;
        showBlock();
        toast(blocked ? "已屏蔽该编号" : "已解除屏蔽");
    });
    let lastRead = 0;
    async function markRead() {
        if (!active() || document.hidden) return;
        const newest = byId(data).at(-1);
        if (newest && newest.id > lastRead) {
            await api(`/private/${conversation}/read`,{method:"POST",data:{through:newest.id}});
            lastRead = newest.id;
            await refreshNotices();
        }
    }
    markRead().catch(() => {});
    handleButton(older, async () => {
        const oldest = byId(data)[0]?.id;
        if (!conversation || !oldest) return;
        const next = await api(`/private/${conversation}?before=${oldest}`);
        if (!active()) return;
        const height = container.scrollHeight;
        next.messages.forEach(message => data.set(message.id,message));
        putMessages(container,byId(data),false,null);
        container.scrollTop += container.scrollHeight - height;
        older.hidden = !next.more;
    });
    let pending;
    async function poll() {
        if (!conversation) {
            const peerState = await api("/private/peer/" + other);
            if (!active() || !peerState.id) return;
            conversation = peerState.id;
        }
        if (pending) return pending;
        pending = (async () => {
            let next;
            do {
                const newest = byId(data).at(-1)?.id;
                next = await api(`/private/${conversation}${newest ? "?after=" + newest : ""}`);
                if (!active()) return;
                if (!newest) older.hidden = !next.more;
                next.messages.forEach(message => data.set(message.id,message));
                if (next.messages.length) putMessages(container,byId(data),false,null,true);
                if (blocked !== next.blocked) { blocked = next.blocked; showBlock(); }
                if (!newest) break;
            } while (next.more);
            await markRead();
        })().finally(() => pending = null);
        return pending;
    }
    ctx.tick = poll;
    submit(form,async () => {
        const sent = await api(conversation ? "/private/" + conversation : "/private",
            {method:"POST",data:{...sendData(form,draft),other}});
        conversation = sent.id;
        form.reset(); form.elements.body.value = ""; draft.reference = null; formatDraft(draft);
        await poll();
        container.scrollTop = container.scrollHeight;
    });
}
