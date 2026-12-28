import { useEffect, useRef, useState } from "react";
import { ApiError, api, searchPath } from "./api";
import { useResource } from "./hooks";
import { parseRoute, navigate, rememberNetwork, routeHash, storedNetwork } from "./router";
import { Home } from "./pages/Home";
import { NetworkPage } from "./pages/Network";
import { BlockPage } from "./pages/Block";
import { TransactionPage } from "./pages/Transaction";
import { AddressPage } from "./pages/Address";
import { ConfigPage } from "./pages/Config";
import type { NetworksPayload, SearchPayload } from "./types";

export function Search({
  networks,
  defaultChain,
}: {
  networks: NetworksPayload | null;
  defaultChain: string | null;
}) {
  const [query, setQuery] = useState("");
  const [chain, setChain] = useState(defaultChain ?? networks?.networks[0]?.chain ?? "ethereum");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // Keyboard-first: "/" focuses the box from anywhere that is not already a
  // text field, Esc clears it. Enter already submits the form and opens the
  // result, as before.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setQuery("");
        setError(null);
        return;
      }
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      const typing =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement ||
        target?.isContentEditable;
      if (typing) return;
      event.preventDefault();
      input.current?.focus();
      input.current?.select();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (defaultChain) setChain(defaultChain);
  }, [defaultChain]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const found = await api<SearchPayload>(searchPath(chain, query.trim()));
      if (found.kind === "block") navigate({ name: "block", chain, id: found.value });
      if (found.kind === "transaction") navigate({ name: "transaction", chain, hash: found.value });
      if (found.kind === "address") navigate({ name: "address", chain, address: found.value });
      setQuery("");
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : String(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="search" onSubmit={(event) => void submit(event)}>
      <select value={chain} onChange={(event) => setChain(event.target.value)} aria-label="network">
        {(networks?.networks ?? []).map((network) => (
          <option key={network.chain} value={network.chain}>
            {network.symbol}
          </option>
        ))}
      </select>
      <input
        ref={input}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="block height, hash, address, or a name  ( / )"
        aria-label="search"
        aria-keyshortcuts="/"
      />
      <button type="submit" disabled={busy}>
        {busy ? "looking…" : "look up"}
      </button>
      {error ? <div className="search-error">{error}</div> : null}
    </form>
  );
}

export function App() {
  const [route, setRoute] = useState(parseRoute(window.location.hash));
  const networks = useResource<NetworksPayload>("/api/networks");

  useEffect(() => {
    const onChange = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => networks.reload(), 15000);
    return () => window.clearInterval(timer);
  }, [networks]);

  const activeChain = "chain" in route ? route.chain : null;

  useEffect(() => {
    if (activeChain) rememberNetwork(activeChain);
  }, [activeChain]);

  useEffect(() => {
    if (route.name !== "home" || !networks.data) return;
    const chain = storedNetwork(networks.data.networks.map((network) => network.chain));
    if (chain) navigate({ name: "network", chain });
  }, [route.name, networks.data]);

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">
          <span className="brand-mark">◈</span>
          <span className="brand-name">explorerlab</span>
          <span className="brand-tag">your nodes, your blocks</span>
        </a>
        <nav className="networks">
          {(networks.data?.networks ?? []).map((network) => (
            <a
              key={network.chain}
              href={routeHash({ name: "network", chain: network.chain })}
              className={`pill${activeChain === network.chain ? " pill-active" : ""}`}
            >
              <span className={`dot-mark dot-${network.status.state}`} aria-hidden="true" />
              {network.symbol}
            </a>
          ))}
        </nav>
        <Search networks={networks.data} defaultChain={activeChain} />
        <a className="pill pill-config" href="#/config">
          RPC
        </a>
      </header>

      <main>
        {route.name === "home" ? <Home networks={networks.data} /> : null}
        {route.name === "config" ? <ConfigPage /> : null}
        {route.name === "network" ? <NetworkPage chain={route.chain} /> : null}
        {route.name === "block" ? <BlockPage chain={route.chain} id={route.id} /> : null}
        {route.name === "transaction" ? <TransactionPage chain={route.chain} hash={route.hash} /> : null}
        {route.name === "address" ? <AddressPage chain={route.chain} address={route.address} /> : null}
      </main>

      <footer className="footer">
        <span>
          read-only · no explorer API · no hosted indexer · no telemetry · every number came from a node you
          configured
        </span>
        <span className="mono muted">
          explorerlab {networks.data?.version ?? ""}
          {networks.data ? ` · ${networks.data.config_path}` : ""}
        </span>
      </footer>
    </div>
  );
}
