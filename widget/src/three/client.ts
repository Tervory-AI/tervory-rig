import type { Assembly, BuildRequest, Capabilities, Model } from "./types";

export class ThreeClient {
  constructor(readonly base: string, private readonly publishableKey: string) {}

  async request<T>(path: string, body?: unknown): Promise<T> {
    const response = await fetch(this.base + "/v1/rig" + path, {
      method: body === undefined ? "GET" : "POST", credentials: "omit", cache: "no-store",
      headers: { "X-Rig-Key": this.publishableKey, "Content-Type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) throw new Error("This request could not be completed. Try again when connected.");
    return await response.json() as T;
  }

  capabilities(): Promise<Capabilities> { return this.request("/3d/capabilities"); }
  assembly(body: BuildRequest): Promise<Assembly> { return this.request("/3d/assembly", body); }

  async bytes(model: Model): Promise<ArrayBuffer> {
    // Never send the publishable key to a model-supplied origin.
    if (model.url !== `/v1/rig/3d/assets/${model.id}` || !/^[0-9a-f-]{36}$/.test(model.id)) {
      throw new Error("The model address is invalid.");
    }
    const response = await fetch(this.base + model.url, {
      credentials: "omit", cache: "no-store", headers: { "X-Rig-Key": this.publishableKey },
    });
    if (!response.ok || model.size_bytes > 5_000_000) throw new Error("The model could not be loaded.");
    const data = await response.arrayBuffer();
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)))
      .map((n) => n.toString(16).padStart(2, "0")).join("");
    if (data.byteLength !== model.size_bytes || digest !== model.sha256) throw new Error("The model failed its integrity check.");
    return data;
  }

  async cachePartition(): Promise<string> {
    const data = new TextEncoder().encode(this.base + "\n" + this.publishableKey);
    return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)))
      .map((n) => n.toString(16).padStart(2, "0")).join("");
  }
}
