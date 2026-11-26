// Power Query M Script 03: Ingest & Normalize Bank Statements (with bank_reference mapping)
let
    pDataFolder = "C:\\Users\\srijan\\Desktop\\ledger\\sample_data\\demo",
    Source = Csv.Document(
        File.Contents(pDataFolder & "\\bank_statements_demo.csv"),
        [Delimiter = ",", Columns = 8, Encoding = 65001, QuoteStyle = QuoteStyle.Csv]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(PromotedHeaders, {
        {"bank_entry_id", type text},
        {"merchant_id", type text},
        {"gateway", type text},
        {"settlement_batch_id", type text},
        {"bank_reference", type text},
        {"posting_date", type date},
        {"deposit_amount", Currency.Type},
        {"currency", type text}
    }),
    CleanedKeys = Table.TransformColumns(Typed, {
        {"merchant_id", each Text.Upper(Text.Trim(_)), type text},
        {"gateway", each Text.Upper(Text.Trim(_)), type text},
        {"settlement_batch_id", each Text.Trim(_), type text},
        {"bank_reference", each Text.Trim(_), type text}
    }),
    AddedNormBatchRef = Table.AddColumn(
        CleanedKeys,
        "norm_batch_ref",
        each
            let
                rawBatch = [settlement_batch_id],
                rawBank = Text.Upper([bank_reference]),
                strippedBank = List.Accumulate(
                    {"NEFT-", "NEFT:", "IMPS-", "IMPS:", "RTGS-", "RTGS:", "UTR-", "UTR:"},
                    rawBank,
                    (state, prefix) => if Text.StartsWith(state, prefix) then Text.Range(state, Text.Length(prefix)) else state
                ),
                chosen = if rawBatch <> null and rawBatch <> "" then rawBatch else strippedBank
            in
                Text.Upper(Text.Select(chosen, {"A".."Z", "a".."z", "0".."9"})),
        type text
    )
in
    AddedNormBatchRef
