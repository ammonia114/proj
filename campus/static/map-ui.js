import {$, $$, api, closeModal, ctx, empty, escape as e, modal, option, planImage, route} from "./ui.js";

export function mapPoint(value = {}) {
    const {longitude, latitude} = value;
    if (longitude == null || latitude == null || longitude === "" || latitude === "") return null;
    const lng = Number(longitude);
    const lat = Number(latitude);
    if (!Number.isFinite(lng) || Math.abs(lng) > 180 || !Number.isFinite(lat) || Math.abs(lat) > 90) return null;
    return {longitude:lng, latitude:lat};
}

export const pointLabel = point => point.longitude.toFixed(6) + "，" + point.latitude.toFixed(6);

export function openMap({selected = "", point = null, preferOnline = false, handoff = false, onSelect} = {}) {
    let picked = selected;
    let type = "plan";
    let dispose;
    let sequence = 0;
    let catalog;
    let selectionChanged;
    const root = modal("校园地图", '<div class="empty">正在打开校园地图…</div>', () => {
        sequence++;
        dispose?.();
    });
    root.classList.add("map-dialog");
    const dialog = $("#dialog");
    dialog.classList.add("wide");
    dialog.addEventListener("close", () => {
        dialog.classList.remove("wide");
        root.classList.remove("map-dialog");
    }, {once:true});

    const initial = ++sequence;
    api("/maps").then(result => {
        if (initial !== sequence) return;
        catalog = result;
        Object.assign(ctx, result);
        if (catalog.amap && (preferOnline || point)) type = "amap";
        const title = $(".modal-title",root);
        root.innerHTML = "";
        root.append(title);
        root.insertAdjacentHTML("beforeend", `<div class="mode-tabs" role="group" aria-label="地图类型">
            <button type="button" class="button" data-mode="plan">平面图</button>
            <button type="button" class="button" data-mode="model">3D 校园</button>
            <button type="button" class="button" data-mode="amap">高德地图</button>
        </div><div id="map-view"></div><div class="map-foot">
            <div class="map-location"><label id="map-named-location"><strong>${handoff ? "公共交接点" : "校园地点"}</strong><select id="map-area">
              ${option("", "请选择地点", picked)}${validAreas().map(area => option(area.id, area.name, picked)).join("")}</select></label>
              <p id="map-selection" class="map-selection" role="status" hidden></p></div>
            <div class="actions">${onSelect ? '<button type="button" class="button primary" id="map-use">使用此地点</button>' :
                '<button type="button" class="button" id="map-found">筛选招领</button><button type="button" class="button primary" id="map-lost">筛选寻物</button>'}</div>
        </div>`);
        $("#map-area",root).onchange = event => select(event.target.value);
        $$("[data-mode]",root).forEach(button => button.onclick = () => { type = button.dataset.mode; render(); });
        const use = $("#map-use",root);
        if (use) use.onclick = () => {
            const selection = point || validAreas().find(area => area.id === picked);
            if (selection) { closeModal(); onSelect(selection); }
        };
        for (const kind of ["found","lost"]) {
            const button = $("#map-" + kind,root);
            if (button) button.onclick = () => {
                if (!point && !picked) return;
                closeModal();
                route(kind, point || {area_id:picked});
            };
        }
        picked = validAreas().some(area => area.id === picked) ? picked : "";
        render();
    }).catch(error => {
        if (initial === sequence) $(".empty",root).textContent = error.message;
    });

    function validAreas() { return catalog.areas.filter(area => !handoff || area.handoff); }
    function select(area) {
        if (area && !validAreas().some(entry => entry.id === area)) return;
        picked = area;
        point = null;
        showSelection();
    }
    function showSelection() {
        const online = type === "amap" && catalog.amap;
        const status = $("#map-selection",root);
        $("#map-named-location",root).hidden = Boolean(online);
        $("#map-area",root).value = picked;
        status.hidden = !online && !point;
        const note = onSelect ? "" : " · 筛选此处 300 米内的启事";
        status.textContent = point ? "已选地图位置 " + pointLabel(point) + note :
            validAreas().find(area => area.id === picked)?.name || (handoff ? "点击地图选择公共交接点" : "点击地图选点");
        $$(".map-foot button",root).forEach(button => button.disabled = !picked && !point);
        $$("[data-spot]",root).forEach(button => button.setAttribute("aria-pressed", button.dataset.spot === picked));
        selectionChanged?.(picked, point);
    }
    const fallback = message => empty(message);

    async function render() {
        const id = ++sequence;
        dispose?.();
        dispose = selectionChanged = null;
        const view = $("#map-view",root);
        $$("[data-mode]",root).forEach(button => button.setAttribute("aria-pressed", button.dataset.mode === type));
        showSelection();
        if (type === "plan") {
            const plans = catalog.maps.filter(entry => entry.kind === "plan");
            if (!plans.length) { view.innerHTML = fallback("暂无平面图"); return; }
            const preferred = plans.find(entry => entry.points.some(point => point.area_id === picked)) || plans.find(entry => !entry.building) || plans[0];
            view.innerHTML = `${plans.length > 1 ? `<label class="map-version"><span class="sr-only">地图版本</span><select>${plans.map(entry => option(entry.id,
                [entry.title,entry.building,entry.floor].filter(Boolean).join(" / "),preferred.id)).join("")}</select></label>` : ""}<div id="plan-content"></div>`;
            const chooser = $(".map-version select",view);
            if (chooser) chooser.onchange = paintPlan;
            paintPlan();
            function paintPlan() {
                const plan = chooser ? plans.find(entry => String(entry.id) === chooser.value) : preferred;
                const points = plan.points.filter(point => validAreas().some(area => area.id === point.area_id));
                const host = $("#plan-content",view);
                host.innerHTML = `<div class="plan-scroll"><div class="plan">${planImage(plan,plan.title)}
                    ${points.map(point => {
                        const name = catalog.areas.find(area => area.id === point.area_id).name;
                        return `<button type="button" class="map-pin" aria-label="${e(name)}" title="${e(name)}" data-spot="${e(point.area_id)}"
                            style="left:${point.x * 100}%;top:${point.y * 100}%" aria-pressed="${point.area_id === picked}"><span>${e(name)}</span></button>`;
                    }).join("")}</div></div>${plan.source ? `<p class="source-note"><a href="${e(plan.source)}" target="_blank" rel="noopener noreferrer">图片来源：校方报到指南</a></p>` : ""}`;
                $$("[data-spot]",host).forEach(pin => pin.onclick = () => select(pin.dataset.spot));
                $("img",host).onerror = () => { host.innerHTML = fallback("平面图加载失败"); };
            }
            return;
        }
        if (type === "model") {
            const model = catalog.maps.find(entry => entry.kind === "model");
            if (!model) { view.innerHTML = fallback("校园 3D 模型待接入"); return; }
            view.innerHTML = '<div class="view-3d"></div>';
            try {
                const {mountModel} = await import("./scene.js");
                if (id !== sequence) return;
                const host = $(".view-3d",view);
                const controller = await mountModel(host, model, validAreas(), select);
                if (id !== sequence) { controller.dispose(); return; }
                selectionChanged = controller.select;
                dispose = controller.dispose;
                selectionChanged(picked);
                host.insertAdjacentHTML("beforeend", `<p class="scene-hint"><span class="desk">点击选点　左键旋转　中键平移　滚轮缩放</span>
                    <span class="touch">点击选点　单指旋转　双指缩放和平移</span></p>`);
                const hint = $(".scene-hint",host);
                const hide = () => hint.classList.add("gone");
                host.addEventListener("pointerdown", hide, {once:true});
                host.addEventListener("wheel", hide, {once:true, passive:true});
                setTimeout(hide, 6000);
            } catch {
                if (id === sequence) view.innerHTML = fallback("3D 地图加载失败");
            }
            return;
        }
        if (!catalog.amap) { view.innerHTML = fallback("高德地图等待校区中心和密钥配置"); return; }
        const frame = document.createElement("iframe");
        frame.className = "online-map";
        frame.title = "高德校园在线地图";
        frame.sandbox = "allow-scripts";
        frame.src = "/map-frame";
        // The sandboxed frame has an opaque origin. Only public map data crosses this boundary.
        const send = message => frame.contentWindow?.postMessage(message, "*");
        frame.addEventListener("load", () => send({type:"init", config:catalog.amap, picked, point,
            areas:validAreas().filter(area => area.latitude !== null && area.longitude !== null)
                .map(({id,name,latitude,longitude}) => ({id,name,latitude,longitude})),
        }), {once:true});
        const timer = setTimeout(failed, 20000);
        function receive(event) {
            if (event.source !== frame.contentWindow || event.origin !== "null" || !event.data) return;
            if (event.data.type === "ready") clearTimeout(timer);
            if (event.data.type === "failed") failed();
            if (event.data.type === "pick" && typeof event.data.area === "string") select(event.data.area);
            if (event.data.type === "point" && event.data.point) {
                const coordinates = mapPoint(event.data.point);
                if (!coordinates) return;
                picked = "";
                point = coordinates;
                showSelection();
            }
        }
        function failed() {
            if (id !== sequence) return;
            dispose();
            dispose = selectionChanged = null;
            view.innerHTML = fallback("高德地图加载失败");
        }
        window.addEventListener("message", receive);
        dispose = () => {
            clearTimeout(timer);
            window.removeEventListener("message", receive);
            frame.remove();
        };
        selectionChanged = (area, point) => send({type:"select", area, point});
        view.replaceChildren(frame);
    }
}
