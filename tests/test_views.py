"""The views: what each chain's block, transaction and address page is built from."""

from __future__ import annotations

from typing import Any

from chainlab.endpoints import FallbackClient

from explorerlab.views import address_view, block_view, transaction_view
from tests.support import RecordedClient, adapter_for

EVM_BLOCK = {
    "number": "0x3",
    "hash": "0x94c7df479165822d1ab5e9845d914231a6e264ebd596b950b515c3d3567a2264",
    "parentHash": "0x0b317a5304cded18f8923e9e3f00e3977f68e721c25c8bfbd3ba375a6da701b2b",
    "timestamp": "0x6946a4b0",
    "transactions": ["0x79c9fbfe60b9c50a61cea19213b5d7e4390cc1f734e6dea6596a1c1e9f58df88"],
    "size": "0x2db",
    "gasUsed": "0xd4be",
    "gasLimit": "0x1c9c380",
    "baseFeePerGas": "0x2da4d15b1",
    "miner": "0x0000000000000000000000000000000000000000",
    "difficulty": "0x0",
    "stateRoot": "0x24cadf3fb1d272d457c52676d1dd3baadb8f0c1d94de891605b1801940d75551",
    "receiptsRoot": "0x44a4853df9d78c77ddf64e49a3ccdbb5b548bd3da5740c43664a53f74e6c0638",
    "logsBloom": "0x" + "00" * 256,
}

EVM_RECEIPT = {
    "transactionHash": "0x79c9fbfe60b9c50a61cea19213b5d7e4390cc1f734e6dea6596a1c1e9f58df88",
    "status": "0x1",
    "gasUsed": "0xd4be",
    "effectiveGasPrice": "0x3b9aca00",
    "logs": [
        {
            "logIndex": "0x0",
            "address": "0xcf7ed3acca5a467e9e704c703e8d87f634fb0fc9",
            "topics": ["0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"],
            "data": "0x" + "00" * 32,
        }
    ],
    "contractAddress": None,
}


def test_an_evm_block_carries_the_gas_fields_and_says_how_the_fee_was_averaged() -> None:
    adapter = adapter_for(
        "ethereum",
        [
            {"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": EVM_BLOCK},
            {
                "method": "eth_getTransactionReceipt",
                "params": ["0x79c9fbfe60b9c50a61cea19213b5d7e4390cc1f734e6dea6596a1c1e9f58df88"],
                "result": EVM_RECEIPT,
            },
        ],
    )
    view = block_view(adapter, 3)
    block = view["block"]
    assert block["height"] == 3
    assert block["tx_count"] == 1
    assert block["size"] == 731
    assert block["gas"]["used"] == 54462
    assert block["gas"]["limit"] == 30_000_000
    assert block["gas"]["base_fee_gwei"] == "12.252"
    assert block["fee"]["samples"] == 1
    assert block["fee"]["average"] == str(54462 * 1_000_000_000)
    assert "average over every transaction receipt" in block["fee"]["note"]
    # No recorded eth_feeHistory/full block: one number, and the page says so.
    assert block["fee"]["second"] is None
    assert block["fee"]["agree"] is None
    assert "only one fee average is shown" in block["fee"]["comparison"]
    assert view["source"]["endpoint"] == "127.0.0.1:8545"
    assert view["source"]["calls"] >= 1


def _fee_block(price_paid: int, price_offered: int) -> dict[str, Any]:
    """One transaction whose receipt and full-transaction prices can differ."""
    block = {**EVM_BLOCK, "gasUsed": hex(21_000)}
    receipt = {**EVM_RECEIPT, "gasUsed": hex(21_000), "effectiveGasPrice": hex(price_paid)}
    full = {
        **block,
        "transactions": [
            {"hash": EVM_BLOCK["transactions"][0], "gasPrice": hex(price_offered)}
        ],
    }
    adapter = adapter_for(
        "ethereum",
        [
            {"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": block},
            {
                "method": "eth_getTransactionReceipt",
                "params": [EVM_BLOCK["transactions"][0]],
                "result": receipt,
            },
            {
                "method": "eth_feeHistory",
                "params": ["0x1", "0x3", [50]],
                "result": {
                    "oldestBlock": "0x3",
                    "baseFeePerGas": [hex(1_000_000_000), hex(1_000_000_000)],
                    "gasUsedRatio": [0.5],
                    "reward": [[hex(2_000_000_000)]],
                },
            },
            {"method": "eth_getBlockByNumber", "params": ["0x3", True], "result": full},
        ],
    )
    return block_view(adapter, 3)["block"]["fee"]


def test_the_second_fee_source_is_shown_when_it_disagrees_with_the_receipts() -> None:
    fee = _fee_block(price_paid=1_000_000_000, price_offered=3_000_000_000)
    assert fee["average"] == str(21_000 * 1_000_000_000)
    assert fee["second"]["average"] == str(21_000 * 3_000_000_000)
    assert fee["second"]["samples"] == 1
    assert fee["second"]["median_priority_fee"] == str(2_000_000_000)
    assert fee["agree"] is False
    assert "neither is picked" in fee["comparison"]
    assert "eth_feeHistory" in fee["comparison"]


def test_the_second_fee_source_agrees_when_both_prices_match() -> None:
    fee = _fee_block(price_paid=2_000_000_000, price_offered=2_000_000_000)
    assert fee["second"]["average"] == fee["average"]
    assert fee["agree"] is True
    assert "agree within 1%" in fee["comparison"]


def test_a_bitcoin_block_uses_getblockstats_for_the_fee_average() -> None:
    adapter = adapter_for(
        "bitcoin",
        [
            {"method": "getblockhash", "params": [102], "result": "0xblock102"},
            {
                "method": "getblock",
                "params": ["0xblock102", 1],
                "result": {
                    "height": 102,
                    "hash": "0xblock102",
                    "previousblockhash": "0xblock101",
                    "time": 1_766_000_000,
                    "tx": ["coinbase", "spend"],
                    "size": 471,
                    "weight": 1072,
                    "difficulty": 4.65e-10,
                    "merkleroot": "0xmerkle",
                },
            },
            {
                "method": "getblockstats",
                "params": ["0xblock102"],
                "result": {"txs": 2, "avgfee": 2820, "minfee": 2820, "maxfee": 2820},
            },
        ],
    )
    view = block_view(adapter, 102)
    assert view["block"]["height"] == 102
    assert view["block"]["tx_count"] == 2
    assert view["block"]["fee"]["average"] == "2820"
    # getblockstats leaves the coinbase out of its fee figures, so one sample, not two.
    assert view["block"]["fee"]["samples"] == 1
    assert view["block"]["extra"]["weight"] == 1072


def test_a_bitcoin_transaction_gets_its_fee_and_sender_from_the_inputs() -> None:
    txid = "4c10219c88234b3123233482ba3e247c3f76e35850bfef5f8e2e60a6e3df05e1"
    adapter = adapter_for(
        "bitcoin",
        [
            {
                "method": "getrawtransaction",
                "params": [txid, True],
                "result": {
                    "txid": txid,
                    "hash": txid,
                    "version": 2,
                    "size": 222,
                    "vsize": 141,
                    "weight": 561,
                    "locktime": 0,
                    "vin": [{"txid": "a7ba64d1", "vout": 0}],
                    "vout": [{"value": 1.5, "n": 0, "scriptPubKey": {"address": "bcrt1qdest"}}],
                    "hex": "00",
                    "blockhash": "0xblock102",
                    "confirmations": 1,
                    "time": 1_766_000_000,
                    "blocktime": 1_766_000_000,
                },
            },
            {"method": "getblockheader", "params": ["0xblock102"], "result": {"height": 102}},
            {
                "method": "getrawtransaction",
                "params": [txid, 2],
                "result": {
                    "txid": txid,
                    "vin": [
                        {
                            "txid": "a7ba64d1",
                            "vout": 0,
                            "prevout": {
                                "value": 1.50002820,
                                "scriptPubKey": {
                                    "address": "bcrt1qsender",
                                    "type": "witness_v0_keyhash",
                                },
                            },
                        }
                    ],
                    "vout": [
                        {
                            "value": 1.5,
                            "n": 0,
                            "scriptPubKey": {"address": "bcrt1qdest", "type": "witness_v0_keyhash"},
                        }
                    ],
                },
            },
        ],
    )
    view = transaction_view(adapter, txid)
    transaction = view["transaction"]
    assert transaction["status"] == "confirmed"
    assert transaction["from"] == "bcrt1qsender"
    assert transaction["fee"]["amount"] == "2820"
    assert transaction["details"]["outputs"][0]["address"] == "bcrt1qdest"


def test_an_evm_transaction_shows_the_receipt_logs_and_the_fee_it_paid() -> None:
    txid = "0x79c9fbfe60b9c50a61cea19213b5d7e4390cc1f734e6dea6596a1c1e9f58df88"
    adapter = adapter_for(
        "ethereum",
        [
            {
                "method": "eth_getTransactionByHash",
                "params": [txid],
                "result": {
                    "hash": txid,
                    "blockNumber": "0x3",
                    "blockHash": "0x94c7",
                    "from": "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266",
                    "to": "0x70997970c51812dc3a010c7d01b50e0d17dc79c8",
                    "value": "0x3782dace9d90000",
                    "gas": "0x5208",
                    "gasPrice": "0x3b9aca00",
                    "nonce": "0x1",
                    "input": "0xa9059cbb" + "00" * 64,
                },
            },
            {"method": "eth_getTransactionReceipt", "params": [txid], "result": EVM_RECEIPT},
        ],
    )
    view = transaction_view(adapter, txid)
    transaction = view["transaction"]
    assert transaction["status"] == "confirmed"
    assert transaction["fee"]["amount"] == str(54462 * 1_000_000_000)
    assert transaction["details"]["input"]["selector"] == "0xa9059cbb"
    assert len(transaction["details"]["logs"]) == 1
    assert transaction["details"]["status_from_receipt"] == "success"


def test_an_evm_address_says_it_cannot_list_history_and_scans_logs_on_request() -> None:
    # The adapter checksums an EVM address before it asks the node, so the
    # recorded answers are keyed by the checksummed form.
    address = "0xCf7Ed3AccA5a467e9e704C703E8D87F634fB0Fc9"
    calls: list[dict[str, Any]] = [
        {"method": "eth_getBalance", "params": [address, "latest"], "result": "0x0"},
        {"method": "eth_blockNumber", "params": [], "result": "0x5"},
        {"method": "eth_getCode", "params": [address, "latest"], "result": "0x60006000a000"},
        {"method": "eth_getTransactionCount", "params": [address, "latest"], "result": "0x1"},
        {
            "method": "eth_getLogs",
            "params": [{"address": address, "fromBlock": "0x0", "toBlock": "0x5"}],
            "result": [
                {
                    "blockNumber": "0x5",
                    "transactionHash": "0x77f944e31efe1",
                    "address": address,
                    "topics": [],
                    "logIndex": "0x0",
                }
            ],
        },
    ]
    adapter = adapter_for("ethereum", calls)
    plain = address_view(adapter, address)["account"]
    assert plain["contract"]["is_contract"] is True
    assert plain["contract"]["code_size"] == 6
    assert plain["history"]["state"] == "unavailable"
    assert "keeps no address index" in plain["history"]["reason"]
    assert "logs" not in plain

    scanned = address_view(adapter, address, scan_logs=True)["account"]
    assert scanned["logs"]["state"] == "native"
    assert scanned["logs"]["count"] == 1
    assert scanned["logs"]["from_block"] == 0
    assert scanned["logs"]["to_block"] == 5
    assert "native value transfers leave no log" in scanned["logs"]["note"]


def test_a_bitcoin_address_shows_the_utxo_set_and_admits_what_it_cannot_show() -> None:
    address = "bcrt1qrsrkmc9xg394mtlk0cdavu7ts22qth7su38y60"
    scan = {
        "success": True,
        "height": 102,
        "total_amount": 50.5,
        "unspents": [
            {"txid": "aa", "vout": 0, "amount": 50.0, "height": 101},
            {"txid": "bb", "vout": 1, "amount": 0.5, "height": 102},
        ],
    }
    adapter = adapter_for(
        "bitcoin",
        [{"method": "scantxoutset", "params": ["start", [f"addr({address})"]], "result": scan}],
    )
    account = address_view(adapter, address)["account"]
    assert account["balance"]["amount"] == str(5_050_000_000)
    assert account["utxo_count"] == 2
    assert account["history"]["state"] == "unavailable"
    assert "no address index" in account["history"]["reason"]


def test_a_solana_address_lists_signatures_because_the_node_indexes_them() -> None:
    address = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    signature = "nfkza8CdewwfmceEhD87dkZSihwEH4kgUWtUEGF5b2S6btzRRWUMRpteiYunZ544KzL9SeCziXqKa5Z2r3UDHH7"
    adapter = adapter_for(
        "solana",
        [
            {"method": "getBalance", "params": [address], "result": {"context": {"slot": 44}, "value": 12_500_000_000}},
            {
                "method": "getAccountInfo",
                "params": [address, {"encoding": "jsonParsed"}],
                "result": {
                    "context": {"slot": 44},
                    "value": {
                        "lamports": 12_500_000_000,
                        "owner": "11111111111111111111111111111111",
                        "executable": False,
                        "rentEpoch": 0,
                        "data": {"program": "system", "parsed": [], "space": 0},
                    },
                },
            },
            {
                "method": "getSignaturesForAddress",
                "params": [address, {"limit": 25}],
                "result": [{"signature": signature, "slot": 44, "blockTime": 1_766_000_044, "err": None}],
            },
            {
                "method": "getTransaction",
                "params": [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
                "result": {
                    "slot": 44,
                    "blockTime": 1_766_000_044,
                    "transaction": {
                        "message": {
                            "accountKeys": [
                                {"pubkey": address, "signer": True, "writable": True},
                                {"pubkey": "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", "signer": False, "writable": True},
                            ],
                            "instructions": [],
                        },
                        "signatures": [signature],
                    },
                    "meta": {
                        "err": None,
                        "fee": 5000,
                        "preBalances": [10_000_000_000, 1],
                        "postBalances": [12_500_000_000, 1],
                        "logMessages": ["Program log: Transfer"],
                    },
                },
            },
        ],
    )
    account = address_view(adapter, address)["account"]
    assert account["balance"]["formatted"] == "12.5"
    assert account["history"]["state"] == "native"
    assert len(account["history"]["items"]) == 1
    assert account["history"]["items"][0]["txid"] == signature
    assert "getSignaturesForAddress" in account["history"]["note"]


def test_a_solana_block_reports_signatures_and_the_slot() -> None:
    adapter = adapter_for(
        "solana",
        [
            {
                "method": "getBlock",
                "params": [
                    42,
                    {
                        "encoding": "jsonParsed",
                        "transactionDetails": "signatures",
                        "rewards": False,
                        "maxSupportedTransactionVersion": 0,
                    },
                ],
                "result": {
                    "blockhash": "HivSrGeZ7CS7WVB5xQcPXPtjGd8ForyBnSqaRMA6Xgdc",
                    "previousBlockhash": "prev",
                    "parentSlot": 41,
                    "blockTime": 1_766_000_042,
                    "blockHeight": 1042,
                    "signatures": ["sig1", "sig2"],
                    "rewards": [],
                },
            }
        ],
    )
    view = block_view(adapter, 42)
    assert view["block"]["height"] == 42
    assert view["block"]["tx_count"] == 2
    assert view["block"]["extra"]["parent_slot"] == 41


def test_a_fallback_shows_up_in_the_provenance_of_the_view() -> None:
    """The first endpoint in the list is dead; the view says it fell back."""
    from chainlab.errors import TransportError

    class Dead:
        endpoint = type("E", (), {"label": "127.0.0.1:1"})()

        def call(self, method: str, *params: Any) -> Any:
            raise TransportError("cannot reach 127.0.0.1:1: connection refused")

        def close(self) -> None:
            return None

    recorded = RecordedClient(
        [{"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": EVM_BLOCK}],
        label="127.0.0.1:8545",
    )
    adapter = adapter_for("ethereum", [])
    adapter.client = FallbackClient([Dead(), recorded], chain="ethereum")
    view = block_view(adapter, 3)
    assert view["source"]["fallback"] is True
    assert view["source"]["endpoint"] == "127.0.0.1:8545"
    assert view["source"]["attempts"][0]["ok"] is False
    assert "connection refused" in view["source"]["attempts"][0]["error"]


# -- fixes found in review (each test fails on the code before it) -------------
from explorerlab.views import _fee_summary, _solana_data_len  # noqa: E402


def test_the_fee_average_is_exact_past_two_to_the_53() -> None:
    # A float mean of these is 2 wei off: fees in wei pass 2**53 at about 0.009 ETH.
    fees = [3, 2**60 + 1]
    summary = _fee_summary(fees)
    assert summary["average"] == str((3 + 2**60 + 1) // 2)


def test_an_empty_evm_block_has_zero_utilisation_and_says_why_there_is_no_fee() -> None:
    empty = {**EVM_BLOCK, "transactions": [], "gasUsed": "0x0"}
    adapter = adapter_for("ethereum", [{"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": empty}])
    block = block_view(adapter, 3)["block"]
    assert block["gas"]["utilization"] == 0.0
    assert block["fee"]["note"] == "no transactions in this block, so there is no fee to average"


def test_the_fee_note_says_how_many_receipts_were_averaged_when_some_are_missing() -> None:
    txids = [EVM_RECEIPT["transactionHash"], "0x" + "aa" * 32]
    adapter = adapter_for(
        "ethereum",
        [
            {"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": {**EVM_BLOCK, "transactions": txids}},
            {"method": "eth_getTransactionReceipt", "params": [txids[0]], "result": EVM_RECEIPT},
            {"method": "eth_getTransactionReceipt", "params": [txids[1]], "result": None},
        ],
    )
    fee = block_view(adapter, 3)["block"]["fee"]
    assert fee["samples"] == 1
    assert fee["note"] == "average over 1 of the block's 2 transaction receipts, not the whole block"


def test_a_zero_effective_gas_price_is_a_price_not_a_gap() -> None:
    txid = EVM_RECEIPT["transactionHash"]
    raw = {"hash": txid, "from": "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266", "to": None, "value": "0x0",
           "gas": "0x5208", "gasPrice": "0x3b9aca00", "nonce": "0x0", "input": "0x", "blockNumber": "0x3"}
    receipt = {**EVM_RECEIPT, "effectiveGasPrice": "0x0", "logs": []}
    adapter = adapter_for(
        "ethereum",
        [
            {"method": "eth_getTransactionByHash", "params": [txid], "result": raw},
            {"method": "eth_getTransactionReceipt", "params": [txid], "result": receipt},
        ],
    )
    details = transaction_view(adapter, txid)["transaction"]["details"]
    assert details["gas_price"] == 0


def test_getblockstats_is_asked_for_the_block_shown_not_whatever_is_at_its_height() -> None:
    stale = "00" * 31 + "57"
    adapter = adapter_for(
        "bitcoin",
        [
            {"method": "getblock", "params": [stale, 1], "result": {"height": 102, "hash": stale, "tx": ["c0" * 32]}},
            {"method": "getblockstats", "params": [stale], "result": {"txs": 1, "avgfee": 0, "minfee": 0, "maxfee": 0}},
            {"method": "getblockstats", "params": [102], "result": {"txs": 9, "avgfee": 999, "minfee": 1, "maxfee": 5000}},
        ],
    )
    fee = block_view(adapter, stale)["block"]["fee"]
    assert fee["average"] == "0" and fee["samples"] == 0


def test_a_coinbase_transaction_is_not_blamed_on_txindex() -> None:
    txid = "c0" * 32
    payload = {"txid": txid, "vin": [{"coinbase": "0101", "sequence": 4294967295}],
               "vout": [{"n": 0, "value": 50.0, "scriptPubKey": {"address": "bcrt1qminer", "type": "witness_v0_keyhash"}}],
               "confirmations": 1}
    adapter = adapter_for(
        "bitcoin",
        [
            {"method": "getrawtransaction", "params": [txid, True], "result": payload},
            {"method": "getrawtransaction", "params": [txid, 2], "result": payload},
        ],
    )
    details = transaction_view(adapter, txid)["transaction"]["details"]
    assert "coinbase" in details["inputs_note"] and "txindex" not in details["inputs_note"]


def test_a_solana_account_size_is_its_data_size_not_the_number_of_parsed_keys() -> None:
    token_account = {"data": {"program": "spl-token", "space": 165,
                              "parsed": {"type": "account", "info": {"mint": "x"}}}}
    assert _solana_data_len(token_account) == 165
    raw_account = {"data": ["AAECAwQ=", "base64"]}
    assert _solana_data_len(raw_account) == 5
    assert _solana_data_len({"data": ["not base64!", "base64"]}) is None


def test_a_node_that_refuses_getaccountinfo_does_not_sink_the_solana_page() -> None:
    address = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    adapter = adapter_for(
        "solana",
        [
            {"method": "getBalance", "params": [address], "result": {"context": {"slot": 44}, "value": 1}},
            {"method": "getAccountInfo", "params": [address, {"encoding": "jsonParsed"}],
             "error": {"code": -32010, "message": "excluded from account secondary indexes"}},
            {"method": "getSignaturesForAddress", "params": [address, {"limit": 25}], "result": []},
        ],
    )
    account = address_view(adapter, address)["account"]
    assert account["account"]["data_len"] is None
    assert account["balance"]["amount"] == "1"
