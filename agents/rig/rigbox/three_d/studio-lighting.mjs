// Shared presentation only: no asset loading, material edits or configuration rules.
import * as THREE from 'three';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';

// Three r160's WebGLState owns four fallback textures that renderer.dispose()
// leaves allocated. Resolve them through the pinned renderer's texture binding
// API before disposal, so replacing a model can safely reuse the same context.
export function disposeStudioRenderer(renderer, loseContext = false) {
  const gl = renderer.getContext(), fallback = new Set();
  if (!gl.isContextLost()) {
    renderer.state.activeTexture(gl.TEXTURE0);
    const bindings = [[gl.TEXTURE_2D, gl.TEXTURE_BINDING_2D], [gl.TEXTURE_CUBE_MAP, gl.TEXTURE_BINDING_CUBE_MAP]];
    if (renderer.capabilities.isWebGL2) bindings.push([gl.TEXTURE_2D_ARRAY, gl.TEXTURE_BINDING_2D_ARRAY], [gl.TEXTURE_3D, gl.TEXTURE_BINDING_3D]);
    for (const [type, binding] of bindings) {
      renderer.state.bindTexture(type, null);
      const texture = gl.getParameter(binding);
      if (texture) fallback.add(texture);
    }
  }
  renderer.dispose();
  for (const texture of fallback) gl.deleteTexture(texture);
  if (loseContext) renderer.forceContextLoss();
}

export function studioLighting(renderer, scene, invalidate = () => {}) {
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  // Camera orbit does not change the contact shadow. Redraw it only when
  // object transforms change, after fitting or after context restoration.
  renderer.shadowMap.autoUpdate = false;
  const rig = new THREE.Group();
  const key = new THREE.DirectionalLight('#fff2df', 2.4);
  const fill = new THREE.DirectionalLight('#dfebff', 0.7);
  const rim = new THREE.DirectionalLight('#ffffff', 1.8);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.radius = 3;
  key.shadow.bias = -0.0002;
  const depth = new THREE.MeshDepthMaterial({depthPacking: THREE.RGBADepthPacking});
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({opacity: 0.16}));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  rig.add(key, fill, rim, key.target, fill.target, rim.target, floor);
  scene.add(rig);
  const meshes = new Map();
  let environment, lost = false, disposed = false;
  function environmentMap() {
    const room = new RoomEnvironment();
    const pmrem = new THREE.PMREMGenerator(renderer);
    try {
      environment?.dispose();
      environment = pmrem.fromScene(room, 0.04);
      scene.environment = environment.texture;
      renderer.shadowMap.needsUpdate = true;
    } finally { room.dispose(); pmrem.dispose(); }
  }
  const contextLost = (event) => { event.preventDefault(); lost = true; invalidate(); };
  const contextRestored = () => {
    if (disposed) return;
    lost = false;
    environmentMap();
    invalidate();
  };
  function dispose() {
    if (disposed) return;
    disposed = true;
    renderer.domElement.removeEventListener('webglcontextlost', contextLost);
    renderer.domElement.removeEventListener('webglcontextrestored', contextRestored);
    scene.remove(rig);
    if (scene.environment === environment?.texture) scene.environment = null;
    environment?.dispose(); key.shadow.dispose(); depth.dispose();
    floor.geometry.dispose(); floor.material.dispose();
    for (const [mesh, prior] of meshes) Object.assign(mesh, prior);
    meshes.clear();
  }
  try { environmentMap(); } catch (error) { dispose(); throw error; }
  renderer.domElement.addEventListener('webglcontextlost', contextLost);
  renderer.domElement.addEventListener('webglcontextrestored', contextRestored);
  return {
    get lost() { return lost; },
    updateShadow() { renderer.shadowMap.needsUpdate = true; },
    fit(objects) {
      const bounds = new THREE.Box3();
      for (const object of objects) {
        bounds.expandByObject(object);
        object.traverse(mesh => {
          if (!mesh.isMesh || meshes.has(mesh)) return;
          meshes.set(mesh, {castShadow: mesh.castShadow, receiveShadow: mesh.receiveShadow, customDepthMaterial: mesh.customDepthMaterial});
          mesh.castShadow = mesh.receiveShadow = true;
          mesh.customDepthMaterial = depth;
        });
      }
      if (bounds.isEmpty()) return;
      const centre = bounds.getCenter(new THREE.Vector3());
      const extent = Math.max(...bounds.getSize(new THREE.Vector3()).toArray(), 0.01);
      for (const [light, position] of [[key, [3, 5, 3]], [fill, [-3, 2, 2]], [rim, [-1, 4, -3]]]) {
        light.position.copy(centre).addScaledVector(new THREE.Vector3(...position), extent);
        light.target.position.copy(centre);
      }
      floor.position.set(centre.x, bounds.min.y - extent * 0.003, centre.z);
      floor.scale.setScalar(extent * 20);
      Object.assign(key.shadow.camera, {left: -3 * extent, right: 3 * extent, top: 3 * extent, bottom: -3 * extent, near: extent * 0.05, far: extent * 12});
      key.shadow.camera.updateProjectionMatrix();
      key.shadow.normalBias = extent * 0.0025;
      renderer.shadowMap.needsUpdate = true;
    },
    ground(visible) { floor.visible = visible; },
    detach() { scene.remove(rig); },
    attach() { if (!disposed) scene.add(rig); },
    dispose,
  };
}
