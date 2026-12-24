export type Route =
  | { name: "home" }
  | { name: "config" }
  | { name: "network"; chain: string }
  | { name: "block"; chain: string; id: string }
  | { name: "transaction"; chain: string; hash: string }
  | { name: "address"; chain: string; address: string };

export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const parts = raw.split("/").filter(Boolean).map(decodeURIComponent);
  if (parts.length === 0) return { name: "home" };
  if (parts[0] === "config") return { name: "config" };
  const [chain, kind, ...rest] = parts;
  if (!kind) return { name: "network", chain };
  const value = rest.join("/");
  if (!value) return { name: "network", chain };
  if (kind === "block") return { name: "block", chain, id: value };
  if (kind === "tx") return { name: "transaction", chain, hash: value };
  if (kind === "address") return { name: "address", chain, address: value };
  return { name: "home" };
}

export function routeHash(route: Route): string {
  switch (route.name) {
    case "home":
      return "#/";
    case "config":
      return "#/config";
    case "network":
      return `#/${route.chain}`;
    case "block":
      return `#/${route.chain}/block/${route.id}`;
    case "transaction":
      return `#/${route.chain}/tx/${route.hash}`;
    case "address":
      return `#/${route.chain}/address/${route.address}`;
  }
}

export function navigate(route: Route): void {
  window.location.hash = routeHash(route);
}

export const LAST_NETWORK_KEY = "explorerlab:last-network";

type NetworkStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function rememberNetwork(chain: string, storage: NetworkStorage = window.localStorage): void {
  storage.setItem(LAST_NETWORK_KEY, chain);
}

export function storedNetwork(
  chains: readonly string[],
  storage: NetworkStorage = window.localStorage,
): string | null {
  const chain = storage.getItem(LAST_NETWORK_KEY);
  if (!chain) return null;
  if (chains.includes(chain)) return chain;
  storage.removeItem(LAST_NETWORK_KEY);
  return null;
}
