import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SourceLine } from "./components";
import { BlockPage } from "./pages/Block";
import { AddressPage } from "./pages/Address";
import { QuorumPanel } from "./QuorumPanel";
import { Search } from "./App";
import { LAST_NETWORK_KEY, parseRoute, rememberNetwork, routeHash, storedNetwork } from "./router";
import { formatTime, groupDigits, shortHash } from "./format";
import type { BlockView, QuorumPayload, AddressView, Source } from "./types";

const source: Source = {
  chain: "ethereum",
  endpoint: "127.0.0.1:8545",
  endpoints_used: ["127.0.0.1:8545"],
  fallback: false,
  calls: 2,
  attempts: [{ endpoint: "127.0.0.1:8545", ok: true, ms: 3 }],
};

describe("format", () => {
  it("shortens a hash without losing both ends", () => {
    expect(shortHash("0x1234567890abcdef1234")).toBe("0x12345678…cdef1234");
  });

  it("groups digits without turning them into floats", () => {
    expect(groupDigits("123456789012345678")).toBe("123 456 789 012 345 678");
    expect(groupDigits("1.5")).toBe("1.5");
  });

  it("renders a unix time as UTC", () => {
    expect(formatTime(1766000000)).toBe("2025-12-17 19:33:20 UTC");
  });
});

describe("router", () => {
  it("round-trips every route", () => {
    const routes = [
      { name: "home" as const },
      { name: "config" as const },
      { name: "network" as const, chain: "ethereum" },
      { name: "block" as const, chain: "bitcoin", id: "102" },
      { name: "transaction" as const, chain: "solana", hash: "abc" },
      { name: "address" as const, chain: "bnb", address: "0xabc" },
    ];
    for (const route of routes) {
      expect(parseRoute(routeHash(route))).toEqual(route);
    }
  });

  it("remembers the last network and clears one the config no longer lists", () => {
    window.localStorage.clear();
    rememberNetwork("bitcoin");
    expect(window.localStorage.getItem(LAST_NETWORK_KEY)).toBe("bitcoin");
    expect(storedNetwork(["ethereum", "bitcoin"])).toBe("bitcoin");
    expect(storedNetwork(["ethereum"])).toBeNull();
    expect(window.localStorage.getItem(LAST_NETWORK_KEY)).toBeNull();
  });
});

describe("provenance", () => {
  it("says which endpoint answered and how many calls it took", () => {
    render(<SourceLine source={source} />);
    expect(screen.getByText("answered by")).toBeTruthy();
    expect(screen.getAllByText("127.0.0.1:8545").length).toBeGreaterThan(0);
    const summary = document.querySelector(".source-detail summary");
    expect(summary?.textContent?.replace(/\s+/g, " ").trim()).toBe("1 attempt across 2 calls");
  });

  it("says when it fell back, and shows the endpoint that failed", () => {
    render(
      <SourceLine
        source={{
          ...source,
          fallback: true,
          endpoint: "127.0.0.1:8545",
          attempts: [
            { endpoint: "127.0.0.1:1", ok: false, ms: 1, error: "connection refused" },
            { endpoint: "127.0.0.1:8545", ok: true, ms: 3 },
          ],
        }}
      />,
    );
    expect(screen.getByText("fell back to")).toBeTruthy();
    expect(screen.getByText(/an earlier endpoint in the list did not answer/)).toBeTruthy();
    expect(screen.getByText(/connection refused/)).toBeTruthy();
  });
});

function mockFetch(payload: unknown) {
  return vi.fn().mockResolvedValue({ ok: true, json: async () => payload });
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("block page", () => {
  it("shows the gas fields and the fee note for an EVM block", async () => {
    const view: BlockView = {
      view: "block",
      chain: "ethereum",
      block: {
        height: 3,
        hash: "0x94c7df479165822d1ab5e9845d914231a6e264ebd596b950b515c3d3567a2264",
        parent_hash: "0xparent",
        timestamp: 1766000000,
        tx_count: 1,
        txids: ["0x79c9"],
        size: 731,
        gas: { used: 54462, limit: 30_000_000, base_fee: 12252286897, base_fee_gwei: "12.252", utilization: 0.0018 },
        fee: {
          samples: 1,
          average: "54462000000000",
          average_gwei: "54 462.000",
          min: null,
          max: null,
          note: "average over every transaction receipt in the block",
          second: {
            samples: 1,
            average: "163386000000000",
            average_gwei: "163 386.000",
            base_fee: "1000000000",
            median_priority_fee: "2000000000",
            note: "every transaction priced from the full block",
          },
          agree: false,
          comparison: "the two fee averages disagree by more than 1% and neither is picked",
        },
        extra: { logs_bloom_bytes: 256 },
      },
      source,
    };
    vi.stubGlobal("fetch", mockFetch(view));
    render(<BlockPage chain="ethereum" id="3" />);
    await waitFor(() => expect(screen.getByText("#3")).toBeTruthy());
    expect(screen.getByText("12.252 gwei")).toBeTruthy();
    expect(screen.getByText(/average over every transaction receipt in the block/)).toBeTruthy();
    expect(screen.getByText("average fee (second source)")).toBeTruthy();
    expect(screen.getByText("163 386.000 gwei")).toBeTruthy();
    expect(screen.getByText(/neither is picked/)).toBeTruthy();
    expect(screen.getByText(/answered by/)).toBeTruthy();
  });
});

describe("address page", () => {
  it("prints the reason an address has no history instead of an empty list", async () => {
    const view: AddressView = {
      view: "address",
      chain: "ethereum",
      address: "0xcf7ed3acca5a467e9e704c703e8d87f634fb0fc9",
      account: {
        balance: { amount: "0", formatted: "0", symbol: "ETH" },
        nonce: 1,
        contract: { is_contract: true, code_size: 6, code_hash: "0xhash" },
        history: {
          state: "unavailable",
          reason: "An EVM node keeps no address index. It answers a balance and a code lookup.",
          alternative: "Contract events can be read with eth_getLogs.",
        },
      },
      source,
    };
    vi.stubGlobal("fetch", mockFetch(view));
    render(<AddressPage chain="ethereum" address="0xcf7ed3acca5a467e9e704c703e8d87f634fb0fc9" />);
    await waitFor(() => expect(screen.getByText("this node cannot answer that")).toBeTruthy());
    expect(screen.getByText(/keeps no address index/)).toBeTruthy();
    expect(screen.getByText(/scan the last 1,000 blocks/)).toBeTruthy();
    expect(screen.getByText(/contract, 6 bytes of code/)).toBeTruthy();
  });
});

describe("address page on any EVM chain", () => {
  it("offers the log scan on an EVM chain it does not know by name", async () => {
    const view: AddressView = {
      view: "address",
      chain: "arbitrum",
      address: "0xcf7ed3acca5a467e9e704c703e8d87f634fb0fc9",
      account: {
        balance: { amount: "0", formatted: "0", symbol: "ETH" },
        nonce: 0,
        contract: { is_contract: false, code_size: 0, code_hash: null },
        history: { state: "unavailable", reason: "An EVM node keeps no address index." },
      },
      source: { ...source, chain: "arbitrum" },
    };
    vi.stubGlobal("fetch", mockFetch(view));
    render(<AddressPage chain="arbitrum" address="0xcf7ed3acca5a467e9e704c703e8d87f634fb0fc9" />);
    await waitFor(() => expect(screen.getByText("this node cannot answer that")).toBeTruthy());
    expect(screen.getByText(/scan the last 1,000 blocks/)).toBeTruthy();
  });
});

describe("quorum panel", () => {
  it("shows a disagreement rather than a single answer", async () => {
    const payload: QuorumPayload = {
      view: "quorum",
      chain: "bnb",
      call: "block",
      value: "3",
      method: "eth_getBlockByNumber",
      params: ["0x3", false],
      participants: 2,
      answered: 2,
      agree: false,
      groups: { aaa: ["127.0.0.1:8546"], bbb: ["127.0.0.1:8545"] },
      answers: [],
      history: [
        {
          at: 1760000000,
          call: "block",
          value: "3",
          agree: false,
          answered: 2,
          participants: 2,
          disagreed: ["127.0.0.1:8546", "127.0.0.1:8545"],
          failed: [],
          digests: { "127.0.0.1:8546": "aaa", "127.0.0.1:8545": "bbb" },
        },
        {
          at: 1759999900,
          call: "blockNumber",
          value: "",
          agree: true,
          answered: 2,
          participants: 2,
          disagreed: [],
          failed: [],
          digests: { "127.0.0.1:8546": "ccc", "127.0.0.1:8545": "ccc" },
        },
      ],
      summaries: [
        {
          endpoint: "127.0.0.1:8546",
          ok: true,
          ms: 2,
          digest: "aaa",
          error: null,
          summary: { number: 3, hash: "0x3b2f", tx_count: 1, gas_used: 54454 },
        },
        {
          endpoint: "127.0.0.1:8545",
          ok: true,
          ms: 2,
          digest: "bbb",
          error: null,
          summary: { number: 3, hash: "0x94c7", tx_count: 1, gas_used: 54454 },
        },
      ],
    };
    vi.stubGlobal("fetch", mockFetch(payload));
    render(<QuorumPanel chain="bnb" endpoints={["127.0.0.1:8546", "127.0.0.1:8545"]} />);
    const { fireEvent } = await import("@testing-library/dom");
    fireEvent.click(screen.getByRole("button", { name: /ask 2 endpoints/i }));
    await waitFor(() => expect(screen.getByText(/The endpoints disagree/)).toBeTruthy());
    expect(screen.getByText(/disagreed:/)).toBeTruthy();
    expect(screen.getByText(/all 2 agreed/)).toBeTruthy();
    expect(screen.getByText("aaa")).toBeTruthy();
    expect(screen.getByText("bbb")).toBeTruthy();
  });
});

describe("keyboard-first search", () => {
  it("pressing / focuses the input, Esc clears it, and / types while focused", async () => {
    render(<Search networks={null} defaultChain="ethereum" />);
    const { fireEvent } = await import("@testing-library/dom");
    const box = screen.getByLabelText("search") as HTMLInputElement;
    expect(document.activeElement).not.toBe(box);
    fireEvent.keyDown(document.body, { key: "/" });
    expect(document.activeElement).toBe(box);
    fireEvent.change(box, { target: { value: "0xabc" } });
    // While typing in the box, "/" is text, not a shortcut.
    fireEvent.keyDown(box, { key: "/" });
    expect(document.activeElement).toBe(box);
    fireEvent.keyDown(box, { key: "Escape" });
    expect(box.value).toBe("");
  });
});
