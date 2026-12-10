from pathlib import Path

import pandas as pd


# Dataset paths
BASE_DIR = Path(__file__).resolve().parent.parent

RAW_FILE = BASE_DIR / "data" / "raw" / "focus_sample_10000.csv"

OUTPUT_DIR = BASE_DIR / "data" / "processed"

OUTPUT_FILE = OUTPUT_DIR / "daily_costs.csv"


def preprocess_billing():

    print("=" * 50)
    print("CLOUDWISE - BILLING DATA PREPROCESSING")
    print("=" * 50)

    # 1. Check whether the dataset exists
    if not RAW_FILE.exists():
        raise FileNotFoundError(
            f"Dataset not found: {RAW_FILE}"
        )

    # 2. Load the dataset
    df = pd.read_csv(RAW_FILE, low_memory=False)

    print("\nOriginal dataset shape:", df.shape)

    # 3. Validate required columns
    required_columns = [
        "ProviderName",
        "ChargePeriodStart",
        "BilledCost",
        "BillingCurrency",
        "ServiceName",
        "ChargeCategory"
    ]

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {missing_columns}"
        )

    # 4. Remove exact duplicate records
    before = len(df)
    df = df.drop_duplicates().copy()

    print("Duplicates removed:", before - len(df))

    # 5. Filter AWS records
    df = df[
        df["ProviderName"].astype(str)
        .str.strip().str.lower() == "aws"
    ].copy()

    print("AWS records:", len(df))

    if df.empty:
        raise ValueError("No AWS billing records found.")

    # 6. Validate billing currency
    currencies = set(
        df["BillingCurrency"].dropna()
        .astype(str).str.strip().str.upper()
    )

    if currencies != {"USD"} or df["BillingCurrency"].isna().any():
        raise ValueError(
            f"Unexpected billing currencies: {currencies}"
        )

    # 7. Convert dates and costs
    df["date"] = pd.to_datetime(
        df["ChargePeriodStart"],
        errors="coerce",
        utc=True
    ).dt.floor("D")

    df["BilledCost"] = pd.to_numeric(
        df["BilledCost"],
        errors="coerce"
    )

    # 8. Remove records with invalid essential values
    before = len(df)

    df = df.dropna(
        subset=["date", "BilledCost"]
    ).copy()

    print("Invalid records removed:", before - len(df))

    if df.empty:
        raise ValueError("No valid billing records remain.")

    # 9. Separate usage, credits and taxes
    df["usage_cost"] = df["BilledCost"].where(
        df["ChargeCategory"] == "Usage", 0
    )

    df["credit_amount"] = df["BilledCost"].where(
        df["ChargeCategory"] == "Credit", 0
    )

    df["tax_cost"] = df["BilledCost"].where(
        df["ChargeCategory"] == "Tax", 0
    )

    # 10. Aggregate daily costs
    daily_costs = df.groupby("date").agg(
        actual_cost=("BilledCost", "sum"),
        usage_cost=("usage_cost", "sum"),
        credit_amount=("credit_amount", "sum"),
        tax_cost=("tax_cost", "sum"),
        record_count=("BilledCost", "size")
    ).reset_index()

    daily_costs = daily_costs.sort_values(
        "date"
    ).reset_index(drop=True)

    daily_costs["date"] = (
        daily_costs["date"].dt.strftime("%Y-%m-%d")
    )

    # 11. Save the processed dataset
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    daily_costs.to_csv(OUTPUT_FILE, index=False)

    # 12. Display preprocessing results
    print("\nPREPROCESSING SUMMARY")
    print("-" * 50)

    print("Total valid AWS records:", len(df))
    print("Daily observations:", len(daily_costs))
    print("Start date:", daily_costs["date"].min())
    print("End date:", daily_costs["date"].max())

    print(
        "Total billed cost (USD):",
        round(daily_costs["actual_cost"].sum(), 2)
    )

    print(
        "Total usage cost (USD):",
        round(daily_costs["usage_cost"].sum(), 2)
    )

    print("\nFirst five processed records:")
    print(daily_costs.head().to_string(index=False))

    print("\nOutput saved to:", OUTPUT_FILE)
    print("\nBilling preprocessing completed successfully.")


if __name__ == "__main__":
    preprocess_billing()
