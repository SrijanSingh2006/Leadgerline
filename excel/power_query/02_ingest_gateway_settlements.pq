// Power Query M Script 02: Ingest & Normalize Gateway Settlement Detail
let
    pDataFolder = "C:\\Users\\srijan\\Desktop\\ledger\\sample_data\\demo",
    Source = Csv.Document(
        File.Contents(pDataFolder & "\\gateway_settlements_demo.csv"),
        [Delimiter = ",", Columns = 11, Encoding = 65001, QuoteStyle = QuoteStyle.Csv]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(PromotedHeaders, {
        {"source_entry_id", type text},
        {"merchant_id", type text},
        {"gateway", type text},
        {"payment_reference", type text},
        {"payment_date", type date},
        {"settlement_batch_id", type text},
        {"gross_amount", Currency.Type},
        {"fee_amount", Currency.Type},
        {"refund_amount", Currency.Type},
        {"adjustment_amount", Currency.Type},
        {"currency", type text}
    }),
    CleanedKeys = Table.TransformColumns(Typed, {
        {"merchant_id", each Text.Upper(Text.Trim(_)), type text},
        {"gateway", each Text.Upper(Text.Trim(_)), type text}
    }),
    AddedNormPaymentRef = Table.AddColumn(
        CleanedKeys,
        "norm_payment_ref",
        each Text.Upper(Text.Select([payment_reference], {"A".."Z", "a".."z", "0".."9"})),
        type text
    ),
    AddedNormBatchRef = Table.AddColumn(
        AddedNormPaymentRef,
        "norm_batch_ref",
        each Text.Upper(Text.Select([settlement_batch_id], {"A".."Z", "a".."z", "0".."9"})),
        type text
    ),
    AddedExpectedBankCredit = Table.AddColumn(
        AddedNormBatchRef,
        "expected_bank_credit_line",
        each [gross_amount] - [fee_amount] - [refund_amount] + [adjustment_amount],
        Currency.Type
    )
in
    AddedExpectedBankCredit
