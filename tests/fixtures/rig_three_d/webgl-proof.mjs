// Browser-side instrumentation shared by the showroom and embed proofs.
export function instrumentWebGL() {
  const resources = new Map();
  const contexts = new WeakSet();
  let draws = 0, clears = 0, activeObservers = 0;
  for (const prototype of [WebGLRenderingContext.prototype, WebGL2RenderingContext.prototype]) {
    for (const type of ['Buffer', 'Texture', 'Framebuffer', 'Renderbuffer', 'Program', 'Shader', 'VertexArray']) {
      const create = prototype[`create${type}`], remove = prototype[`delete${type}`];
      if (typeof create !== 'function') continue;
      prototype[`create${type}`] = function (...args) {
        if (!contexts.has(this)) {
          contexts.add(this);
          this.canvas.addEventListener('webglcontextlost', () => {
            // The browser invalidates every allocation at context loss, even
            // if the same WebGL context object is subsequently restored.
            for (const value of resources.values()) if (value.context === this) value.invalid = true;
          });
        }
        const resource = create.apply(this, args);
        if (resource) resources.set(resource, { type, context: this });
        return resource;
      };
      prototype[`delete${type}`] = function (resource) {
        resources.delete(resource);
        return remove.call(this, resource);
      };
    }
    for (const name of ['drawArrays', 'drawElements']) {
      const original = prototype[name];
      prototype[name] = function (...args) { draws++; return original.apply(this, args); };
    }
    const clear = prototype.clear;
    prototype.clear = function (...args) { clears++; return clear.apply(this, args); };
  }
  const Observer = window.ResizeObserver;
  window.ResizeObserver = class extends Observer {
    constructor(callback) { super(callback); this.active = false; }
    observe(...args) { if (!this.active) { activeObservers++; this.active = true; } return super.observe(...args); }
    disconnect() { if (this.active) activeObservers--; this.active = false; super.disconnect(); }
  };
  window.proof = () => ({
    resources: [...resources.values()].filter(({ context, invalid }) => !invalid && !context.isContextLost()).map(({ type }) => type),
    // Three r160's four renderer fallback textures are released by context loss.
    undeleted: [...resources.values()].map(({ type }) => type),
    draws, clears, activeObservers,
  });
  window.settleFrames = async () => {
    for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
  };
}
