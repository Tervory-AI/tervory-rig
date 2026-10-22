import type { Model } from "./types";
export interface Stage {
  explode(value: boolean): void; rotate(amount: number): void; zoom(factor: number): void;
  attract(value: boolean): void; reduced(value: boolean): void; dispose(loseContext?: boolean): void;
  positions(): { role: string; position: number[] }[];
}
export function createStage(canvas: HTMLCanvasElement, models: Model[], payloads: ArrayBuffer[], reducedMotion: boolean): Promise<Stage>;
