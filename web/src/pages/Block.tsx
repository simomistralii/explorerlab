import { networkPath } from "../api";
import { useResource } from "../hooks";
import { ErrorBox, Field, HashLink, Loading, Panel, SourceLine } from "../components";
import { ago, bytesText, formatTime, groupDigits, numberText } from "../format";
import { routeHash } from "../router";
import type { BlockView } from "../types";

export function BlockPage({ chain, id }: { chain: string; id: string }) {
  const { data, error, loading } = useResource<BlockView>(networkPath(chain, `block/${encodeURIComponent(id)}`));
  if (loading) return <Loading what="the block" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const block = data.block;
  const gas = block.gas;
  return (
    <div className="stack">
      <header className="page-head">
        <div>
          <div className="eyebrow">{chain} block</div>
          <h1 className="mono">
            #{numberText(block.height)} <span className="muted small">{formatTime(block.timestamp)}</span>
          </h1>
        </div>
        <div className="page-head-meta mono muted">{block.hash}</div>
      </header>

      <Panel title="Block">
        <div className="fields">
          <Field label="height">{numberText(block.height)}</Field>
          <Field label="hash">{block.hash}</Field>
          <Field label="parent">
            {block.parent_hash ? (
              <HashLink
                value={block.parent_hash}
                href={routeHash({ name: "block", chain, id: block.parent_hash })}
              />
            ) : (
              "—"
            )}
          </Field>
          <Field label="time" mono={false}>
            {formatTime(block.timestamp)} <span className="muted">{ago(block.timestamp)}</span>
          </Field>
          <Field label="transactions">{numberText(block.tx_count)}</Field>
          <Field label="size">{bytesText(block.size)}</Field>
          {gas ? (
            <>
              <Field label="gas used">{numberText(gas.used)}</Field>
              <Field label="gas limit">{numberText(gas.limit)}</Field>
              <Field label="utilisation">{gas.utilization === null ? "—" : `${(gas.utilization * 100).toFixed(1)}%`}</Field>
              <Field label="base fee">{gas.base_fee_gwei ?? numberText(gas.base_fee)} gwei</Field>
            </>
          ) : null}
          {block.fee ? (
            <>
              <Field label="average fee">{block.fee.average_gwei ?? groupDigits(block.fee.average ?? "—")} gwei</Field>
              {block.fee.second && block.fee.agree === false ? (
                <Field label="average fee (second source)">
                  {block.fee.second.average_gwei ?? groupDigits(block.fee.second.average)} gwei
                </Field>
              ) : null}
              <Field label="fee samples" wide>
                {block.fee.note}
                {block.fee.comparison ? <> — {block.fee.comparison}</> : null}
              </Field>
            </>
          ) : null}
          {block.extra
            ? Object.entries(block.extra)
                .filter(([, value]) => value !== null && value !== undefined)
                .map(([key, value]) => (
                  <Field key={key} label={key.replaceAll("_", " ")}>
                    {typeof value === "object" ? JSON.stringify(value) : String(value)}
                  </Field>
                ))
            : null}
        </div>
        <SourceLine source={data.source} />
      </Panel>

      <Panel title={`Transactions (${block.tx_count})`} aside={<span className="muted">first {block.txids.length}</span>}>
        {block.txids.length === 0 ? (
          <p className="muted">This block has no transactions.</p>
        ) : (
          <ul className="tx-list">
            {block.txids.map((txid, index) => (
              <li key={txid}>
                <span className="muted mono">{index}</span>
                <a className="mono link" href={routeHash({ name: "transaction", chain, hash: txid })}>
                  {txid}
                </a>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
