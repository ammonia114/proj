import {$, $$, animateView, api, closeModal, ctx, empty, escape as e, fmt, formObject, handleButton, heading,
    kindName, main, metaLine, modal, option, pager, submit, toast} from "./ui.js";

let adminState;
let reportPage = 1;
let showAll = false;
let postPage = 1;
let postFilters = {};
const reportKinds = {found:"招领", lost:"寻物", chat:"公共聊天", private:"被举报的单条私信"};
const button = (code,label) => `<button type="button" class="button" data-action="${code}">${label}</button>`;

function reasonForm(title, handler) {
    const panel = modal(title, '<form class="stack"><label>处理原因<textarea name="reason" rows="4" maxlength="500" required></textarea></label><div class="form-error" role="alert"></div><button type="submit" class="button primary">确认</button></form>');
    submit($("form",panel), async form => {
        await handler(form.elements.reason.value);
        closeModal(); toast("已保存处理结果"); await render();
    });
}
function logIn() {
    main.innerHTML = heading("管理员登录") + `<section class="panel aside-panel login-panel">
       ${adminState.configured ? `<form class="stack"><label>用户名<input name="username" autocomplete="username" required></label>
       <label>密码<input name="password" type="password" autocomplete="current-password" required></label><div class="form-error" role="alert"></div>
       <button type="submit" class="button primary">登录</button></form>` : empty("管理员凭据尚未配置", "请在部署环境中设置管理员和密码哈希。")}</section>`;
    const form = $("form",main);
    if (form) submit(form,async () => {
        const result = await api("/admin/login",{method:"POST",data:formObject(form)});
        adminState.username = result.username;
        adminState.authenticated = true;
        await render();
    });
}
const card = (title, contents) => `<section class="panel aside-panel admin-section"><h2>${title}</h2>${contents}</section>`;
function contentControls(record) {
    if (!record.target || record.kind === "private") return "";
    if (record.target.status === "hidden") return button("restore","恢复公开");
    if (record.target.status === "pending") return button("approve","通过审核") + button("hide","下架");
    if (record.target.status === "withdrawn") return "";
    return button("hide","下架");
}

function bindContentActions(container) {
    $$("[data-action]",container).forEach(control => {
        control.onclick = () => {
            const article = control.closest("[data-target]");
            const action = control.dataset.action;
            const target = Number(article.dataset.target);
            reasonForm(control.textContent, reason => ["resolved","dismissed"].includes(action) ?
                api("/admin/reports/" + article.dataset.report,{method:"POST",data:{status:action,reason}}) :
                api("/admin/content",{method:"POST",data:{kind:article.dataset.kind,target_id:target,action,reason}}));
        };
    });
}

async function posts(container) {
    const query = new URLSearchParams({...postFilters, page:postPage});
    const data = await api("/admin/posts?" + query);
    const form = `<form class="stack" id="post-filters">
      <div class="input-pair">
        <label>类型<select name="kind">${option("","全部",postFilters.kind)}${option("lost","寻物",postFilters.kind)}${option("found","招领",postFilters.kind)}</select></label>
        <label>状态<select name="visibility">${option("","全部",postFilters.visibility)}${option("visible","公开",postFilters.visibility)}${option("hidden","已下架",postFilters.visibility)}${option("withdrawn","已撤回",postFilters.visibility)}</select></label>
      </div><label>关键词或帖子编号<input name="q" type="search" maxlength="100" value="${e(postFilters.q)}"></label>
      <div class="form-error" role="alert"></div><button type="submit" class="button primary">筛选</button></form>`;
    const entries = data.posts.map(row => `<article class="claim-card" data-kind="${row.kind}" data-target="${row.id}">
      <header><strong>${kindName(row.kind)} #${row.id} · ${e(row.tag)}</strong>
        <span class="tag">${{visible:row.expired ? "已过期" : "公开",hidden:"已下架",withdrawn:"已撤回"}[row.visibility]}</span></header>
      <p class="message-body">${e(row.features)}</p>
      ${metaLine(["账号 #" + row.user_id, row.place, fmt(row.created_at)])}
      <div class="actions">${contentControls({kind:row.kind,target:{status:row.visibility}})}</div>
    </article>`).join("");
    container.innerHTML = card("帖子筛选",form) + card("帖子列表",entries || empty("没有符合条件的帖子")) + pager(postPage,data.more);
    submit($("#post-filters",container), form => {
        postFilters = formObject(form);
        postPage = 1;
        return render();
    });
    $$("[data-page]",container).forEach(control => control.onclick = () => { postPage = Number(control.dataset.page); render(); });
    bindContentActions(container);
}

async function service(container) {
    const {enabled} = await api("/admin/service");
    container.innerHTML = card("站点服务",`<div class="stack"><p>当前状态 <strong>${enabled ? "运行中" : "维护中"}</strong></p>
        <p class="muted">维护期间，用户端暂停访问。可在此恢复服务。</p>
        <div class="actions"><button type="button" id="toggle-service" class="button ${enabled ? "danger" : "primary"}">
        ${enabled ? "关闭站点服务" : "开启站点服务"}</button></div></div>`);
    const toggle = $("#toggle-service",container);
    toggle.onclick = () => reasonForm(toggle.textContent.trim(), reason =>
        api("/admin/service",{method:"PATCH",data:{enabled:!enabled,reason}}));
}

function accountSettings(container) {
    container.innerHTML = card("账号设置",`<div class="stack"><p>管理员 <strong>${e(adminState.username)}</strong></p>
        <div class="actions"><button type="button" class="button danger" id="logout">退出登录</button></div></div>`);
    handleButton($("#logout",container),async () => {
        await api("/admin/logout",{method:"POST",data:{}});
        window.location.assign("/?login=1");
    });
}

async function moderation(container) {
    const data = await api(`/admin/moderation?page=${reportPage}&status=${showAll ? "all" : "open"}`);
    const pending = data.pending.map(row => `<article class="claim-card" data-kind="chat" data-target="${row.id}"><header><strong>#${row.sender}</strong><time>${fmt(row.created_at)}</time></header>
        <p class="message-body">${e(row.body)}</p><div class="actions">${button("approve","通过审核")}${button("hide","拒绝公开")}</div></article>`).join("");
    const reports = data.reports.map(row => `<article class="claim-card" data-kind="${row.kind}" data-target="${row.target_id}" data-report="${row.id}">
        <header><strong>${reportKinds[row.kind]} <span class="muted mono">#${row.target_id}</span></strong><span class="tag">${{open:"待处理",resolved:"已处理",dismissed:"已驳回"}[row.status]}</span></header>
        <p class="message-body"><span class="k">举报原因</span>${e(row.reason)}</p>
        ${row.target ? `<p class="message-body">${e(row.target.body || "启事引用消息")}</p>` : "<p>目标已清理</p>"}
        <div class="actions">${contentControls(row)}${row.status === "open" ? button("resolved","标记已处理")+button("dismissed","驳回举报") : ""}</div></article>`).join("");
    let rules = data.rules.map(row => `<li><div><strong>${e(row.term)}</strong><span>${{block:"拒绝",review:"待审",exception:"例外"}[row.action]}</span></div>
        <button type="button" class="button danger" data-remove-rule="${row.id}">删除</button></li>`).join("");
    const ruleForm = `<form class="stack" id="rules"><div class="input-pair"><label>关键词或例外短语<input name="term" maxlength="80" required></label>
          <label>规则<select name="action"><option value="review">送审核</option><option value="block">拒绝发布</option><option value="exception">例外</option></select></label></div>
          <div class="form-error" role="alert"></div><button class="button primary" type="submit">保存规则</button></form>${rules ? `<ul class="record-list">${rules}</ul>` : ""}`;
    const creditForm = `<form class="stack" id="credit"><div class="input-pair"><label>账号编号<input name="number" inputmode="numeric" pattern="[1-9][0-9]{3}" required></label>
        <label>违规类型<select name="violation"><option value="missed">失约 −5</option><option value="fraud">冒领、虚假启事或刷分 −15</option></select></label></div>
        <label>案件编号<input name="case_id" maxlength="80" required></label><label>处理依据<textarea name="reason" maxlength="200" rows="2" required></textarea></label>
        <div class="form-error" role="alert"></div><button type="submit" class="button primary">登记扣分</button></form>`;
    const logs = data.actions.length ? `<ul class="record-list">${data.actions.map(row => `<li><div><strong>${e(row.action)} <span class="muted">${e(row.target_type)} ${e(row.target_id)}</span></strong>
        <span>${e(row.reason)}</span></div><time>${fmt(row.created_at)}</time></li>`).join("")}</ul>` : empty("暂无操作日志");
    container.innerHTML = card("待审核消息",pending || empty("没有待审核消息")) +
        card("内容举报", `<label class="check-row"><input id="toggle-reports" type="checkbox" ${showAll ? "checked" : ""}>包含已处理的举报</label>${reports || empty("没有符合条件的举报")}`)
        + `<div class="admin-columns">${card("审核词表",ruleForm)}${card("信用扣分",creditForm)}</div>` + card("操作日志",logs) + pager(reportPage,data.more);
    $("#toggle-reports",container).onchange = event => { showAll = event.target.checked; reportPage = 1; render(); };
    $$("[data-page]",container).forEach(control => control.onclick = () => { reportPage = Number(control.dataset.page); render(); });
    bindContentActions(container);
    const rule = $("#rules",container);
    submit(rule, async () => {
        await api("/admin/rules",{method:"PUT",data:formObject(rule)}); toast("规则已保存"); await render();
    });
    $$("[data-remove-rule]",container).forEach(control => handleButton(control, async () => {
        if (!window.confirm("确定删除这条规则？")) return;
        await api("/admin/rules/" + control.dataset.removeRule,{method:"DELETE"}); await render();
    }));
    const credit = $("#credit",container);
    submit(credit,async () => {
        await api("/admin/credit",{method:"POST",data:formObject(credit)}); toast("扣分记录已保存"); await render();
    });
}

function areaForm(record = {}) {
    const field = (name,label,required = false) => `<label>${label}<input name="${name}" value="${e(record[name])}" ${required ? "required" : ""}></label>`;
    const panel = modal(record.id ? "编辑校园地点" : "新增校园地点", `<form class="stack">
        <div class="input-pair"><label>地点 ID<input name="id" pattern="[a-z0-9][a-z0-9\\-]{0,63}" value="${e(record.id)}" ${record.id ? "readonly" : ""} required></label>${field("name","地点名称",true)}</div>
        ${field("aliases","地点别名")}${field("region","相邻区域分组")}
        <div class="input-pair">${field("building","楼栋")}${field("floor","楼层")}${field("longitude","高德经度")}${field("latitude","高德纬度")}</div>
        <label class="check-row"><input type="checkbox" name="handoff" value="1" ${record.handoff ? "checked" : ""}>公共交接点</label>
        <label class="check-row"><input type="checkbox" name="active" value="1" ${record.active === 0 ? "" : "checked"}>启用地点</label>
        <div class="form-error" role="alert"></div><button class="button primary" type="submit">保存地点</button></form>`);
    submit($("form",panel),async form => {
        const data = formObject(form);
        await api("/admin/areas/" + encodeURIComponent(data.id),{method:"PUT",data:{...data,active:data.active === "1"}});
        closeModal(); toast("地点已保存"); await render();
    });
}
function pointForm(map, areas, initial) {
    const plan = map.kind === "plan";
    const panel = modal("管理地图点位", `<form class="stack"><label>地点<select name="area_id">
        ${areas.map(area => option(area.id,area.name,initial || areas[0]?.id)).join("")}</select></label>
        <p class="muted">${plan ? "从图像左上角测量，X 与 Y 为 0 至 1 的相对坐标。" : "填写 GLB 节点名称，或填写同一坐标系中的 X、Y、Z。绑定网格节点可高亮楼栋。"}</p>
        <div class="input-pair"><label>X<input name="x" type="number" step="any"></label><label>Y<input name="y" type="number" step="any"></label>
        ${plan ? "" : '<label>Z<input name="z" type="number" step="any"></label><label>GLB 节点名称<input name="node" maxlength="160"></label>'}</div>
        <div class="form-error" role="alert"></div><div class="actions"><button class="button primary" type="submit">保存点位</button>
        <button class="button danger" type="button" id="remove-point">移除点位</button></div></form>`);
    const form = $("form",panel);
    const url = () => `/admin/maps/${map.id}/points/${encodeURIComponent(form.elements.area_id.value)}`;
    const update = () => {
        const point = map.points.find(point => point.area_id === form.elements.area_id.value);
        for (const key of ["x","y","z","node"]) if (form.elements[key]) form.elements[key].value = point?.[key] ?? "";
        $("#remove-point",panel).disabled = !point;
    };
    form.elements.area_id.onchange = update;
    update();
    submit(form,async () => {
        await api(url(),{method:"PUT",data:formObject(form)}); closeModal(); toast("点位已保存"); await render();
    });
    handleButton($("#remove-point",panel),async () => {
        await api(url(),{method:"DELETE"}); closeModal(); toast("点位已移除"); await render();
    });
}
async function maps(container) {
    const data = await api("/admin/maps");
    const upload = `<form id="upload-map" class="stack"><div class="input-pair">
        <label>类型<select name="kind"><option value="plan">平面图</option><option value="model">3D GLB</option></select></label><label>版本名称<input name="title" maxlength="80" required></label>
        <label>楼栋<input name="building" maxlength="80"></label><label>楼层<input name="floor" maxlength="40"></label></div>
        <label>文件<input type="file" name="file" required accept="image/jpeg,image/png,image/webp,image/gif"></label>
        <label id="camera-field" hidden>相机与方向配置<textarea name="camera" rows="2" placeholder='{"position":[-20,10,0],"target":[0,0,0],"north":[0,-1]}'></textarea></label>
        <div class="form-error" role="alert"></div><button type="submit" class="button primary">上传新版本</button></form>`;
    const versions = `<ul class="record-list">${data.maps.map(row => `<li><div><strong>${e(row.title)}</strong>
        ${metaLine([row.kind === "model" ? "GLB" : "平面图",row.building,row.floor,row.active ? "启用中" : "未启用",row.points.length + " 个点位"])}</div>
        <div class="actions"><button type="button" class="button" data-points="${row.id}">配置点位</button>
            <button type="button" class="button" data-activate="${row.id}">${row.active ? "停用" : "启用"}</button></div></li>`).join("")}</ul>`;
    const areas = `<button type="button" class="button primary" id="add-area">新增地点</button><ul class="record-list">
        ${data.areas.map(row => `<li><div><strong>${e(row.name)}</strong>${metaLine([row.id, row.handoff && "公共交接点", !row.active && "已停用"])}</div>
        <button type="button" class="button" data-area="${e(row.id)}">编辑</button></li>`).join("")}</ul>`;
    container.innerHTML = card("上传地图资源",upload) + card("地图版本",versions) + card("校园地点",areas);
    const form = $("#upload-map",container);
    form.elements.kind.onchange = () => {
        const model = form.elements.kind.value === "model";
        $("#camera-field",container).hidden = !model;
        form.elements.file.accept = model ? ".glb,model/gltf-binary" : "image/jpeg,image/png,image/webp,image/gif";
    };
    submit(form,async () => {
        await api("/admin/maps",{method:"POST",data:new FormData(form)}); toast("地图已上传，可配置点位并启用"); await render();
    });
    $("#add-area",container).onclick = () => areaForm();
    $$("[data-area]",container).forEach(element => element.onclick = () => areaForm(data.areas.find(row => row.id === element.dataset.area)));
    $$("[data-points]",container).forEach(element => element.onclick = () => pointForm(data.maps.find(row => row.id === Number(element.dataset.points)),data.areas));
    $$("[data-activate]",container).forEach(element => handleButton(element,async () => {
        const row = data.maps.find(row => row.id === Number(element.dataset.activate));
        await api("/admin/maps/" + row.id,{method:"PATCH",data:{active:!row.active}}); await render();
    }));
}
async function render() {
    main.setAttribute("aria-busy","true");
    let container;
    try {
        if (!adminState.authenticated) { logIn(); return; }
        const views = {service:["服务控制",service], posts:["帖子管理",posts], moderation:["内容审核",moderation],
            maps:["地图与地点",maps], settings:["账号设置",accountSettings]};
        const route = location.hash.slice(1);
        const page = Object.hasOwn(views,route) ? route : "service";
        main.innerHTML = heading("管理后台") + `<nav class="map-tabs" aria-label="管理导航">${Object.entries(views).map(([id,[label]]) =>
            `<a class="button${id === page ? " primary" : ""}" ${id === page ? 'aria-current="page"' : ""} href="#${id}">${label}</a>`).join("")}</nav><div id="admin-content"></div>`;
        container = $("#admin-content");
        await views[page][1](container);
        if (container.isConnected) animateView(page);
    } catch (error) {
        if (container && !container.isConnected) return;
        if (error.status === 401) { adminState.authenticated = false; logIn(); }
        else main.innerHTML = heading("管理后台") + empty(error.message);
    } finally {
        if (!container || container.isConnected) main.setAttribute("aria-busy","false");
    }
}
window.addEventListener("hashchange",() => { if (adminState) render(); });
try {
    adminState = await api("/admin/session");
    ctx.csrf = adminState.csrf;
    await render();
} catch (error) {
    main.innerHTML = heading("管理后台") + empty(error.message);
}
