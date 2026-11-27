import * as THREE from "three";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {CSS2DObject, CSS2DRenderer} from "three/addons/renderers/CSS2DRenderer.js";

function fitOverview(camera, position, target, bounds, padding) {
    const back = position.clone().sub(target);
    let distance = back.length();
    back.normalize();
    const right = new THREE.Vector3().crossVectors(camera.up, back);
    if (right.lengthSq() < 1e-8) {
        back.z += 0.025;
        back.normalize();
        right.crossVectors(camera.up, back);
    }
    right.normalize();
    const up = new THREE.Vector3().crossVectors(back, right);
    const height = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * padding;
    const width = height * camera.aspect;
    const corner = new THREE.Vector3();
    for (const x of [bounds.min.x, bounds.max.x]) {
        for (const y of [bounds.min.y, bounds.max.y]) {
            for (const z of [bounds.min.z, bounds.max.z]) {
                corner.set(x, y, z).sub(target);
                const depth = corner.dot(back);
                distance = Math.max(distance, depth + Math.abs(corner.dot(right)) / width,
                    depth + Math.abs(corner.dot(up)) / height);
            }
        }
    }
    return back.multiplyScalar(distance).add(target);
}

function placeLabels(groups, host, toolbar, selected) {
    const frame = host.getBoundingClientRect();
    const used = [toolbar.getBoundingClientRect()];
    const order = [...groups].sort(([a, first], [b, second]) =>
        Number(b === selected) - Number(a === selected) || first.priority - second.priority);
    const candidates = order.map(([, marker]) => ({button:marker.button, box:marker.button.getBoundingClientRect()}));
    for (const {button, box} of candidates) {
        const inside = box.width && box.left >= frame.left + 4 && box.right <= frame.right - 4
            && box.top >= frame.top + 4 && box.bottom <= frame.bottom - 4;
        const clear = inside && used.every(other => box.right + 4 < other.left || box.left - 4 > other.right
            || box.bottom + 3 < other.top || box.top - 3 > other.bottom);
        button.style.visibility = clear ? "" : "hidden";
        if (clear) used.push(box);
    }
}

export async function mountModel(host, model, areas, onSelect) {
    host.innerHTML = '<p class="scene-loading">正在载入 3D 校园…</p>';
    const gltf = await new GLTFLoader().loadAsync(model.url);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#e9eef5");
    scene.add(gltf.scene);
    const bounds = new THREE.Box3().setFromObject(gltf.scene);
    const radius = bounds.getSize(new THREE.Vector3()).length() / 2;
    if (!Number.isFinite(radius) || radius <= 0) throw new Error("Empty campus model");
    const center = bounds.getCenter(new THREE.Vector3());
    const positionOf = id => {
        const point = model.points.find(entry => entry.area_id === id);
        if (!point) return null;
        if ([point.x,point.y,point.z].every(Number.isFinite)) return new THREE.Vector3(point.x,point.y,point.z);
        const node = point.node && gltf.scene.getObjectByName(point.node);
        if (!node) return null;
        const box = new THREE.Box3().setFromObject(node);
        return box.isEmpty() ? null : box.getCenter(new THREE.Vector3());
    };
    const west = positionOf("west-gate");
    const zhengxin = positionOf("zhengxin");
    const approach = west && zhengxin ? west.clone().sub(zhengxin).setY(0) : null;
    const aim = model.camera.target ? new THREE.Vector3(...model.camera.target) : zhengxin || center;
    const inheritedPosition = approach?.length() > 0 ? west.clone().addScaledVector(approach.normalize(),radius * 0.45).add(new THREE.Vector3(0,radius * 0.48,0)) :
        center.clone().add(new THREE.Vector3(-radius * 1.5, radius * 0.68, radius * 0.18));
    const modelCamera = gltf.cameras.find(item => item.isPerspectiveCamera && item.name === gltf.scene.userData.default_camera);
    const camera = new THREE.PerspectiveCamera(modelCamera?.fov ?? 45, 1, Math.max(0.01, radius / 1000), radius * 20);
    const initial = model.camera.position ? new THREE.Vector3(...model.camera.position) : inheritedPosition;
    if (model.filename === "hdu-shaoxing-campus-v1.glb") {
        initial.lerp(aim, 0.19);
        initial.y += radius * 0.34;
    }
    if (initial.distanceTo(aim) < camera.near) initial.add(new THREE.Vector3(-radius, radius * 0.4, 0));
    camera.position.copy(initial);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x6d7889, 2.1));
    const sun = new THREE.DirectionalLight(0xfff1e0, 2);
    sun.position.copy(center).add(new THREE.Vector3(-radius, radius * 1.6, radius * 0.5));
    scene.add(sun);
    const renderer = new THREE.WebGLRenderer({antialias:true, alpha:false});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const labels = new CSS2DRenderer();
    labels.domElement.className = "scene-labels";
    renderer.domElement.setAttribute("role", "img");
    renderer.domElement.setAttribute("aria-label", "可旋转的校园 3D 地图");
    const bar = document.createElement("div");
    bar.className = "scene-actions";
    bar.innerHTML = '<button type="button" class="button">俯视</button><button type="button" class="button">复位</button><span class="compass" aria-label="北方"><b>▲</b><span>北</span></span>';
    host.replaceChildren(renderer.domElement, labels.domElement, bar);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(aim);
    controls.minDistance = radius * 0.08;
    controls.maxDistance = Math.max(radius * 6, initial.distanceTo(aim) * 1.15);
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.mouseButtons.MIDDLE = THREE.MOUSE.PAN;
    controls.touches.ONE = THREE.TOUCH.ROTATE;
    controls.touches.TWO = THREE.TOUCH.DOLLY_PAN;
    controls.update();
    const compass = bar.querySelector(".compass b");
    const north = model.camera.north || [0,-1];
    const northDirection = new THREE.Vector3(north[0],0,north[1]).normalize();
    const topPosition = center.clone().add(new THREE.Vector3(0,radius * 2.7,0)).addScaledVector(northDirection,-radius * 0.025);
    const selectedMaterials = [];
    const markerGroups = new Map();
    const meshAreas = new Map();
    const targets = [];
    const priorities = {building:0, building_group:0, gate:1, road:2, bridge:3, sports:4};
    let selected;
    let overview = "west";

    for (const point of model.points) {
        const area = areas.find(area => area.id === point.area_id);
        if (!area) continue;
        const original = point.node && gltf.scene.getObjectByName(point.node);
        const meshes = [];
        if (original) original.traverse(object => {
            if (!object.isMesh) return;
            meshes.push(object);
            if (!meshAreas.has(object)) targets.push(object);
            meshAreas.set(object, area.id);
        });
        const positioned = [point.x,point.y,point.z].every(Number.isFinite);
        const box = original && new THREE.Box3().setFromObject(original);
        if (!positioned && (!box || box.isEmpty())) continue;
        const position = positioned ? new THREE.Vector3(point.x, point.y, point.z) : box.getCenter(new THREE.Vector3());
        if (!positioned) position.y = box.max.y + radius * 0.025;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "scene-label";
        button.textContent = area.name;
        button.setAttribute("aria-pressed","false");
        button.onclick = () => onSelect(area.id);
        const label = new CSS2DObject(button);
        label.position.copy(position);
        scene.add(label);
        const priority = area.id === "jingyue" ? 0 : priorities[original?.userData.category] ?? 2;
        markerGroups.set(area.id, {button, meshes, priority});
    }

    function clearHighlight() {
        while (selectedMaterials.length) {
            const {mesh, original, changed} = selectedMaterials.pop();
            mesh.material = original;
            changed.forEach(material => material.dispose());
        }
    }

    function select(id) {
        if (selected === id) return;
        selected = id;
        clearHighlight();
        for (const [area, marker] of markerGroups) marker.button.setAttribute("aria-pressed",String(area === id));
        for (const mesh of markerGroups.get(id)?.meshes || []) {
            const original = mesh.material;
            const changed = (Array.isArray(original) ? original : [original]).map(material => {
                const controlled = material.clone();
                if (controlled.emissive) { controlled.emissive.set("#2f6bff"); controlled.emissiveIntensity = 0.55; }
                else controlled.color?.set("#5b8cff");
                return controlled;
            });
            mesh.material = Array.isArray(original) ? changed : changed[0];
            selectedMaterials.push({mesh, original, changed});
        }
        draw();
    }

    const ray = new THREE.Raycaster();
    let pressed;
    renderer.domElement.addEventListener("mousedown", event => {
        if (event.button === 1) event.preventDefault();
    });
    renderer.domElement.addEventListener("pointerdown", event => {
        pressed = event.isPrimary && event.button === 0 ? [event.clientX,event.clientY] : null;
    });
    renderer.domElement.addEventListener("pointermove", event => {
        if (pressed && Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) > 5) pressed = null;
    });
    renderer.domElement.addEventListener("pointercancel", () => { pressed = null; });
    renderer.domElement.addEventListener("pointerup", event => {
        if (!pressed || Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) > 5) return;
        const rectangle = renderer.domElement.getBoundingClientRect();
        ray.setFromCamera(new THREE.Vector2(
            (event.clientX-rectangle.left)/rectangle.width*2-1,
            1-(event.clientY-rectangle.top)/rectangle.height*2,
        ),camera);
        const hit = ray.intersectObjects(targets,false)[0];
        if (hit) onSelect(meshAreas.get(hit.object));
        pressed = null;
    });

    const [topView, reset] = bar.querySelectorAll("button");
    function showOverview(mode) {
        overview = mode;
        const target = mode === "west" ? aim : center;
        const position = fitOverview(camera, mode === "west" ? initial : topPosition, target, bounds,
            mode === "west" ? 0.96 : 0.88);
        controls.maxDistance = Math.max(controls.maxDistance, position.distanceTo(target) * 1.15);
        controls.target.copy(target);
        camera.position.copy(position);
        controls.update();
    }
    topView.onclick = () => showOverview("top");
    reset.onclick = () => showOverview("west");
    function draw() {
        renderer.render(scene,camera);
        labels.render(scene,camera);
        placeLabels(markerGroups, host, bar, selected);
        const right = new THREE.Vector3(1,0,0).applyQuaternion(camera.quaternion);
        const up = new THREE.Vector3(0,1,0).applyQuaternion(camera.quaternion);
        compass.style.rotate = `${Math.atan2(northDirection.dot(right),northDirection.dot(up)) * 180 / Math.PI}deg`;
    }
    controls.addEventListener("start", () => { overview = null; });
    controls.addEventListener("change",draw);
    const observer = new ResizeObserver(() => {
        const width = Math.max(1,host.clientWidth);
        const height = Math.max(1,host.clientHeight);
        renderer.setSize(width,height);
        labels.setSize(width,height);
        camera.aspect = width/height;
        camera.updateProjectionMatrix();
        if (overview) showOverview(overview);
        draw();
    });
    observer.observe(host);
    return {
        select,
        dispose() {
            observer.disconnect();
            clearHighlight();
            controls.dispose();
            const resources = new Set();
            gltf.scene.traverse(object => {
                if (!object.isMesh) return;
                resources.add(object.geometry);
                for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
                    resources.add(material);
                    Object.values(material).forEach(value => { if (value?.isTexture) resources.add(value); });
                }
            });
            resources.forEach(resource => resource.dispose());
            renderer.dispose();
            renderer.forceContextLoss();
        },
    };
}
