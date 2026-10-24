import type { Assembly, BuildRequest } from "./types";

type Snapshot = { assembly: Assembly; request: BuildRequest; bytes: ArrayBuffer[] };

/** Cache only approved product data. Never contacts, quotes or admin credentials. */
export class ModelCache {
  private db: IDBDatabase | null = null;
  constructor(private readonly partition: string) {}

  private async open(): Promise<IDBDatabase> {
    if (this.db) return this.db;
    return new Promise((resolve, reject) => {
      const request = indexedDB.open("rig-3d-approved-v1", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("models");
      request.onerror = () => reject(new Error("Offline model storage is unavailable."));
      request.onsuccess = () => { this.db = request.result; resolve(request.result); };
    });
  }

  async put(snapshot: Snapshot): Promise<void> {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction("models", "readwrite");
      transaction.objectStore("models").put(snapshot, this.partition);
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(new Error("The approved model could not be saved for offline use."));
    });
  }

  async get(request: BuildRequest): Promise<Snapshot | null> {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const operation = db.transaction("models").objectStore("models").get(this.partition);
      operation.onerror = () => reject(new Error("Offline models could not be read."));
      operation.onsuccess = () => {
        const snapshot = operation.result as Snapshot | undefined;
        resolve(snapshot && snapshot.assembly.valid_until > Date.now() / 1000
          && JSON.stringify(snapshot.request) === JSON.stringify(request) ? snapshot : null);
      };
    });
  }

  async clear(): Promise<void> {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction("models", "readwrite");
      transaction.objectStore("models").delete(this.partition);
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(new Error("Offline models could not be cleared."));
    });
  }

  close(): void { this.db?.close(); this.db = null; }
}
