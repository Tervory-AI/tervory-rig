import type {
  AskRequest,
  AskResponse,
  GraphResponse,
  LinkQuoteRequest,
  LocateConfirmResponse,
  ProductDetail,
  QuoteRequest,
  RequestAck,
  SearchResponse,
  Setup,
  SetupsResponse,
  SwapResponse,
} from "./types";
import { RigError, type ApiErrorBody } from "./types";

type MockApi = typeof import("../mock/index");

export type RigClientOptions = {
  apiBase: string;
  key: string;
  fetchImpl?: typeof fetch;
};

export class RigClient {
  private readonly apiBase: string;
  private readonly key: string;
  private readonly fetchImpl: typeof fetch;
  private mockModule: Promise<MockApi> | null = null;

  constructor(options: RigClientOptions) {
    this.apiBase = options.apiBase.replace(/\/$/, "");
    this.key = options.key;
    // Native browser fetch must keep Window as its receiver. Calling a copied
    // function as this.fetchImpl otherwise throws before any live API request.
    this.fetchImpl = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  }

  get usesMock(): boolean {
    return this.apiBase === "mock";
  }

  private loadMock(): Promise<MockApi> {
    this.mockModule ??= import("../mock/index");
    return this.mockModule;
  }

  async search(q: string, limit = 12): Promise<SearchResponse> {
    if (this.usesMock) return (await this.loadMock()).search(q, limit);
    const params = new URLSearchParams({ q, limit: String(limit) });
    return this.request<SearchResponse>(`/v1/rig/search?${params.toString()}`);
  }

  /** Supplier identities and costs are deliberately absent from this contract. */
  async locate(productId: string): Promise<{
    status: "available_to_order" | "check_with_store" | "unavailable";
    eta?: string | null;
    price?: { amount: string; currency: string };
  }> {
    // Offline mode must never manufacture a supplier observation.
    if (this.usesMock) return { status: "unavailable" };
    return this.request("/v1/rig/locate", {
      method: "POST", body: JSON.stringify({ product_id: productId }),
    });
  }

  /** Live re-check before Accept. Only shown as available when the store's live check says so. */
  async locateConfirm(productId: string): Promise<LocateConfirmResponse> {
    // Offline mode never manufactures a live observation or a hold.
    if (this.usesMock) return { status: "unavailable" };
    return this.request<LocateConfirmResponse>("/v1/rig/locate/confirm", {
      method: "POST", body: JSON.stringify({ product_id: productId }),
    });
  }

  async product(id: string): Promise<ProductDetail> {
    if (this.usesMock) return (await this.loadMock()).product(id);
    return this.request<ProductDetail>(`/v1/rig/products/${encodeURIComponent(id)}`);
  }

  async settledSearch(eventId: string, noResults: boolean): Promise<void> {
    if (this.usesMock) return;
    await this.request("/v1/rig/search-events", {
      method: "POST", body: JSON.stringify({ event_id: eventId, no_results: noResults }),
    });
  }

  async setups(productId: string): Promise<SetupsResponse> {
    if (this.usesMock) return (await this.loadMock()).setups(productId);
    return this.request<SetupsResponse>("/v1/rig/setups", {
      method: "POST",
      body: JSON.stringify({ product_id: productId }),
    });
  }

  async swap(setup: Setup, role: string, commit = false): Promise<SwapResponse> {
    if (this.usesMock) return (await this.loadMock()).swap(setup, role);
    return this.request<SwapResponse>("/v1/rig/swap", {
      method: "POST",
      body: JSON.stringify({ setup: contractSetup(setup), role, commit }),
    });
  }

  async graph(productId: string): Promise<GraphResponse> {
    if (this.usesMock) return (await this.loadMock()).graph(productId);
    return this.request<GraphResponse>(`/v1/rig/graph/${encodeURIComponent(productId)}`);
  }

  async ask(body: AskRequest): Promise<AskResponse> {
    if (this.usesMock) return (await this.loadMock()).ask(body);
    return this.request<AskResponse>("/v1/rig/ask", {
      method: "POST",
      body: JSON.stringify({
        product_id: body.product_id,
        ...(body.setup ? { setup: contractSetup(body.setup) } : {}),
        question: body.question,
      }),
    });
  }

  async linkQuote(body: LinkQuoteRequest): Promise<RequestAck> {
    if (this.usesMock) return (await this.loadMock()).linkQuote(body);
    return this.request<RequestAck>("/v1/rig/link-quote", {
      method: "POST",
      body: JSON.stringify({ url: body.url, note: body.note, ...(body.contact ? { contact: body.contact } : {}) }),
    });
  }

  async quote(body: QuoteRequest): Promise<RequestAck> {
    if (this.usesMock) return (await this.loadMock()).quote(body);
    const payload: QuoteRequest = {
      contact: body.contact,
      ...(body.setup ? { setup: contractSetup(body.setup) } : {}),
      ...(body.product_id ? { product_id: body.product_id } : {}),
    };
    return this.request<RequestAck>("/v1/rig/quote", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    headers.set("X-Rig-Key", this.key);
    if (init.body) headers.set("Content-Type", "application/json");
    const response = await this.fetchImpl(`${this.apiBase}${path}`, { ...init, headers });
    if (!response.ok) {
      let parsed: ApiErrorBody | null = null;
      try {
        parsed = (await response.json()) as ApiErrorBody;
      } catch {
        // The body was not JSON.
      }
      if (parsed?.error?.code) {
        throw new RigError(parsed.error.code, parsed.error.message, response.status);
      }
      throw new RigError("http_error", "The request failed.", response.status);
    }
    return (await response.json()) as T;
  }
}

function contractSetup(setup: Setup): Setup {
  return {
    tier: setup.tier,
    label: setup.label,
    parts: setup.parts,
    total: setup.total,
    why: setup.why,
  };
}
