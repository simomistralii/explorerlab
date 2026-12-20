import { useState } from "react";
import { networkPath } from "../api";
import { useResource } from "../hooks";
import { Badge, Copy, ErrorBox, Field, Loading, Panel, SourceLine } from "../components";
import { amountText, formatTime, numberText, shortHash } from "../format";
import { routeHash } from "../router";
import type { AddressView } from "../types";

export function AddressPage({ chain, address }: { chain: string; address: string }) {
  const [scan, setScan] = useState(false);
  const suffix = scan ? `address/${encodeURIComponent(address)}?logs=1&range=1000` : `address/${encodeURIComponent(address)}`;
  const { data, error, loading } = useResource<AddressView>(networkPath(chain, suffix));
  if (loading) return <Loading what="the address" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const account = data.account;
  const history = account.history;

  return (
    <div className="stack">
      <header className="page-head">
        <div>
          <div className="eyebrow">{chain} address</div>
          <h1 className="mono hash-title break">{address}</h1>
        </div>
        <Copy value={address} />
      </header>

      <Panel title="Account">
        <div className="fields">
          <Field label="balance">{amountText(account.balance)}</Field>
          {account.nonce !== undefined ? <Field label="nonce">{numberText(account.nonce)}</Field> : null}
          {account.contract ? (
            <Field label="contract">
              {account.contract.is_contract ? (
                <Badge tone="good">contract, {numberText(account.contract.code_size)} bytes of code</Badge>
              ) : (
                <Badge>no code: an account, not a contract</Badge>
              )}
            </Field>
          ) : null}
          {account.contract?.code_hash ? (
            <Field label="code hash (keccak-256)">{account.contract.code_hash}</Field>
          ) : null}
          {account.utxo_count !== undefined ? (
            <Field label="unspent outputs">{numberText(account.utxo_count)}</Field>
          ) : null}
          {account.account
            ? Object.entries(account.account)
                .filter(([, value]) => value !== null && value !== undefined)
                .map(([key, value]) => (
                  <Field key={key} label={key.replaceAll("_", " ")}>
                    {typeof value === "boolean" ? String(value) : String(value)}
                  </Field>
                ))
            : null}
          {account.note ? (
            <Field label="note" mono={false} wide>
              {account.note}
            </Field>
          ) : null}
        </div>
        <SourceLine source={data.source} />
      </Panel>

      <Panel title="Recent transactions">
        {history.state === "unavailable" ? (
          <div className="honest">
            <Badge tone="warn">this node cannot answer that</Badge>
            <p>{history.reason}</p>
            {history.alternative ? <p className="muted">{history.alternative}</p> : null}
            {/* Any EVM chain can scan its logs; the view says it is one by carrying contract info. */}
            {account.contract ? (
              <button type="button" onClick={() => setScan((value) => !value)}>
                {scan ? "hide the log scan" : "scan the last 1,000 blocks of logs instead"}
              </button>
            ) : null}
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>signature</th>
                <th>slot</th>
                <th>time</th>
                <th>direction</th>
                <th>counterparty</th>
                <th>amount</th>
              </tr>
            </thead>
            <tbody>
              {(history.items ?? []).map((item, index) => (
                <tr key={index}>
                  <td className="mono">
                    <a className="link mono" href={routeHash({ name: "transaction", chain, hash: String(item.txid) })}>
                      {shortHash(String(item.txid), 10, 6)}
                    </a>
                  </td>
                  <td className="mono">{numberText(item.slot as number)}</td>
                  <td className="muted">{formatTime(item.block_time as number)}</td>
                  <td>{String(item.direction ?? "—")}</td>
                  <td className="mono muted">{item.counterparty ? shortHash(String(item.counterparty), 8, 6) : "—"}</td>
                  <td className="mono">
                    {item.amount ? amountText(item.amount as { formatted: string; symbol: string }) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {history.note ? <p className="muted small">{history.note}</p> : null}
      </Panel>

      {account.logs ? (
        <Panel title="Contract events in the scanned range">
          {account.logs.state === "error" ? (
            <p className="bad">{account.logs.reason}</p>
          ) : (
            <>
              <p className="muted small">
                eth_getLogs from block {numberText(account.logs.from_block)} to {numberText(account.logs.to_block)}:{" "}
                {numberText(account.logs.count)} event{account.logs.count === 1 ? "" : "s"}. {account.logs.note}
              </p>
              {(account.logs.items ?? []).length > 0 ? (
                <table className="table">
                  <thead>
                    <tr>
                      <th>block</th>
                      <th>transaction</th>
                      <th>topics</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(account.logs.items ?? []).map((item, index) => (
                      <tr key={index}>
                        <td className="mono">{numberText(item.block)}</td>
                        <td className="mono">
                          <a className="link mono" href={routeHash({ name: "transaction", chain, hash: item.txid })}>
                            {shortHash(item.txid, 10, 6)}
                          </a>
                        </td>
                        <td className="mono small muted">{item.topics.length} topics</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
            </>
          )}
        </Panel>
      ) : null}

      {account.utxos && account.utxos.length > 0 ? (
        <Panel title={`Unspent outputs (${account.utxos.length})`}>
          <table className="table">
            <thead>
              <tr>
                <th>txid</th>
                <th>vout</th>
                <th>value</th>
                <th>height</th>
              </tr>
            </thead>
            <tbody>
              {account.utxos.map((utxo, index) => (
                <tr key={index}>
                  <td className="mono">
                    <a className="link mono" href={routeHash({ name: "transaction", chain, hash: utxo.txid })}>
                      {shortHash(utxo.txid, 10, 6)}
                    </a>
                  </td>
                  <td className="mono">{utxo.vout}</td>
                  <td className="mono">{amountText(utxo.value)}</td>
                  <td className="mono muted">{numberText(utxo.height)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            Total unspent: {account.utxos.reduce((sum, utxo) => sum + BigInt(utxo.value.amount), 0n).toString()}{" "}
            sats across {account.utxos.length} output{account.utxos.length === 1 ? "" : "s"}
          </p>
        </Panel>
      ) : null}
    </div>
  );
}
