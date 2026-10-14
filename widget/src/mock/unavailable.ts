// Same function names as ./index; arguments are ignored.
// Stand-in for the sample catalogue in the script-tag (UMD) bundle.
// Retailer embeds must never ship sample data, so api-base="mock" is refused
// here. The ES module build still lazy-loads the real mock for the demo.
import type {
  AskResponse,
  GraphResponse,
  ProductDetail,
  RequestAck,
  SearchResponse,
  SetupsResponse,
  SwapResponse,
} from "../api/types";
import { RigError } from "../api/types";

function refuse(): never {
  throw new RigError(
    "mock_not_bundled",
    "Sample data is not part of this bundle. Set api-base to your Rig API.",
    400,
  );
}

export function fits(): boolean {
  return refuse();
}
export async function search(): Promise<SearchResponse> {
  return refuse();
}
export async function product(): Promise<ProductDetail> {
  return refuse();
}
export async function setups(): Promise<SetupsResponse> {
  return refuse();
}
export async function swap(): Promise<SwapResponse> {
  return refuse();
}
export async function graph(): Promise<GraphResponse> {
  return refuse();
}
export async function ask(): Promise<AskResponse> {
  return refuse();
}
export async function linkQuote(): Promise<RequestAck> {
  return refuse();
}
export async function quote(): Promise<RequestAck> {
  return refuse();
}
