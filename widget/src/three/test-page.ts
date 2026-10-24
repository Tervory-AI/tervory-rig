import { ThreeClient } from "./client";
import { openThreeD } from "./loader";

const open = document.querySelector<HTMLButtonElement>("#open")!;
const kiosk = document.querySelector<HTMLButtonElement>("#kiosk")!;
const message = document.querySelector<HTMLElement>("#message")!;
const addon = document.querySelector<HTMLElement>("#addon")!;
const host = document.querySelector<HTMLElement>("#viewer")!;
let dispose: (() => void) | undefined;
let entitled = false;

function setButtons(disabled: boolean) {
  open.disabled = kiosk.disabled = disabled;
  open.setAttribute("aria-disabled", String(disabled));
  kiosk.setAttribute("aria-disabled", String(disabled));
}

function billingSummary(capabilities: Awaited<ReturnType<ThreeClient["capabilities"]>>) {
  const price = capabilities.billing.price;
  const amount = price
    ? new Intl.NumberFormat(undefined, { style: "currency", currency: price.currency }).format(price.amount)
    : null;
  if (capabilities.billing.enabled) {
    return amount
      ? `${capabilities.billing.name}: Included. ${amount}`
      : `${capabilities.billing.name}: Included.`;
  }
  if (amount) return `${capabilities.billing.name}: not included. ${amount}`;
  return `${capabilities.billing.name}: not included. Not available yet.`;
}

try {
  const response = await fetch("/3d/config", { cache: "no-store" });
  if (!response.ok) throw new Error("The shop configuration is unavailable.");
  const config = await response.json() as { publishable_key: string; photo_key: string; product_id: string; kiosk_id: string };
  const key = new URLSearchParams(location.search).has("photos") ? config.photo_key : config.publishable_key;
  const client = new ThreeClient("", key);
  const capabilities = await client.capabilities();
  entitled = capabilities.rig_3d;
  message.textContent = entitled
    ? "Choose a view to begin."
    : "3D product views are not included for this shop. Open 3D and Open terminal stay closed until the add-on is included.";
  addon.textContent = billingSummary(capabilities);
  setButtons(!entitled);
  async function show(terminal: boolean) {
    if (!entitled) return;
    document.body.classList.toggle("terminal-page", terminal);
    dispose?.();
    setButtons(true);
    try {
      dispose = await openThreeD(host, client, { product_id: config.product_id, tier: "complete", choices: {} }, terminal ? config.kiosk_id : null);
      message.textContent = "";
    } catch {
      message.textContent = "This view is unavailable. Reconnect and try again.";
    } finally {
      setButtons(!entitled);
    }
  }
  open.addEventListener("click", () => { void show(false); });
  kiosk.addEventListener("click", () => { void show(true); });
} catch {
  message.textContent = "The shop could not be reached. No model was loaded. Open 3D and Open terminal stay closed.";
  addon.textContent = "";
  setButtons(true);
}
