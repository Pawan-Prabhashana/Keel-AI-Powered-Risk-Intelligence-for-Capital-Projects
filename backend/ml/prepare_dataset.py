"""Turn the raw USAID SCMS delivery history into one row per shipment.

The raw file is a public-domain export of 10,324 purchase-order lines that the
Supply Chain Management System programme delivered to 43 countries between 2006
and 2015. Lines that travelled together share an ASN/DN number and therefore a
single outcome, so training on lines would leak the label between rows. This
script aggregates to the shipment.

    python -m ml.prepare_dataset path/to/SCMS_Delivery_History_Dataset.csv
"""

import argparse
from pathlib import Path

import pandas as pd

OUTPUT = Path(__file__).resolve().parent.parent / "data" / "scms_shipments.csv.gz"

MODES = {
    "Air": "air",
    "Air Charter": "air_charter",
    "Ocean": "ocean",
    "Truck": "road",
}


def _dates(series: pd.Series) -> pd.Series:
    # Non-date markers such as "N/A - From RDC" become NaT.
    return pd.to_datetime(series, format="mixed", errors="coerce")


def prepare(raw: pd.DataFrame) -> pd.DataFrame:
    lines = pd.DataFrame(
        {
            "shipment": raw["ASN/DN #"],
            "supplier": raw["Vendor"].str.strip(),
            "destination": raw["Country"].str.strip(),
            "mode": raw["Shipment Mode"].map(MODES).fillna("unknown"),
            "via_hub": (raw["Fulfill Via"] == "From RDC").astype(int),
            "ordered": _dates(raw["PO Sent to Vendor Date"]).fillna(
                _dates(raw["PQ First Sent to Client Date"])
            ),
            "scheduled": _dates(raw["Scheduled Delivery Date"]),
            "delivered": _dates(raw["Delivered to Client Date"]),
            "value_usd": raw["Line Item Value"],
            # Free text such as "See ASN-93 (ID#:1281)" is not a weight.
            "weight_kg": pd.to_numeric(raw["Weight (Kilograms)"], errors="coerce"),
        }
    )
    grouped = lines.groupby("shipment", sort=False)
    out = grouped.agg(
        supplier=("supplier", "first"),
        destination=("destination", "first"),
        mode=("mode", "first"),
        via_hub=("via_hub", "max"),
        ordered=("ordered", "min"),
        scheduled=("scheduled", "max"),
        delivered=("delivered", "max"),
        value_usd=("value_usd", "sum"),
        weight_kg=("weight_kg", "max"),
        lines=("value_usd", "size"),
    ).reset_index()
    return out.sort_values(["scheduled", "shipment"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("raw_csv", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    shipments = prepare(pd.read_csv(args.raw_csv, encoding="utf-8-sig", encoding_errors="replace"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    shipments.to_csv(args.output, index=False, date_format="%Y-%m-%d",
                     compression={"method": "gzip", "mtime": 0})
    late = (shipments["delivered"] > shipments["scheduled"]).mean()
    print(f"{len(shipments)} shipments, {late:.1%} late -> {args.output}")


if __name__ == "__main__":
    main()
