import type { Assembly, BuildRequest } from "./types";
import type { Stage } from "./runtime.js";
import { createStage } from "./runtime.js";
import { ThreeClient } from "./client";
import { ModelCache } from "./cache";

function node<K extends keyof HTMLElementTagNameMap>(tag: K, text = ""): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag); element.textContent = text; return element;
}

export async function mountViewer(host: HTMLElement, client: ThreeClient, initial: Assembly,
                                  initialRequest: BuildRequest, kioskId: string | null): Promise<() => void> {
  if (kioskId && !/^[0-9a-f-]{36}$/.test(kioskId)) throw new Error("The terminal identifier is invalid.");
  const kiosk = kioskId !== null;
  host.replaceChildren();
  const root = node("section"); root.className = "rig-3d";
  root.setAttribute("aria-label", "3D product view"); host.append(root);
  const style = node("style"); style.textContent = `
    .rig-3d {box-sizing:border-box;font:16px/1.5 var(--rig-font-body, system-ui,sans-serif);color:var(--rig-ink, #001840);max-width:1400px;margin:auto}
    .rig-3d *{box-sizing:border-box}.rig-3d button,.rig-3d input,.rig-3d select{font:inherit;min-height:48px;padding:10px;border:1px solid var(--rig-line, #B8BFD0);border-radius:var(--rig-radius, 4px);background:var(--rig-card, white);color:var(--rig-ink, #001840)}
    .rig-3d button:focus-visible,.rig-3d input:focus-visible,.rig-3d select:focus-visible,.rig-3d canvas:focus-visible{outline:3px solid var(--rig-accent, #001840);outline-offset:3px}
    .rig-3d canvas{display:block;width:100%;height:min(60vh,650px);touch-action:none;border:1px solid var(--rig-line, #B8BFD0);border-radius:6px}
    .rig-3d .controls{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.rig-3d form{display:flex;gap:12px;flex-wrap:wrap}.rig-3d label{display:flex;flex-direction:column;gap:4px;max-width:100%}
    .rig-3d input{max-width:100%}.rig-3d .quote-button{background:var(--rig-accent, #E80008);color:var(--rig-on-accent, white);border:0}.rig-3d .status{min-height:1.5em}
    .rig-3d.kiosk{max-width:none;height:100vh;padding:16px;display:grid;grid-template-columns:minmax(0,1fr) 360px;grid-template-rows:auto auto auto auto auto 1fr auto;gap:12px;background:var(--rig-card, white)}
    .rig-3d.kiosk h2{grid-column:1/-1;grid-row:1;margin:0}.rig-3d.kiosk .sample{grid-column:1/-1;grid-row:2;margin:0}
    .rig-3d.kiosk canvas{grid-column:1;grid-row:3/8;height:100%;min-height:0}
    .rig-3d.kiosk .controls{grid-column:2;grid-row:3;margin:0}.rig-3d.kiosk .total{grid-column:2;grid-row:4;margin:0}
    .rig-3d.kiosk .swaps{grid-row:5}.rig-3d.kiosk .status{grid-column:2;grid-row:6}.rig-3d.kiosk form{grid-column:2;grid-row:7;flex-direction:column}
    .rig-3d.kiosk button{min-height:64px;min-width:64px;font-size:20px}
    @media(max-width:500px){.rig-3d canvas{height:340px}.rig-3d form,.rig-3d label,.rig-3d input{width:100%}}
    @media(prefers-reduced-motion:reduce){.rig-3d *{scroll-behavior:auto!important}}
  `; root.append(style);
  if (kiosk) root.classList.add("kiosk");
  root.append(node("h2", "Explore this setup"));
  if (initial.sample) { const sample = node("p", "SAMPLE DATA"); sample.className = "sample"; root.append(sample); }
  const canvas = node("canvas"); canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "Rotate with left and right arrows. Zoom with plus and minus."); root.append(canvas);
  const controls = node("div"); controls.className = "controls"; root.append(controls);
  const status = node("p"); status.className = "status"; status.setAttribute("role", "status");
  const total = node("p"); total.className = "total"; const swaps = node("div"); swaps.className = "controls swaps";
  root.append(total, swaps, status);
  let stage: Stage | null = null, stopped = false, generation = 0, exploded = false;
  let assembly = initial, request = structuredClone(initialRequest), revision: number | null = null;
  const media = matchMedia("(prefers-reduced-motion: reduce)");
  const cache = new ModelCache(await client.cachePartition());
  const abort = new AbortController();
  const options = { signal: abort.signal };
  let inactivity = 0, touched = false;

  function button(text: string, action: () => void, parent = controls) {
    const element = node("button", text); element.type = "button";
    element.addEventListener("click", action, options); parent.append(element); return element;
  }
  button("Rotate left", () => stage?.rotate(-0.25)); button("Rotate right", () => stage?.rotate(0.25));
  button("Zoom in", () => stage?.zoom(0.85)); button("Zoom out", () => stage?.zoom(1.15));
  const explode = button("Exploded view", () => {
    exploded = !exploded; stage?.explode(exploded); explode.setAttribute("aria-pressed", String(exploded));
    root.dataset.positions = JSON.stringify(stage?.positions());
  }); explode.setAttribute("aria-pressed", "false");
  const form = node("form");
  const name = node("input"); name.name = "name"; name.required = true; name.autocomplete = "off"; name.maxLength = 160;
  const email = node("input"); email.name = "email"; email.type = "email"; email.required = false; email.autocomplete = "off"; email.maxLength = 254;
  const phone = node("input"); phone.name = "phone"; phone.type = "tel"; phone.autocomplete = "off"; phone.maxLength = 32;
  for (const [text, input] of [["Your name", name], ["Your email", email], ["Your phone", phone]] as const) {
    const label = node("label", text); label.append(input); form.append(label);
  }
  const send = node("button", "Request a quote"); send.className = "quote-button"; send.type = "submit"; form.append(send); root.append(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault(); if (send.disabled) return;
    if (!email.value.trim() && !phone.value.trim()) { status.textContent = "Enter a phone number or email for your quote."; return; }
    send.disabled = true; const version = generation;
    try {
      const ack = await client.request<{ request_id: string; delivery?: string }>("/3d/quote", {
        assembly: request, name: name.value, email: email.value, phone: phone.value,
      });
      if (stopped || version !== generation) return;
      if (!ack.request_id) throw new Error("The quote was not confirmed. Please try again.");
      status.textContent = ack.delivery === "sent" ? "Your quote request was sent to the retailer." : "Your quote request was saved. Delivery to the retailer is pending.";
      form.reset();
    } catch { if (!stopped && version === generation) status.textContent = "The quote could not be confirmed. Reconnect and try again."; }
    finally { if (!stopped) send.disabled = false; }
  }, options);

  async function load(next: Assembly, selection: BuildRequest) {
    const version = ++generation;
    status.textContent = "Loading product view…";
    let payloads: ArrayBuffer[];
    try { payloads = await Promise.all(next.models.map((model) => client.bytes(model))); }
    catch (error) {
      // Only an identical, current server-approved assembly may reuse bytes.
      const saved = error instanceof TypeError ? await cache.get(selection) : null;
      if (!saved || saved.assembly.models.length !== next.models.length
          || saved.assembly.models.some((model, index) => model.sha256 !== next.models[index].sha256)) throw error;
      payloads = saved.bytes;
    }
    if (stopped || version !== generation) return;
    stage?.dispose(false); stage = null;
    const created = await createStage(canvas, next.models, payloads, media.matches);
    if (stopped || version !== generation) { created.dispose(); return; }
    stage = created; assembly = next; request = structuredClone(selection); stage.explode(exploded);
    // Evidence for the plain engineering test page; contains only public roles/positions.
    root.dataset.models = String(next.models.length);
    root.dataset.positions = JSON.stringify(stage.positions());
    total.textContent = "Indicative total: " + new Intl.NumberFormat(undefined, { style: "currency", currency: next.total.currency }).format(next.total.amount);
    swaps.replaceChildren();
    for (const [role, choices] of Object.entries(next.options)) {
      const label = node("label", "Swap " + role); const select = node("select");
      for (const item of choices) { const option = node("option", item.name); option.value = item.id; select.append(option); }
      select.value = next.models.find((model) => model.role === role)?.product_id ?? "";
      select.addEventListener("change", async () => {
        const version = generation;
        const selection = { ...request, choices: { ...request.choices, [role]: select.value } };
        select.disabled = true;
        try {
          const updated = await client.assembly(selection);
          if (stopped || version !== generation) return;
          if (!updated.available) throw new Error("No approved model is available for this part.");
          await load(updated, selection);
        } catch { status.textContent = "That part could not be loaded. Reconnect and try again."; }
        finally { select.disabled = false; }
      }, options);
      label.append(select); swaps.append(label);
    }
    try { await cache.put({ assembly: next, request: selection, bytes: payloads }); status.textContent = ""; }
    catch { status.textContent = "Offline storage is unavailable. Keep this terminal connected."; }
  }

  function attract() {
    if (!kiosk || stopped) return;
    form.reset(); stage?.attract(true); status.textContent = "Touch the product to explore a setup.";
  }
  function activity() {
    touched = true;
    stage?.attract(false); window.clearTimeout(inactivity);
    if (kiosk) inactivity = window.setTimeout(attract, 60_000);
  }
  root.addEventListener("pointerdown", activity, options);
  root.addEventListener("keydown", activity, options);
  root.addEventListener("input", activity, options);
  root.addEventListener("change", activity, options);
  canvas.addEventListener("keydown", (event) => {
    const actions: Record<string, () => void> = { ArrowLeft: () => stage?.rotate(-0.25), ArrowRight: () => stage?.rotate(0.25),
      "+": () => stage?.zoom(0.85), "=": () => stage?.zoom(0.85), "-": () => stage?.zoom(1.15) };
    if (actions[event.key]) { event.preventDefault(); actions[event.key](); }
  }, options);
  media.addEventListener("change", () => stage?.reduced(media.matches), options);
  if (kiosk) {
    button("Full screen", () => { root.requestFullscreen().catch(() => { status.textContent = "Full screen is unavailable in this browser."; }); });
    button("Start again", () => { void reset(); });
  }
  async function reset() {
    ++generation; stage?.attract(false); form.reset(); request = structuredClone(initialRequest);
    exploded = false; explode.setAttribute("aria-pressed", "false");
    try {
      await cache.clear();
      const next = await client.assembly(request);
      if (!next.available) throw new Error("No approved model");
      await load(next, request); attract();
    } catch { stage?.dispose(); stage = null; status.textContent = "Connect this terminal to start again."; }
  }
  let polling = false;
  async function poll() {
    if (stopped || polling) return;
    polling = true;
    try {
      const capabilities = await client.capabilities();
      if (!capabilities.rig_3d) { await cache.clear(); dispose(); host.textContent = "Photos are available for this product."; return; }
      if (kiosk) {
        const state = await client.request<{ revision: number }>(`/3d/kiosks/${kioskId}`);
        if (revision !== null && state.revision !== revision) await reset();
        revision = state.revision;
      }
      // Refresh the approval lease; a stale/revoked fit cannot stay visible indefinitely.
      if (assembly.valid_until < Date.now() / 1000 + 30) {
        const next = await client.assembly(request);
        if (!next.available) { await cache.clear(); dispose(); host.textContent = "This setup is now shown in photos."; return; }
        await load(next, request);
      }
    } catch {
      if (assembly.valid_until <= Date.now() / 1000) {
        ++generation; stage?.dispose(); stage = null; form.reset();
        status.textContent = "Reconnect to check that this setup is still available.";
      } else status.textContent = "Connection lost. This approved view is available briefly; quotes need a connection.";
    } finally { polling = false; }
  }
  const interval = window.setInterval(() => { void poll(); }, 5000);
  function dispose() {
    stopped = true; ++generation; abort.abort(); window.clearInterval(interval); window.clearTimeout(inactivity);
    stage?.dispose(); stage = null; form.reset(); cache.close();
  }
  try { await load(initial, request); if (kiosk) { await poll(); if (!touched) attract(); } }
  catch { dispose(); host.textContent = "The 3D view could not load. Please use the product photos."; }
  return dispose;
}
