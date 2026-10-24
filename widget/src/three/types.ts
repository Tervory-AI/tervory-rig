export type Anchor = { position_mm: [number, number, number]; quaternion: [number, number, number, number] };
export type Model = {
  id: string; product_id: string; role: string; url: string; sha256: string; size_bytes: number;
  mount: { parent: string; child: string; parent_anchor: Anchor; part_anchor: Anchor } | null;
};
export type BuildRequest = { product_id: string; tier: string; choices: Record<string, string> };
export type Assembly = {
  available: boolean; sample: boolean; product_id: string; photo: string; valid_until: number;
  models: Model[]; options: Record<string, { id: string; name: string }[]>;
  total: { amount: number; currency: string; indicative: true };
};
export type Capabilities = {
  rig_3d: boolean; sample: boolean; valid_until: number;
  billing: { name: string; enabled: boolean; price: { amount: number; currency: string } | null };
};
