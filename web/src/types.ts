export type Attempt = {
  endpoint: string;
  ok: boolean;
  ms?: number;
  error?: string;
};

export type Source = {
  chain: string;
  endpoint: string;
  endpoints_used: string[];
  fallback: boolean;
  calls: number;
  attempts: Attempt[];
};

export type Status = {
  state: "ok" | "down" | "unknown";
  height?: number | null;
  latency_ms?: number;
  endpoint?: string | null;
  endpoints?: string[];
  fallback?: boolean;
  attempts?: Attempt[];
  error?: string;
  chain_id?: number;
  expected_chain_id?: number | null;
  chain_id_matches?: boolean | null;
  slot?: number;
  network?: string;
  headers?: number;
};

export type Network = {
  chain: string;
  name: string;
  symbol: string;
  kind: "evm" | "bitcoin" | "solana" | string;
  network: string;
  endpoints: string[];
  status: Status;
};

export type NetworksPayload = {
  networks: Network[];
  config_path: string;
  read_only: boolean;
  version: string;
};

export type Amount = { amount: string; formatted: string; symbol: string };

export type BlockBody = {
  height: number | null;
  hash: string | null;
  parent_hash: string | null;
  timestamp: number | null;
  tx_count: number;
  txids: string[];
  size: number | null;
  gas?: {
    used: number | null;
    limit: number | null;
    base_fee: number | null;
    base_fee_gwei: string | null;
    utilization: number | null;
  };
  fee?: {
    samples: number;
    average: string | null;
    average_gwei?: string | null;
    min: string | null;
    max: string | null;
    note: string;
    second?: {
      samples: number;
      average: string;
      average_gwei: string | null;
      base_fee: string | null;
      median_priority_fee: string | null;
      note: string;
    } | null;
    agree?: boolean | null;
    comparison?: string;
  };
  miner?: string | null;
  difficulty?: number | null;
  extra?: Record<string, unknown>;
};

export type BlockView = { view: "block"; chain: string; block: BlockBody; source: Source };

export type TransactionBody = {
  txid: string;
  block_height: number | null;
  block_time: number | null;
  from: string | null;
  to: string | null;
  value: Amount | null;
  fee: Amount | null;
  status: string;
  details: Record<string, unknown>;
};

export type TransactionView = {
  view: "transaction";
  chain: string;
  transaction: TransactionBody;
  source: Source;
};

export type AddressBody = {
  balance: Amount | null;
  note?: string;
  nonce?: number | null;
  contract?: { is_contract: boolean; code_size: number; code_hash: string | null };
  account?: Record<string, unknown>;
  utxos?: { txid: string; vout: number; value: Amount; height: number | null }[];
  utxo_count?: number;
  history: {
    state: "native" | "unavailable";
    reason: string;
    alternative?: string;
    items?: Record<string, unknown>[];
    note?: string;
  };
  logs?: {
    state: "native" | "error";
    from_block?: number;
    to_block?: number;
    count?: number;
    reason?: string;
    note?: string;
    items?: { block: number | null; txid: string; address: string; topics: string[]; log_index: number | null }[];
  };
};

export type AddressView = { view: "address"; chain: string; address: string; account: AddressBody; source: Source };

export type QuorumAnswer = {
  endpoint: string;
  ok: boolean;
  ms: number;
  digest: string | null;
  error: string | null;
  summary: unknown;
};

export type QuorumHistoryEntry = {
  at: number;
  call: string;
  value: string;
  agree: boolean | null;
  answered: number;
  participants: number;
  disagreed: string[];
  failed: string[];
  digests: Record<string, string | null>;
};

export type QuorumPayload = {
  view: "quorum";
  chain: string;
  call: string;
  value: string;
  method: string;
  params: unknown[];
  participants: number;
  answered: number;
  agree: boolean | null;
  groups: Record<string, string[]>;
  answers: { endpoint: string; ok: boolean; ms: number; digest: string | null; error?: string }[];
  summaries: QuorumAnswer[];
  history: QuorumHistoryEntry[];
};

export type SearchPayload = {
  query: string;
  chain: string;
  kind: "block" | "transaction" | "address";
  value: string;
  note: string;
  view: string;
};

export type NetworkPayload = {
  chain: string;
  name: string;
  symbol: string;
  kind: string;
  network: string;
  decimals: number;
  chain_id: number | null;
  finality_depth: number;
  notes: string;
  endpoints: string[];
  allow_nonlocal: boolean;
  capabilities: Record<string, string>;
  status: Status;
  quorum: boolean;
};

export type ConfigPayload = {
  config_path: string;
  chains: {
    chain: string;
    name: string;
    symbol: string;
    kind: string;
    network: string;
    endpoints: string[];
    allow_nonlocal: boolean;
    auth: string;
  }[];
  policy: { hosted_providers_and_explorers_refused: number; local_only: string; note: string };
  read_only: boolean;
};
