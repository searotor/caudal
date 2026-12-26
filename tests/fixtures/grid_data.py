# ruff: noqa: E501
"""Invented test data for the import grid (SPEC 6.7).

Kept as Python, not as data files, because versioned data files are refused (REP-I2).
``DEV3_DEMO_GOLDEN`` and ``DEV3_PREVIEW`` were produced by the code of commit 25ebcab
(0.1.0.dev3) from the invented demo; ``COPY_GUARD_CASES`` is shared by the Python and JS
copy guards.
"""

from typing import Any

COPY_GUARD_CASES: Any = [
    {"input": "=SUMA(A1:A3)", "output": "'=SUMA(A1:A3)"},
    {"input": '=HYPERLINK("x")', "output": '\'=HYPERLINK("x")'},
    {"input": "+1", "output": "'+1"},
    {"input": "@x", "output": "'@x"},
    {"input": "\tx", "output": "'\tx"},
    {"input": "\rx", "output": "'\rx"},
    {"input": "\nx", "output": "'\nx"},
    {"input": "-x", "output": "'-x"},
    {"input": "-", "output": "'-"},
    {"input": "- 5", "output": "'- 5"},
    {"input": "-=1", "output": "'-=1"},
    {"input": "-5", "output": "-5"},
    {"input": "-61,20", "output": "-61,20"},
    {"input": "-,5", "output": "-,5"},
    {"input": "-.5", "output": "-.5"},
    {"input": "texto normal", "output": "texto normal"},
    {"input": "12-3=9", "output": "12-3=9"},
    {"input": " =x", "output": "' =x"},
    {"input": "", "output": ""},
    {"input": "<script>alert(1)</script>", "output": "<script>alert(1)</script>"},
    {"input": "-1+1", "output": "'-1+1"},
    {"input": "-2+3+cmd|' /C calc'!A0", "output": "'-2+3+cmd|' /C calc'!A0"},
    {"input": "-1,5", "output": "-1,5"},
    {"input": " =1+1", "output": "' =1+1"},
]

DEV3_DEMO_GOLDEN: Any = {
    "movement": {
        "rows": 1398,
        "columns": [
            "account_id",
            "amount",
            "amount_base",
            "cash_account_id",
            "category_id",
            "category_rule_id",
            "category_source",
            "cost_estimated",
            "cost_override",
            "counterparty",
            "currency",
            "dedupe_key",
            "description",
            "external_id",
            "fee",
            "import_batch_id",
            "instrument_id",
            "origin",
            "price",
            "reconciliation_kind",
            "reconciliation_snapshot_id",
            "seq",
            "split_from",
            "split_to",
            "tax",
            "trade_date",
            "transfer_peer_id",
            "type",
            "units",
            "value_date",
        ],
        "sha256": "011c991212a8041c8f6792f7337233878433dc1d1a25de43f2761597e916266b",
    },
    "position_snapshot": {
        "rows": 9,
        "columns": ["account_id", "as_of", "complete", "id", "import_batch_id", "reviewed_at"],
        "sha256": "0458a5a3a21ecb0af38f8050621e1e274c546202cc55e04d8ddd8afa578af6b2",
    },
    "declared_position": {
        "rows": 17,
        "columns": [
            "cost",
            "currency",
            "id",
            "instrument_id",
            "price",
            "price_date",
            "snapshot_id",
            "units",
            "value",
        ],
        "sha256": "91d38db9a151a109bb031cd50e17238f7e9ec9a09871b400cac487dbfa347b9a",
    },
    "price": {
        "rows": 10310,
        "columns": [
            "currency",
            "id",
            "import_batch_id",
            "instrument_id",
            "needs_review",
            "on_date",
            "price",
            "provider",
            "source",
        ],
        "sha256": "9da8ae8dba74a17d04571fcc14e0cbf54042d83ab0272fbc31314209f96bb624",
    },
}

DEV3_PREVIEW: Any = {
    "profile": "schema: 1\n"
    "name: Invented cash statement\n"
    "kind: cash\n"
    "match:\n"
    '  headers: ["fecha", "concepto", "importe"]\n'
    'file: {type: csv, encoding: utf-8, delimiter: ";"}\n'
    "table: {header: {row: 1}, order: ascending}\n"
    "columns:\n"
    '  date: "fecha"\n'
    '  description: "concepto"\n'
    '  amount: "importe"\n'
    'formats: {date: ["%d/%m/%Y"], decimal: ",", thousands: none}\n'
    "amount: {mode: signed}\n"
    "types: {source: description, otherwise: by_sign}\n",
    "batch": {
        "id": 1,
        "created_at": "2026-12-22T17:43:55.563Z",
        "source": "profile",
        "profile_id": 1,
        "profile_sha256": "f96abb8591d63c70174a7296252a05676ae39ada95aef1dfe37e947c1907b380",
        "kind": "cash",
        "account_id": 1,
        "file_sha256": "5b9170286bc7110c0444926640d4dbaf7d2ca66eb13e36fed28486c309d3d895",
        "file_name": "import",
        "file_size": 90,
        "status": "preview",
        "counts": '{"ok":3,"duplicate":0,"skipped":0,"ignored":0,"error":0}',
        "created_by": "user:1",
        "committed_at": None,
        "state": '{"opts":{"kind":"cash","order":"ascending"},"accounts":{},"instruments":[],"pairs":[],"ack_dedupe":false,"move_opening":false,"categories":[],"category_fp":"79e8db9c360288a526566b29ace5c7c824b447661143934d2f505fd451e09d4d","warnings":[],"warnings_omitted":0,"type_mapping":[["Uno","withdrawal"],["Dos","contribution"]],"ignored":0,"skipped":0,"balances":[],"match_accepted":[],"match_dismissed":[]}',
    },
    "rows": [
        {
            "batch_id": 1,
            "sheet_index": 1,
            "row_number": 2,
            "status": "ok",
            "payload": '{"account_ref":null,"amount":"-4.50","balance":null,"by_sign":true,"counterparty":null,"currency":"","dedupe_key":"06a420f478c11b00b4bfcdf92f48e5b374ac62921cdcfb7103333b1eb01dd2f1","description":"Uno","external_id":null,"k":"cash","proposed_category_id":null,"ref":[1,2,null],"trade_date":"2025-01-03","type":"withdrawal","value_date":null}',  # gitleaks:allow (invented dedupe hash)
            "error_code": None,
            "error_field": None,
        },
        {
            "batch_id": 1,
            "sheet_index": 1,
            "row_number": 3,
            "status": "ok",
            "payload": '{"account_ref":null,"amount":"1500.00","balance":null,"by_sign":true,"counterparty":null,"currency":"","dedupe_key":"717f0ff167b387dc78ec224f97f52120fdb372615453626f7df991abf556800d","description":"Dos","external_id":null,"k":"cash","proposed_category_id":null,"ref":[1,3,null],"trade_date":"2025-01-04","type":"contribution","value_date":null}',  # gitleaks:allow (invented dedupe hash)
            "error_code": None,
            "error_field": None,
        },
        {
            "batch_id": 1,
            "sheet_index": 1,
            "row_number": 4,
            "status": "ok",
            "payload": '{"account_ref":null,"amount":"1500.00","balance":null,"by_sign":true,"counterparty":null,"currency":"","dedupe_key":"717f0ff167b387dc78ec224f97f52120fdb372615453626f7df991abf556800d","description":"Dos","external_id":null,"k":"cash","proposed_category_id":null,"ref":[1,4,null],"trade_date":"2025-01-04","type":"contribution","value_date":null}',  # gitleaks:allow (invented dedupe hash)
            "error_code": None,
            "error_field": None,
        },
    ],
}

# The twelve demo profiles (SPEC 6.8.15 T2): the eight files of DEV3_DEMO_GOLDEN and then the four
# other ones, in the same database. Produced by the code of commit e5458e9 (before block T).
HEAD_DEMO_GOLDEN_ALL: Any = {
    "movement": {
        "rows": 1398,
        "columns": [
            "account_id",
            "amount",
            "amount_base",
            "cash_account_id",
            "category_id",
            "category_rule_id",
            "category_source",
            "cost_estimated",
            "cost_override",
            "counterparty",
            "currency",
            "dedupe_key",
            "description",
            "external_id",
            "fee",
            "import_batch_id",
            "instrument_id",
            "origin",
            "price",
            "reconciliation_kind",
            "reconciliation_snapshot_id",
            "seq",
            "split_from",
            "split_to",
            "tax",
            "trade_date",
            "transfer_peer_id",
            "type",
            "units",
            "value_date",
        ],
        "sha256": "011c991212a8041c8f6792f7337233878433dc1d1a25de43f2761597e916266b",
    },
    "position_snapshot": {
        "rows": 18,
        "columns": ["account_id", "as_of", "complete", "id", "import_batch_id", "reviewed_at"],
        "sha256": "c420c7c51ae72953b2b7ae475b0e0ccb3816813ea447f1a06947e7953a5fda99",
    },
    "declared_position": {
        "rows": 34,
        "columns": [
            "cost",
            "currency",
            "id",
            "instrument_id",
            "price",
            "price_date",
            "snapshot_id",
            "units",
            "value",
        ],
        "sha256": "e25b930dffbdccbfec1a678e098745ec5a41516783253403e49acde16300dd1e",
    },
    "price": {
        "rows": 10310,
        "columns": [
            "currency",
            "id",
            "import_batch_id",
            "instrument_id",
            "needs_review",
            "on_date",
            "price",
            "provider",
            "source",
        ],
        "sha256": "9da8ae8dba74a17d04571fcc14e0cbf54042d83ab0272fbc31314209f96bb624",
    },
}
