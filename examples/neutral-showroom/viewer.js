import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// This preview only constructs these ordinary objects; it accepts no asset URLs.
export function createShowroom(host, onUnavailable, { describedBy = 'keyboard-help' } = {}) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#e9e6df');
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 30);
  const geometries = new Set();
  const materials = new Set();
  let renderer, controls, observer, environment, key, frame = 0, disposed = false;
  const objects = new THREE.Group();
  scene.add(objects);
  const material = (properties) => {
    const result = new THREE.MeshStandardMaterial(properties);
    materials.add(result);
    return result;
  };
  function mesh(geometry, surface, x, y, z, parent = objects) {
    geometries.add(geometry);
    const item = new THREE.Mesh(geometry, surface);
    item.position.set(x, y, z);
    item.castShadow = parent === objects;
    item.customDepthMaterial = depth;
    item.receiveShadow = true;
    parent.add(item);
    return item;
  }
  const invalidate = () => {
    if (!disposed && !frame) frame = requestAnimationFrame(() => {
      frame = 0;
      renderer.render(scene, camera);
    });
  };
  const resize = () => {
    const { width, height } = host.getBoundingClientRect();
    if (!width || !height || disposed) return;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    // Keep both fixtures framed when the viewport narrows.
    camera.fov = width < height ? 46 : 34;
    camera.updateProjectionMatrix();
    invalidate();
  };
  const contextLost = (event) => {
    event.preventDefault();
    dispose();
    onUnavailable();
  };
  function clearObject() {
    for (const child of [...objects.children]) {
      child.geometry.dispose();
      geometries.delete(child.geometry);
      objects.remove(child);
    }
  }
  function reset() {
    if (disposed) return;
    objects.rotation.y = 0;
    camera.position.set(3.5, 2.6, 4.5);
    controls.target.set(0, 0.95, 0);
    controls.update();
    invalidate();
  }
  function zoom(factor) {
    if (disposed) return;
    const offset = camera.position.clone().sub(controls.target);
    const distance = THREE.MathUtils.clamp(offset.length() * factor, controls.minDistance, controls.maxDistance);
    camera.position.copy(controls.target).add(offset.setLength(distance));
    controls.update();
    invalidate();
  }
  function keydown(event) {
    if (disposed || event.altKey || event.ctrlKey || event.metaKey) return;
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '+', '=', '-', 'Home'].includes(event.key)) return;
    event.preventDefault();
    // One deliberate step per key press, without inertia or repeated-key animation.
    if (event.repeat) return;
    if (event.key === 'Home') return reset();
    if (event.key === '+' || event.key === '=') return zoom(0.9);
    if (event.key === '-') return zoom(1 / 0.9);
    const orbit = new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
    const step = Math.PI / 12;
    if (event.key === 'ArrowLeft') orbit.theta -= step;
    if (event.key === 'ArrowRight') orbit.theta += step;
    if (event.key === 'ArrowUp') orbit.phi -= step;
    if (event.key === 'ArrowDown') orbit.phi += step;
    orbit.phi = THREE.MathUtils.clamp(orbit.phi, 0.1, controls.maxPolarAngle);
    camera.position.copy(controls.target).add(new THREE.Vector3().setFromSpherical(orbit));
    controls.update();
    invalidate();
  }
  function select(name) {
    if (!['lamp', 'chair'].includes(name)) throw new Error('Unknown neutral fixture');
    if (disposed) return;
    renderer.domElement.setAttribute('aria-label', `${name === 'lamp' ? 'Table lamp' : 'Lounge chair'} 3D preview`);
    clearObject();
    if (name === 'lamp') {
      mesh(new THREE.CylinderGeometry(0.48, 0.5, 0.12, 64), metal, 0, 0.06, 0);
      mesh(new THREE.CylinderGeometry(0.045, 0.045, 1.4, 32), metal, 0, 0.8, 0);
      mesh(new THREE.CylinderGeometry(0.36, 0.68, 0.65, 64, 1, true), shade, 0, 1.72, 0);
      mesh(new THREE.SphereGeometry(0.14, 24, 16), bulb, 0, 1.6, 0);
    } else {
      mesh(new THREE.BoxGeometry(1.15, 0.17, 1.1), upholstery, 0, 0.92, 0);
      const back = mesh(new THREE.BoxGeometry(1.15, 0.95, 0.15), upholstery, 0, 1.48, -0.46);
      back.rotation.x = -0.08;
      for (const x of [-0.43, 0.43]) for (const z of [-0.4, 0.4]) {
        mesh(new THREE.CylinderGeometry(0.045, 0.065, 0.85, 24), wood, x, 0.425, z);
      }
    }
    reset();
  }
  function dispose() {
    if (disposed) return;
    disposed = true;
    cancelAnimationFrame(frame);
    frame = 0;
    observer?.disconnect();
    window.removeEventListener('resize', resize);
    controls?.removeEventListener('change', invalidate);
    controls?.dispose();
    renderer?.domElement.removeEventListener('webglcontextlost', contextLost);
    renderer?.domElement.removeEventListener('keydown', keydown);
    geometries.forEach((item) => item.dispose());
    materials.forEach((item) => item.dispose());
    geometries.clear();
    materials.clear();
    scene.environment = null;
    environment?.dispose();
    key?.shadow.dispose();
    scene.clear();
    renderer?.dispose();
    renderer?.forceContextLoss();
    renderer?.domElement.remove();
  }
  let metal, shade, bulb, upholstery, wood, depth;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.domElement.tabIndex = 0;
    renderer.domElement.setAttribute('role', 'img');
    renderer.domElement.setAttribute('aria-describedby', describedBy);
    renderer.domElement.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown + - Home');
    host.append(renderer.domElement);
    renderer.domElement.addEventListener('webglcontextlost', contextLost);
    renderer.domElement.addEventListener('keydown', keydown);
    const room = new RoomEnvironment();
    const pmrem = new THREE.PMREMGenerator(renderer);
    try {
      environment = pmrem.fromScene(room, 0.04);
      scene.environment = environment.texture;
    } finally {
      room.dispose();
      pmrem.dispose();
    }
    depth = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
    materials.add(depth);
    metal = material({ color: '#bcb4a2', metalness: 0.85, roughness: 0.27 });
    shade = material({ color: '#f0dfbe', roughness: 0.85, side: THREE.DoubleSide });
    bulb = material({ color: '#fff3d0', emissive: '#fff0c2', emissiveIntensity: 0.25 });
    upholstery = material({ color: '#658478', roughness: 0.88 });
    wood = material({ color: '#7c5033', roughness: 0.55 });
    key = new THREE.DirectionalLight('#fff2df', 2.4);
    key.position.set(3, 5, 3);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    Object.assign(key.shadow.camera, { left: -3, right: 3, top: 3, bottom: -3, near: 0.5, far: 12 });
    key.shadow.normalBias = 0.025;
    key.shadow.bias = -0.0002;
    key.shadow.radius = 3;
    const fill = new THREE.DirectionalLight('#dfebff', 0.7);
    fill.position.set(-3, 2, 2);
    const rim = new THREE.DirectionalLight('#ffffff', 1.8);
    rim.position.set(-1, 4, -3);
    scene.add(key, fill, rim);
    // A restrained shadow receiver grounds the fixture without a reflective stage.
    const shadow = new THREE.ShadowMaterial({ opacity: 0.16 });
    materials.add(shadow);
    const floor = mesh(new THREE.PlaneGeometry(200, 200), shadow, 0, -0.003, 0, scene);
    floor.rotation.x = -Math.PI / 2;
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enablePan = false;
    controls.minDistance = 3;
    controls.maxDistance = 8;
    controls.maxPolarAngle = Math.PI / 2 - 0.06;
    controls.addEventListener('change', invalidate);
    observer = new ResizeObserver(resize);
    observer.observe(host);
    window.addEventListener('resize', resize);
    select('lamp');
    resize();
    return {
      select, reset, dispose, zoom, resize,
      rotate() { if (!disposed) { objects.rotation.y += Math.PI / 8; invalidate(); } },
    };
  } catch (error) {
    dispose();
    throw error;
  }
}
