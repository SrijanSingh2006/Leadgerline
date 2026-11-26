// Power Query M Script 04: Three-Way Batch Settlement Merge & Variance Classification
let
    GatewayRows = #"02_ingest_gateway_settlements",
    BankRows = #"03_ingest_bank_statements",

    GwBatches = Table.Group(
        GatewayRows,
        {"merchant_id", "gateway", "norm_batch_ref"},
        {
            {"settlement_batch_display", each List.Max([settlement_batch_id]), type text},
            {"payment_count", each Table.RowCount(_), Int64.Type},
            {"gw_gross", each List.Sum([gross_amount]), Currency.Type},
            {"gw_fee", each List.Sum([fee_amount]), Currency.Type},
            {"gw_refund", each List.Sum([refund_amount]), Currency.Type},
            {"gw_adjustment", each List.Sum([adjustment_amount]), Currency.Type},
            {"expected_bank_credit", each List.Sum([expected_bank_credit_line]), Currency.Type}
        }
    ),
    BankBatches = Table.Group(
        BankRows,
        {"merchant_id", "gateway", "norm_batch_ref"},
        {
            {"bank_entry_count", each Table.RowCount(_), Int64.Type},
            {"bank_posting_date", each List.Max([posting_date]), type date},
            {"actual_bank_deposit", each List.Sum([deposit_amount]), Currency.Type}
        }
    ),
    Joined = Table.NestedJoin(
        GwBatches, {"merchant_id", "gateway", "norm_batch_ref"},
        BankBatches, {"merchant_id", "gateway", "norm_batch_ref"},
        "BankSide",
        JoinKind.FullOuter
    ),
    ExpandedBank = Table.ExpandTableColumn(
        Joined,
        "BankSide",
        {"bank_entry_count", "bank_posting_date", "actual_bank_deposit"}
    ),
    AddedVariance = Table.AddColumn(
        ExpandedBank,
        "bank_variance",
        each (if [actual_bank_deposit] = null then 0 else [actual_bank_deposit]) -
             (if [expected_bank_credit] = null then 0 else [expected_bank_credit]),
        Currency.Type
    ),
    AddedStatus = Table.AddColumn(
        AddedVariance,
        "settlement_status",
        each
            if [expected_bank_credit] = null then "BANK_ONLY_CREDIT"
            else if [bank_entry_count] = null or [bank_entry_count] = 0 then "UNSETTLED_PENDING_OR_MISSING"
            else if [bank_entry_count] > 1 then "DUPLICATE_DEPOSIT"
            else if [bank_variance] < 0 then "SHORT_SETTLEMENT"
            else if [bank_variance] > 0 then "OVER_SETTLEMENT"
            else "MATCHED",
        type text
    )
in
    AddedStatus
