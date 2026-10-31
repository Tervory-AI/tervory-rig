/** Prices are one indicative amount. Never a cost, duty, VAT, or margin. */
export type Price = {
  amount: number;
  currency: string;
  indicative: true;
};

export type Product = {
  id: string;
  name: string;
  brand: string;
  category: string;
  image: string;
  price: Price;
  attributes: Record<string, unknown>;
  /** Present only when the store sells it from another store (Optional Locate). */
  availability?: Availability;
};

/** Public projection only: no supplier, cost or source is ever sent. */
export type Availability = {
  status: "available_to_order" | "check_with_store" | "unavailable" | string;
  eta?: string | null;
};

/** Live re-check result. `hold` is opaque and short-lived; Accept is not built yet. */
export type LocateConfirmResponse = {
  status: "available_to_order" | "check_with_store" | "unavailable";
  eta?: string | null;
  /** Decimal string from the API, e.g. "5400.00". */
  price?: { amount: string; currency: string };
  expires_at?: string;
  hold?: string;
};

export type SearchResponse = {
  results: Product[];
};

export type ProductDetail = Product & {
  categories_that_fit: { category: string; count: number }[];
};

export type SetupPart = {
  role: string;
  product: Product;
};

/**
 * `badge` is optional display text (for example "Most chosen").
 * `why` is lines: fit checks, a short explanation, then a longer note.
 * The required fields are tier, label, parts, total, and why.
 */
export type Setup = {
  tier: string;
  label: string;
  parts: SetupPart[];
  total: Price;
  why: string[];
  badge?: string;
};

export type SetupsResponse = {
  setups: Setup[];
};

/** `setup` is the setup that was sent, with `total` priced by the server. */
export type SwapResponse = {
  options: Product[];
  setup: Setup;
};

export type GraphBranch = {
  category: string;
  count: number;
  products: Product[];
};

export type GraphResponse = {
  centre: Product;
  branches: GraphBranch[];
};

export type AskRequest = {
  product_id: string;
  setup?: Setup;
  question: string;
};

export type AskResponse = {
  answer: string;
  cites: string[];
};

export type LinkQuoteRequest = {
  url: string;
  note: string;
  contact?: Contact;
};

export type Contact = {
  name: string;
  email: string;
  phone?: string;
};

export type QuoteRequest = {
  setup?: Setup;
  product_id?: string;
  contact: Contact;
};

export type RequestAck = {
  request_id: string;
  delivery?: "pending" | "sending" | "sent" | "needs_person";
  message?: string;
  portal_url?: string;
};

export type ApiErrorBody = {
  error: {
    code: string;
    message: string;
  };
};

export class RigError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "RigError";
    this.code = code;
    this.status = status;
  }
}
