const SVG_NS = "http://www.w3.org/2000/svg";
const DEG = Math.PI / 180;
const CENTER = 340;
const RADIUS = 228;
const TILT = 25 * DEG;
const INITIAL_LONGITUDE = 116 * DEG;
const ROTATION_SPEED = 2 * DEG;
// Redraw the dot field only after the globe has turned this far; signals still move every frame.
const SURFACE_STEP = 0.08 * DEG;
const TOKENS = getComputedStyle(document.documentElement);
const BLUE = "#6aa4ff";
const ICE = "#d4e6ff";
const LIMB = "#8ab8ff";
const SIGNAL = TOKENS.getPropertyValue("--signal-on-dark").trim() || "#ff8a40";

// An equal-distance spherical sampling of Natural Earth 1:110m land polygons.
// Natural Earth data is in the public domain: https://www.naturalearthdata.com/about/terms-of-use/
const LAND_MASK = "v//n+R8f/z/4wf8fAID//wMAAMD9DwAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIAAAAAAAAAAAAABAAAAAAAAAAAwAAAAAAAAAAAAwAEAAAAAAIAAAAAwAAAAAAAABAIAAIADAAAAAAAAgAAAAOABAAAAAADAgQAAAAAfAAAOAABwfAAAAADgDwCABwAA+D8AAAAAgD8AAD4AAMD/AwAAAAD8AwDwZwAA+D8AAAAAAPwHAPBjAADwPwAAAAAA/A8A8M8AAIA/AAEAAAD4fwCA/wkAAHACAAAAAMD/BwDwHwAAAAAAAAAAAPD/AwD8BwAAgEAAAAAAAPz/AQD+AQAAABwAAAAAAPx/AAD/AwDAlgwAAAAAAP4HAID/AwBgBwAAAAAAAPgPAAD/DwBgDAAAAAAAAPwBAO//DwAAAAAAAAAAgH0AgP//DzAIEAAAAAAAEAAA+P9/AAINAAAAAAAABwAA//8/YOARAAAAAACPAAD4/++Dw0MAAAAAACYCAPD/34/fBwAAAACAAwAA+P/34f8PAAAAAPgAAAD+f+///wEAAADgbwAA+P/v//8BAAAA8H8AAPiA//9/AgAAgP8HAAAD/v//EAAAgP8PAGDQ7/+fCAAA+P8AgNPQ//8DAADw/wEA7uz//wUAgP9fAPz///8DAID/PwD+//9/AAD/ewDw//8/AoR/DkD6//8I7B8BwPz/f8H/gQD9///7v9y4///znxyM/x/4HIBfAOcADkBPAIAGAAAA";

const stations = [
    { lat: 30.27, lon: 120.15, color: SIGNAL, primary: true },
    { lat: 39.90, lon: 116.41 },
    { lat: 22.54, lon: 114.06 },
    { lat: 35.68, lon: 139.69, color: ICE },
    { lat: 1.35, lon: 103.82 },
    { lat: 12.97, lon: 77.59 },
    { lat: 25.20, lon: 55.27, color: SIGNAL },
    { lat: 51.51, lon: -0.13, color: ICE },
    { lat: -33.87, lon: 151.21, color: ICE },
    { lat: 37.77, lon: -122.42 },
    { lat: 40.71, lon: -74.01, color: SIGNAL },
    { lat: -23.55, lon: -46.63 },
    { lat: -26.20, lon: 28.05 },
    { lat: 52.52, lon: 13.40 },
].map(({ lat, lon, ...station }) => ({ ...station, point: spherical(lat, lon) }));

const connections = [
    [0, 1], [0, 2], [0, 3], [0, 4], [0, 5], [0, 8], [2, 4], [3, 9],
    [4, 6], [5, 6], [6, 7], [6, 12], [7, 10], [7, 13], [9, 10], [10, 11],
];

function spherical(latitude, longitude) {
    const lat = latitude * DEG;
    const lon = longitude * DEG;
    return {
        x: Math.cos(lat) * Math.sin(lon),
        y: Math.sin(lat),
        z: Math.cos(lat) * Math.cos(lon),
    };
}

function readSurfacePoints() {
    const mask = atob(LAND_MASK);
    const points = [];
    let bit = 0;
    for (let latitude = -87, row = 0; latitude <= 87; latitude += 3, row++) {
        const columns = Math.max(1, Math.round(120 * Math.cos(latitude * DEG)));
        for (let column = 0; column < columns; column++, bit++) {
            const longitude = -180 + (column + (row % 2) / 2) * 360 / columns;
            const land = Boolean(mask.charCodeAt(bit >> 3) & (1 << (bit & 7)));
            points.push({ ...spherical(latitude, longitude), land });
        }
    }
    return points;
}

function append(parent, name, attributes) {
    const element = document.createElementNS(SVG_NS, name);
    for (const [key, value] of Object.entries(attributes)) {
        element.setAttribute(key, value);
    }
    parent.append(element);
    return element;
}

function dotPath(parent, color, diameter, opacity) {
    return append(parent, "path", {
        fill: "none", stroke: color, "stroke-width": diameter, "stroke-opacity": opacity, "stroke-linecap": "round",
    });
}

function dot(x, y) {
    return "M" + pair(x, y) + "h.01";
}

function dottedOrbit(parent, radiusX, radiusY, rotation, spacing, diameter, opacity, color = BLUE) {
    const dots = dotPath(parent, color, diameter, opacity);
    const positions = [];
    for (let angle = 0; angle < 360; angle += spacing) {
        positions.push(dot(CENTER + radiusX * Math.cos(angle * DEG), CENTER + radiusY * Math.sin(angle * DEG)));
    }
    dots.setAttribute("transform", "rotate(" + rotation + " 340 340)");
    dots.setAttribute("d", positions.join(""));
}

function drawFrame(svg) {
    const atmosphere = append(svg, "g", { "pointer-events": "none" });
    dottedOrbit(atmosphere, 249, 249, 0, 4.5, 1.3, 0.27);
    dottedOrbit(atmosphere, 276, 174, -29, 4, 1.35, 0.24);
    // A brighter ring of dots on the limb keeps the sphere's outline readable at small sizes.
    dottedOrbit(atmosphere, RADIUS + 1.6, RADIUS + 1.6, 0, 2, 1.3, 0.46, LIMB);
    for (const angle of [12, 142, 238, 312]) {
        append(atmosphere, "circle", {
            cx: CENTER + 249 * Math.cos(angle * DEG), cy: CENTER + 249 * Math.sin(angle * DEG),
            r: angle === 312 ? 2.25 : 1.65, fill: angle === 312 ? SIGNAL : BLUE, "fill-opacity": 0.84,
        });
    }
    const surface = append(svg, "g", { "pointer-events": "none" });
    const ocean = [
        dotPath(surface, "#6397e9", 1.15, 0.3),
        dotPath(surface, "#6397e9", 1.35, 0.39),
        dotPath(surface, "#6ca5f7", 1.55, 0.45),
        dotPath(surface, "#74aeff", 1.75, 0.51),
    ];
    const land = [
        dotPath(surface, BLUE, 1.6, 0.50),
        dotPath(surface, "#82b2ff", 2.0, 0.72),
        dotPath(surface, "#9ac5ff", 2.4, 0.89),
        dotPath(surface, "#b7d5ff", 2.75, 0.96),
    ];
    const network = append(svg, "g", { "pointer-events": "none", fill: "none" });
    const routeGroup = append(network, "g", {});
    const stationGroup = append(network, "g", {});
    const hitArea = append(svg, "circle", {
        cx: CENTER, cy: CENTER, r: RADIUS + 6, fill: "transparent", "aria-hidden": "true",
    });
    return { ocean, land, routeGroup, stationGroup, hitArea };
}

function buildArc(from, to) {
    const angularDistance = Math.acos(Math.min(1, from.x * to.x + from.y * to.y + from.z * to.z));
    const divisor = Math.sin(angularDistance);
    const height = Math.min(0.28, 0.065 + angularDistance * 0.12);
    return Array.from({ length: 33 }, (_, index) => {
        const fraction = index / 32;
        const loft = 1 + height * Math.sin(fraction * Math.PI);
        const first = loft * Math.sin((1 - fraction) * angularDistance) / divisor;
        const last = loft * Math.sin(fraction * angularDistance) / divisor;
        return { x: from.x * first + to.x * last, y: from.y * first + to.y * last, z: from.z * first + to.z * last };
    });
}

function pair(x, y) {
    return Math.round(x * 10) / 10 + " " + Math.round(y * 10) / 10;
}

function coordinates() {
    return { x: 0, y: 0, depth: 0 };
}

function makeProjector() {
    const tiltSin = Math.sin(TILT);
    const tiltCos = Math.cos(TILT);
    let spinSin;
    let spinCos;

    return {
        setSpin(angle) {
            spinSin = Math.sin(angle);
            spinCos = Math.cos(angle);
        },
        project(point, output) {
            const rotatedZ = point.z * spinCos - point.x * spinSin;
            output.x = CENTER + RADIUS * (point.x * spinCos + point.z * spinSin);
            output.y = CENTER - RADIUS * (point.y * tiltCos - rotatedZ * tiltSin);
            output.depth = rotatedZ * tiltCos + point.y * tiltSin;
        },
    };
}

function sphereVisible(point) {
    return point.depth >= 0 || (point.x - CENTER) ** 2 + (point.y - CENTER) ** 2 > RADIUS ** 2;
}

function place(element, point) {
    element.setAttribute("transform", "translate(" + pair(point.x, point.y) + ")");
}

export function mountEntryGlobe(svg, { reducedMotion = false, isPaused = () => false } = {}) {
    svg.replaceChildren();
    const { ocean, land, routeGroup, stationGroup, hitArea } = drawFrame(svg);
    const surfacePoints = readSurfacePoints();
    const { setSpin, project } = makeProjector();
    const position = coordinates();
    const arcPosition = coordinates();
    const pointPositions = stations.map(() => coordinates());
    const stationGraphics = stations.map((station) => {
        const color = station.color || BLUE;
        const marker = append(stationGroup, "g", {});
        const halo = append(marker, "g", { opacity: 0.52 });
        append(marker, "circle", { r: station.primary ? 2.75 : 1.9, fill: station.primary ? "#ffe1c6" : color });
        const gap = station.primary ? 45 : 90;
        const radius = station.primary ? 10 : 5.5;
        for (let angle = 0; angle < 360; angle += gap) {
            append(halo, "circle", {
                cx: radius * Math.cos(angle * DEG), cy: radius * Math.sin(angle * DEG),
                r: station.primary ? 1.15 : 0.65, fill: color,
            });
        }
        return { marker, halo, primary: station.primary };
    });
    const routes = connections.map(([from, to], index) => {
        const color = index === 3 || index === 5 ? "#ffb87f" : "#83b9ff";
        const group = append(routeGroup, "g", { opacity: 0 });
        const line = dotPath(group, color, index < 6 ? 1.9 : 1.45, index < 6 ? 0.72 : 0.52);
        const packet = append(group, "circle", {
            fill: index === 3 || index === 5 ? SIGNAL : ICE, r: 2.5, opacity: 0,
        });
        return {
            from, to, points: buildArc(stations[from].point, stations[to].point),
            group, line, packet, amount: 0, limit: 0, phase: (index * 0.371) % 1,
        };
    });

    let spin = -INITIAL_LONGITUDE;
    let inertia = 0;
    let activePointer = null;
    let frameId = 0;
    let running = false;
    let lastFrame = null;
    let elapsed = 0;
    let surfaceSpin = null;
    let surfaceWait = 0;
    const events = new AbortController();

    // The dot field, station markers and route lines only change when the globe turns.
    function paintSurface(delta) {
        setSpin(spin);
        const landDots = ["", "", "", ""];
        const oceanDots = ["", "", "", ""];
        for (const point of surfacePoints) {
            project(point, position);
            if (position.depth <= 0.038) continue;
            const tier = position.depth > 0.72 ? 3 : position.depth > 0.48 ? 2 : position.depth > 0.22 ? 1 : 0;
            const dots = point.land ? landDots : oceanDots;
            dots[tier] += dot(position.x, position.y);
        }
        for (let index = 0; index < land.length; index++) {
            land[index].setAttribute("d", landDots[index]);
            ocean[index].setAttribute("d", oceanDots[index]);
        }
        for (let index = 0; index < stations.length; index++) {
            const point = pointPositions[index];
            project(stations[index].point, point);
            const { marker } = stationGraphics[index];
            marker.setAttribute("opacity", Math.max(0, Math.min(1, (point.depth - 0.02) * 4)));
            place(marker, point);
        }
        for (const route of routes) {
            const minimumDepth = Math.min(pointPositions[route.from].depth, pointPositions[route.to].depth);
            const target = Math.max(0, Math.min(1, (minimumDepth - 0.015) * 5.5));
            route.amount += (target - route.amount) * Math.min(1, delta * 3.8);
            route.group.setAttribute("opacity", route.amount.toFixed(3));
            if (route.amount < 0.015) {
                route.limit = 0;
                continue;
            }
            let dots = "";
            let lastX = -1000;
            let lastY = -1000;
            route.limit = Math.min(route.points.length, Math.ceil(route.points.length * (0.15 + route.amount)));
            for (let index = 0; index < route.limit; index++) {
                project(route.points[index], arcPosition);
                if (sphereVisible(arcPosition) && (arcPosition.x - lastX) ** 2 + (arcPosition.y - lastY) ** 2 > 22) {
                    lastX = arcPosition.x;
                    lastY = arcPosition.y;
                    dots += dot(lastX, lastY);
                }
            }
            route.line.setAttribute("d", dots);
        }
        surfaceSpin = spin;
        surfaceWait = 0;
    }

    // The Hangzhou pulse and the travelling signals are small and move every frame.
    function paintSignals() {
        setSpin(spin);
        for (let index = 0; index < stations.length; index++) {
            const { halo, primary } = stationGraphics[index];
            if (!primary) continue;
            const scale = (elapsed % 2.7) / 2.7;
            halo.setAttribute("transform", "scale(" + (1 + scale * 1.2) + ")");
            halo.setAttribute("opacity", Math.sin(Math.PI * scale) * 0.68);
        }
        for (const route of routes) {
            if (route.limit === 0) {
                route.packet.setAttribute("opacity", 0);
                continue;
            }
            const location = ((elapsed * (0.25 + route.phase * 0.17) + route.phase) % 1) * (route.points.length - 1);
            const index = Math.floor(location);
            project(route.points[index], position);
            project(route.points[index + 1], arcPosition);
            const progress = location - index;
            position.x += (arcPosition.x - position.x) * progress;
            position.y += (arcPosition.y - position.y) * progress;
            position.depth += (arcPosition.depth - position.depth) * progress;
            place(route.packet, position);
            const visible = location < route.limit && sphereVisible(position);
            route.packet.setAttribute("opacity", visible ? route.amount ** 2 * Math.sin(Math.PI * location / 32) : 0);
        }
    }

    function paint(delta, force = false) {
        surfaceWait += delta;
        if (force || surfaceSpin === null || Math.abs(spin - surfaceSpin) >= SURFACE_STEP) paintSurface(surfaceWait);
        if (!reducedMotion) paintSignals();
    }

    function animate(time) {
        const delta = lastFrame === null ? 0 : Math.min((time - lastFrame) / 1000, 0.045);
        lastFrame = time;
        if (isPaused() && !activePointer) {
            // Paused: stop scheduling frames until wake() is called again.
            running = false;
            inertia = 0;
            return;
        }
        elapsed += delta;
        if (!activePointer) {
            spin += (inertia - ROTATION_SPEED) * delta;
            inertia *= Math.exp(-3.7 * delta);
        }
        paint(delta);
        frameId = requestAnimationFrame(animate);
    }

    function wake() {
        if (running || reducedMotion || isPaused()) return;
        running = true;
        lastFrame = null;
        frameId = requestAnimationFrame(animate);
    }

    const listener = { signal: events.signal };
    svg.addEventListener("keydown", (event) => {
        if (event.key === "ArrowLeft") spin -= 12 * DEG;
        else if (event.key === "ArrowRight") spin += 12 * DEG;
        else if (event.key === "Home") spin = -INITIAL_LONGITUDE;
        else return;
        event.preventDefault();
        inertia = 0;
        paint(1, true);
    }, listener);
    hitArea.style.cursor = "grab";
    svg.style.touchAction = "pan-y";
    hitArea.addEventListener("pointerdown", (event) => {
        if (activePointer || event.button !== 0) return;
        activePointer = { id: event.pointerId, x: event.clientX, time: performance.now() };
        inertia = 0;
        hitArea.setPointerCapture(event.pointerId);
        hitArea.style.cursor = "grabbing";
    }, listener);
    hitArea.addEventListener("pointermove", (event) => {
        if (activePointer?.id !== event.pointerId) return;
        const now = performance.now();
        const width = Math.max(1, svg.getBoundingClientRect().width);
        const rotation = (event.clientX - activePointer.x) / width * 3.3;
        spin += rotation;
        const velocity = rotation / Math.max(0.01, (now - activePointer.time) / 1000);
        inertia = Math.max(-3.5, Math.min(3.5, velocity));
        activePointer.x = event.clientX;
        activePointer.time = now;
        if (!running) paint(1, true);
    }, listener);
    const release = (event) => {
        if (activePointer?.id !== event.pointerId) return;
        if (event.type === "pointercancel" || performance.now() - activePointer.time > 90) inertia = 0;
        activePointer = null;
        hitArea.style.cursor = "grab";
    };
    for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
        hitArea.addEventListener(event, release, listener);
    }
    paint(1, true);
    wake();
    return {
        wake,
        stop() {
            cancelAnimationFrame(frameId);
            running = false;
            events.abort();
        },
    };
}
