import { useState } from "react";
import { ApiError, quorumPath, api } from "./api";
import { Badge, ErrorBox } from "./components";
import { numberText, shortHash } from "./format";
import type { QuorumPayload } from "./types";

type Call = "blockNumber" | "block" | "balance" | "tx" | "code";

const CALLS: { value: Call; label: string; needsValue: boolean; hint: string }[] = [
  { value: "blockNumber", label: "latest block height", needsValue: false, hint: "" },
  { value: "block", label: "block by height or hash", needsValue: true, hint: "1, or a 0x block hash" },
  { value: "balance", label: "balance of an address", needsValue: true, hint: "0x address" },
  { value: "code", label: "contract code at an address", needsValue: true, hint: "0x address" },
  { value: "tx", label: "transaction by hash", needsValue: true, hint: "0x transaction hash" },
];

function summaryText(call: string, summary: unknown): string {
  if (summary === null || summary === undefined) return "null";
  if (call === "blockNumber") return String(summary);
  if (typeof summary === "object") {
    const body = summary as Record<string, unknown>;
    if (call === "block") return `#${numberText(body.number as number)} ${shortHash(String(body.hash ?? ""), 12, 6)} · ${numberText(body.tx_count as number)} tx`;
    if (call === "balance") return `${body.formatted} ${body.symbol}`;
    if (call === "code") return body.is_contract ? `contract, ${body.code_size} bytes` : "no code (an account)";
    if (call === "tx") return `${shortHash(String(body.hash ?? ""), 12, 6)} in block ${numberText(body.block as number)}`;
  }
  return JSON.stringify(summary).slice(0, 120);
}

/**
 * Quorum mode: the same read-only question asked of every configured endpoint.
 * This is the panel that makes the explorer worth trusting: a node that is
 * behind or censoring shows up as a split, not as the truth.
 */
export function QuorumPanel({ chain, endpoints }: { chain: string; endpoints: string[] }) {
  const [call, setCall] = useState<Call>("blockNumber");
  const [value, setValue] = useState("");
  const [result, setResult] = useState<QuorumPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const selected = CALLS.find((entry) => entry.value === call)!;

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResult(await api<QuorumPayload>(quorumPath(chain, call, value.trim())));
    } catch (failure) {
      setResult(null);
      setError(failure instanceof ApiError ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  const verdict =
    result === null
      ? null
      : result.agree === true
        ? { tone: "good" as const, text: `All ${result.answered} endpoints agree.` }
        : result.agree === false
          ? { tone: "bad" as const, text: `The endpoints disagree: ${Object.keys(result.groups).length} different answers.` }
          : { tone: "warn" as const, text: `Only ${result.answered} of ${result.participants} endpoints answered, so there is nothing to compare.` };

  return (
    <div className="quorum">
      <p className="muted">
        Ask every endpoint for {chain} the same read-only question, in parallel, and compare the answers.
        A node that is behind or censoring disagrees with the others.
      </p>
      <div className="quorum-form">
        <label>
          <span>call</span>
          <select value={call} onChange={(event) => setCall(event.target.value as Call)}>
            {CALLS.map((entry) => (
              <option key={entry.value} value={entry.value}>
                {entry.label}
              </option>
            ))}
          </select>
        </label>
        {selected.needsValue ? (
          <label>
            <span>{selected.hint}</span>
            <input value={value} onChange={(event) => setValue(event.target.value)} placeholder={selected.hint} />
          </label>
        ) : null}
        <button type="button" onClick={() => void run()} disabled={busy}>
          {busy ? "asking…" : `ask ${endpoints.length} endpoints`}
        </button>
      </div>
      {error ? <ErrorBox error={error} /> : null}
      {result ? (
        <div className="quorum-result">
          <div className="quorum-verdict">
            <Badge tone={verdict!.tone}>{verdict!.text}</Badge>
            <span className="muted mono">
              {result.method}({result.params.map((param) => JSON.stringify(param)).join(", ")})
            </span>
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>endpoint</th>
                <th>answer</th>
                <th>digest</th>
                <th>ms</th>
              </tr>
            </thead>
            <tbody>
              {result.summaries.map((answer) => (
                <tr key={answer.endpoint} className={answer.ok ? "" : "row-bad"}>
                  <td className="mono">{answer.endpoint}</td>
                  <td>{answer.ok ? summaryText(result.call, answer.summary) : answer.error}</td>
                  <td className="mono muted">{answer.digest ?? "—"}</td>
                  <td className="mono muted">{answer.ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.history.length > 0 ? (
            <div className="quorum-history">
              <h3>history</h3>
              <p className="muted">
                The last {result.history.length} comparison{result.history.length === 1 ? "" : "s"} for{" "}
                {chain}, kept in memory only — a restart forgets them.
              </p>
              <ul>
                {result.history.map((entry, index) => (
                  <li key={`${entry.at}-${index}`}>
                    <span className="mono muted">{new Date(entry.at * 1000).toLocaleTimeString()}</span>{" "}
                    <span className="mono">
                      {entry.call}
                      {entry.value ? ` ${entry.value}` : ""}
                    </span>{" "}
                    {entry.agree === true ? (
                      <span>all {entry.answered} agreed</span>
                    ) : entry.agree === false ? (
                      <span>
                        disagreed: <span className="mono">{entry.disagreed.join(", ")}</span>
                      </span>
                    ) : (
                      <span>
                        only {entry.answered} of {entry.participants} answered
                      </span>
                    )}
                    {entry.failed.length > 0 ? (
                      <span className="muted">
                        {" "}
                        · no answer from <span className="mono">{entry.failed.join(", ")}</span>
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
