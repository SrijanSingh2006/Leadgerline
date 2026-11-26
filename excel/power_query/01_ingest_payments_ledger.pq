// Power Query M Script 01: Ingest & Normalize Internal Payments Ledger
// Update pDataFolder parameter or replace path with local sample_data/demo folder path.
let
    pDataFolder = "C:\\Users\\srijan\\Desktop\\ledger\\sample_data\\demo",
    Source = Csv.Document(
        File.Contents(pDataFolder & "\\payments_ledger_demo.csv"),
        [Delimiter = ",", Columns = 9, Encoding = 65001, QuoteStyle = QuoteStyle.Csv]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(PromotedHeaders, {
        {"source_entry_id", type text},
        {"merchant_id", type text},
        {"gateway", type text},
        {"payment_reference", type text},
        {"payment_date", type date},
        {"payment_channel", type text},
        {"gross_amount", Currency.Type},
        {"refund_amount", Currency.Type},
        {"currency", type text}
    }),
    CleanedKeys = Table.TransformColumns(Typed, {
        {"merchant_id", each Text.Upper(Text.Trim(_)), type text},
        {"gateway", each Text.Upper(Text.Trim(_)), type text},
        {"payment_channel", each Text.Upper(Text.Trim(_)), type text}
    }),
    AddedNormRef = Table.AddColumn(
        CleanedKeys,
        "norm_payment_ref",
        each Text.Upper(Text.Select([payment_reference], {"A".."Z", "a".."z", "0".."9"})),
        type text
    )
in
    AddedNormRef
