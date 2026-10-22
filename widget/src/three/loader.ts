import type { BuildRequest } from "./types";
import { ThreeClient } from "./client";

/** Call only on the shopper's Open 3D action. No top-level viewer import. */
export async function openThreeD(host: HTMLElement, client: ThreeClient, build: BuildRequest,
                                 kioskId: string | null = null): Promise<() => void> {
  const capabilities = await client.capabilities();
  if (!capabilities.rig_3d) {
    host.textContent = "Photos are available for this product.";
    return () => {};
  }
  const assembly = await client.assembly(build);
  if (!assembly.available) {
    host.replaceChildren();
    if (assembly.photo) {
      const photo = document.createElement("img");
      photo.src = assembly.photo;
      photo.alt = "Product photo";
      photo.style.maxWidth = "100%";
      host.append(photo);
    } else host.textContent = "This product is shown in photos.";
    return () => {};
  }
  // This import is reached only after entitlement, an explicit user action,
  // and a complete approved assembly. Both base widget builds stay untouched.
  const { mountViewer } = await import("./viewer");
  return mountViewer(host, client, assembly, build, kioskId);
}
