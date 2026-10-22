import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { KTX2Loader } from "three/addons/loaders/KTX2Loader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";

export async function createStage(canvas, models, payloads, reducedMotion) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio || 1, 2));
  renderer.setClearColor(globalThis.getComputedStyle(canvas).getPropertyValue("--rig-canvas").trim() || "#f4f6fb");
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x536177, 3));
  const light = new THREE.DirectionalLight(0xffffff, 4); light.position.set(1, 2, 3); scene.add(light);
  const camera = new THREE.PerspectiveCamera(35, 1, 0.001, 20); camera.position.set(0.42, 0.28, 0.55);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false; controls.minDistance = 0.2; controls.maxDistance = 2;
  const manager = new THREE.LoadingManager();
  // GLBs must be self-contained, even if a future API accidentally admits a URI.
  manager.setURLModifier((url) => {
    // GLTFLoader creates blob URLs for embedded buffer-view images. These are
    // local decoded bytes, not external resources; the API rejects all GLB URIs.
    if (url.startsWith("blob:")) return url;
    throw new Error("External model resources are not allowed");
  });
  const loader = new GLTFLoader(manager); loader.setMeshoptDecoder(MeshoptDecoder);
  const textures = new KTX2Loader().setTranscoderPath(new globalThis.URL("basis/", import.meta.url).href).detectSupport(renderer);
  loader.setKTX2Loader(textures);
  const objects = [];
  const transform = (a) => new THREE.Matrix4().compose(
    new THREE.Vector3(...a.position_mm).multiplyScalar(0.001),
    new THREE.Quaternion(...a.quaternion), new THREE.Vector3(1,1,1));
  try {
    for (let index = 0; index < models.length; index++) {
      const model = models[index];
      const gltf = await loader.parseAsync(payloads[index], "");
      const object = gltf.scene;
      let origin = new THREE.Vector3();
      let direction = new THREE.Vector3();
      if (model.mount) {
        const matrix = transform(model.mount.parent_anchor).multiply(transform(model.mount.part_anchor).invert());
        matrix.decompose(object.position, object.quaternion, object.scale);
        origin = object.position.clone();
        direction = new THREE.Vector3(...model.mount.parent_anchor.position_mm).normalize();
        if (direction.lengthSq() === 0) direction.set(0, 1, 0);
      }
      scene.add(object); objects.push({ object, origin, direction, role: model.role });
      // Private retailer review only; shopper assemblies never set this field.
      for (const anchor of Object.values(model.review_anchors || {})) {
        const axes = new THREE.AxesHelper(0.025);
        axes.position.fromArray(anchor.position_mm).multiplyScalar(0.001);
        axes.quaternion.fromArray(anchor.quaternion);
        axes.material.depthTest = false; axes.renderOrder = 10; scene.add(axes);
      }
    }
  } catch (error) {
    controls.dispose(); textures.dispose(); renderer.dispose(); throw error;
  }
  const render = () => renderer.render(scene, camera);
  const resize = () => {
    const { width, height } = canvas.getBoundingClientRect();
    if (width && height) { renderer.setSize(width, height, false); camera.aspect = width / height; camera.updateProjectionMatrix(); render(); }
  };
  const observer = new globalThis.ResizeObserver(resize); observer.observe(canvas);
  controls.addEventListener("change", render); resize();
  let spin = false, destroyed = false, last = 0, frame = 0;
  const tick = (now) => {
    if (destroyed) return;
    if (spin && !reducedMotion) {
      camera.position.applyAxisAngle(new THREE.Vector3(0,1,0), Math.min((now - last) / 1000, 0.05) * 0.18);
      controls.update(); render();
    }
    last = now; frame = globalThis.requestAnimationFrame(tick);
  };
  frame = globalThis.requestAnimationFrame(tick);
  return {
    explode(value) { for (const item of objects) item.object.position.copy(item.origin).addScaledVector(item.direction, value ? 0.12 : 0); render(); },
    rotate(amount) { camera.position.applyAxisAngle(new THREE.Vector3(0,1,0), amount); controls.update(); render(); },
    zoom(factor) { const distance = THREE.MathUtils.clamp(camera.position.length() * factor, 0.2, 2); camera.position.setLength(distance); controls.update(); render(); },
    attract(value) { spin = value; },
    reduced(value) { reducedMotion = value; },
    positions() { return objects.map((item) => ({ role: item.role, position: item.object.position.toArray() })); },
    dispose(loseContext = true) {
      destroyed = true; globalThis.cancelAnimationFrame(frame); observer.disconnect(); controls.dispose();
      scene.traverse((obj) => {
        obj.geometry?.dispose();
        for (const material of (Array.isArray(obj.material) ? obj.material : [obj.material])) {
          if (!material) continue;
          for (const value of Object.values(material)) if (value?.isTexture) value.dispose();
          material.dispose();
        }
      });
      textures.dispose(); renderer.dispose(); if (loseContext) renderer.forceContextLoss();
    },
  };
}
