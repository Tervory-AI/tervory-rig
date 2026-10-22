import { ThreeClient } from "./client";
import { openThreeD } from "./loader";

const open = document.querySelector<HTMLButtonElement>("#open")!;
const kiosk = document.querySelector<HTMLButtonElement>("#kiosk")!;
const message = document.querySelector<HTMLElement>("#message")!;
const host = document.querySelector<HTMLElement>("#viewer")!;
let dispose: (() => void) | undefined;
try {
  const response = await fetch("/3d/config", { cache: "no-store" });
  if (!response.ok) throw new Error("The shop configuration is unavailable.");
  const config = await response.json() as { publishable_key: string; photo_key: string; product_id: string; kiosk_id: string };
  const key = new URLSearchParams(location.search).has("photos") ? config.photo_key : config.publishable_key;
  const client = new ThreeClient("", key);
  const capabilities = await client.capabilities();
  message.textContent = capabilities.rig_3d ? "Choose a view to begin." : "Photos are available for this shop.";
  const price = capabilities.billing.price;
  document.querySelector("#addon")!.textContent = `${capabilities.billing.name}: ${capabilities.billing.enabled ? "enabled" : "not included"}. `
    + (price ? new Intl.NumberFormat(undefined, { style: "currency", currency: price.currency }).format(price.amount) : "Price has not been set.");
  open.disabled = kiosk.disabled = !capabilities.rig_3d;
  async function show(terminal: boolean) {
    document.body.classList.toggle("terminal-page", terminal);
    dispose?.(); open.disabled = kiosk.disabled = true;
    try { dispose = await openThreeD(host, client, { product_id: config.product_id, tier: "complete", choices: {} }, terminal ? config.kiosk_id : null); message.textContent = ""; }
    catch { message.textContent = "This view is unavailable. Reconnect and try again."; }
    finally { open.disabled = kiosk.disabled = false; }
  }
  open.addEventListener("click", () => { void show(false); }); kiosk.addEventListener("click", () => { void show(true); });
} catch { message.textContent = "The shop could not be reached. No model was loaded."; }
