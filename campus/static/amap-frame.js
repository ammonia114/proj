(() => {
    if (parent === window) return;
    const origin = location.origin;
    const send = message => parent.postMessage(message, origin);
    const markers = new Map();
    let map;
    let picked;
    let point;
    let pin;
    let ready = false;
    let loading = false;

    function updateSelection() {
        if (!map) return;
        for (const [id, marker] of markers) marker.setTop(id === picked);
        if (pin) {
            if (point) {
                pin.setPosition([point.longitude, point.latitude]);
                pin.show();
            } else {
                pin.hide();
            }
        }
        if (markers.has(picked)) map.panTo(markers.get(picked).getPosition());
    }

    function pick(location) {
        const longitude = location.getLng();
        const latitude = location.getLat();
        if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) return;
        send({type:"point", point:{longitude:Number(longitude.toFixed(6)), latitude:Number(latitude.toFixed(6))}});
    }

    function mount(areas, center) {
        try {
            const AMap = window.AMap;
            map = new AMap.Map("amap", {
                center:point ? [point.longitude,point.latitude] : center, zoom:16, zooms:[13,20],
                viewMode:"2D", showIndoorMap:false, resizeEnable:false,
                doubleClickZoom:false, scrollWheel:false,
                features:["bg","road","building"], mapStyle:"amap://styles/normal",
            });
            const surface = document.getElementById("amap");
            const zoomIn = () => map.zoomIn();
            document.getElementById("zoom-in").addEventListener("click", zoomIn);
            document.getElementById("zoom-out").addEventListener("click", () => map.zoomOut());
            document.getElementById("pick-center").addEventListener("click", () => pick(map.getCenter()));
            // Centered zoom avoids the SDK's pointer-to-coordinate conversion in an opaque frame.
            surface.addEventListener("dblclick", zoomIn);
            map.on("complete", () => {
                ready = true;
                document.querySelector(".map-controls").hidden = false;
                send({type:"ready"});
            });
            let start;
            function moved(event) {
                return Math.hypot(event.clientX - start.x, event.clientY - start.y) > 7;
            }
            surface.addEventListener("pointerdown", event => {
                start = event.isPrimary && event.button === 0 &&
                    !event.target.closest(".amap-marker, .amap-logo, .amap-copyright") ?
                    {id:event.pointerId, x:event.clientX, y:event.clientY} : null;
            }, true);
            surface.addEventListener("pointermove", event => {
                if (start?.id === event.pointerId && moved(event)) start = null;
            }, true);
            surface.addEventListener("pointercancel", () => { start = null; }, true);
            surface.addEventListener("pointerup", event => {
                const choose = ready && start?.id === event.pointerId && !moved(event);
                start = null;
                if (!choose) return;
                const bounds = surface.getBoundingClientRect();
                const pixel = new AMap.Pixel(event.clientX - bounds.left, event.clientY - bounds.top);
                pick(map.containerToLngLat(pixel));
            }, true);
            const pinContent = document.createElement("span");
            pinContent.className = "picked-pin";
            pinContent.setAttribute("aria-hidden", "true");
            pin = new AMap.Marker({position:center, content:pinContent, anchor:"bottom-center", zIndex:200});
            map.add(pin);
            for (const area of areas) {
                const name = document.createElement("span");
                name.textContent = area.name;
                const marker = new AMap.Marker({position:[area.longitude,area.latitude], title:area.name,
                    label:{content:name.outerHTML,direction:"top"}});
                marker.on("click", () => send({type:"pick", area:area.id}));
                map.add(marker);
                markers.set(area.id, marker);
            }
            updateSelection();
        } catch {
            send({type:"failed"});
        }
    }

    window.addEventListener("message", event => {
        if (event.source !== parent || event.origin !== origin || !event.data) return;
        if (event.data.type === "select") {
            picked = event.data.area;
            point = event.data.point;
            updateSelection();
        }
        if (event.data.type !== "init" || loading) return;
        loading = true;
        const {config, areas} = event.data;
        picked = event.data.picked;
        point = event.data.point;
        window._AMapSecurityConfig = {serviceHost:origin + "/_AMapService"};
        const script = document.createElement("script");
        script.src = "https://webapi.amap.com/maps?" + new URLSearchParams({v:"2.0", key:config.key});
        script.onload = () => mount(areas, config.center);
        script.onerror = () => send({type:"failed"});
        document.head.append(script);
    });
})();
