from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

RAW_FILE = (
    BASE_DIR / "data" / "raw"
    / "aws_ec2_mumbai_raw.csv.csv"
)

OUTPUT_DIR = BASE_DIR / "data" / "processed"
OUTPUT_FILE = OUTPUT_DIR / "ec2_pricing.csv"

SELECTED_FAMILIES = [
    "t3", "t3a",
    "m5", "m6i", "m7i",
    "c5", "c6i", "c7i",
    "r5", "r6i", "r7i"
]


def preprocess_pricing():

    print("=" * 50)
    print("CLOUDWISE - AWS PRICING PREPROCESSING")
    print("=" * 50)

    # 1. Check file availability
    if not RAW_FILE.exists():
        raise FileNotFoundError(
            f"Pricing file not found: {RAW_FILE}"
        )

    # 2. Load AWS pricing CSV
    # Skip the first five AWS metadata lines
    df = pd.read_csv(
        RAW_FILE,
        skiprows=5,
        low_memory=False
    )

    df.columns = df.columns.str.strip()

    print("\nOriginal dataset shape:", df.shape)

    # 3. Validate required columns
    required_columns = [
        "TermType",
        "Product Family",
        "Location",
        "Operating System",
        "Tenancy",
        "CapacityStatus",
        "operation",
        "Unit",
        "Currency",
        "PricePerUnit",
        "Instance Type",
        "Instance Family",
        "vCPU",
        "Memory"
    ]

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Missing columns: {missing_columns}"
        )

    # 4. Convert hourly prices into numbers
    df["PricePerUnit"] = pd.to_numeric(
        df["PricePerUnit"],
        errors="coerce"
    )

    # 5. Filter eligible EC2 pricing records
    filtered = df[
        (df["TermType"] == "OnDemand") &
        (df["Product Family"] == "Compute Instance") &
        (df["Location"] == "Asia Pacific (Mumbai)") &
        (df["Operating System"] == "Linux") &
        (df["Tenancy"] == "Shared") &
        (df["CapacityStatus"] == "Used") &
        (df["operation"] == "RunInstances") &
        (df["Unit"] == "Hrs") &
        (df["Currency"] == "USD") &
        (df["PricePerUnit"] > 0)
    ].copy()

    print("Eligible pricing records:", len(filtered))

    # 6. Select required columns
    pricing = filtered[
        [
            "Instance Type",
            "Instance Family",
            "vCPU",
            "Memory",
            "PricePerUnit"
        ]
    ].copy()

    pricing = pricing.rename(columns={
        "Instance Type": "instance_type",
        "Instance Family": "instance_family",
        "vCPU": "vcpu",
        "Memory": "memory_gib",
        "PricePerUnit": "hourly_price_usd"
    })

    # 7. Extract numeric CPU and memory capacity
    pricing["vcpu"] = pd.to_numeric(
        pricing["vcpu"],
        errors="coerce"
    )

    pricing["memory_gib"] = (
        pricing["memory_gib"]
        .astype("string")
        .str.replace(",", "", regex=False)
        .str.extract(
            r"^\s*(\d+(?:\.\d+)?)\s+GiB\s*$",
            expand=False
        )
    )

    pricing["memory_gib"] = pd.to_numeric(
        pricing["memory_gib"],
        errors="coerce"
    )

    pricing = pricing.replace(
        [np.inf, -np.inf], np.nan
    )

    # 8. Remove invalid configurations
    before = len(pricing)

    pricing = pricing.dropna(
        subset=[
            "instance_type",
            "vcpu",
            "memory_gib",
            "hourly_price_usd"
        ]
    ).copy()

    pricing = pricing[
        (pricing["vcpu"] > 0) &
        (pricing["memory_gib"] > 0) &
        (pricing["hourly_price_usd"] > 0)
    ].copy()

    print("Invalid records removed:",
          before - len(pricing))

    # 9. Extract instance generation
    pricing["family_code"] = (
        pricing["instance_type"]
        .str.split(".").str[0]
    )

    # 10. Select MVP instance families
    pricing = pricing[
        pricing["family_code"].isin(
            SELECTED_FAMILIES
        )
    ].copy()

    if pricing.empty:
        raise ValueError(
            "No eligible MVP instances found."
        )

    # 11. Remove exact duplicate configurations
    pricing = pricing.drop_duplicates()

    # Do not silently choose conflicting prices
    if pricing["instance_type"].duplicated().any():

        conflicts = pricing[
            pricing["instance_type"].duplicated(
                keep=False
            )
        ]

        print("\nConflicting instance records:")
        print(conflicts.to_string(index=False))

        raise ValueError(
            "Conflicting instance configurations found."
        )

    # 12. Add configuration information
    pricing["region"] = "ap-south-1"
    pricing["operating_system"] = "Linux"
    pricing["tenancy"] = "Shared"
    pricing["pricing_model"] = "OnDemand"
    pricing["currency"] = "USD"

    # Selected families use x86-64 processors
    pricing["architecture"] = "x86_64"

    pricing["is_burstable"] = (
        pricing["family_code"].isin(["t3", "t3a"])
    )

    # 13. Calculate illustrative monthly cost
    pricing["monthly_price_usd"] = (
        pricing["hourly_price_usd"] * 730
    ).round(4)

    # 14. Sort by hourly price
    pricing = pricing.sort_values(
        "hourly_price_usd"
    ).reset_index(drop=True)

    # 15. Save processed pricing catalog
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    pricing.to_csv(
        OUTPUT_FILE,
        index=False
    )

    # 16. Display preprocessing results
    print("\nPREPROCESSING SUMMARY")
    print("-" * 50)

    print("Cleaned dataset shape:", pricing.shape)

    print("Unique EC2 instance types:",
          pricing["instance_type"].nunique())

    print("\nInstance family distribution:")
    print(pricing["family_code"].value_counts())

    print("\nMinimum hourly price:",
          pricing["hourly_price_usd"].min())

    print("Maximum hourly price:",
          pricing["hourly_price_usd"].max())

    print("\nRemaining missing values:")
    print(pricing.isna().sum())

    print("\nFirst ten EC2 instances:")

    print(
        pricing[
            [
                "instance_type",
                "vcpu",
                "memory_gib",
                "hourly_price_usd",
                "monthly_price_usd"
            ]
        ].head(10).to_string(index=False)
    )

    print("\nOutput saved to:", OUTPUT_FILE)
    print("\nPricing preprocessing completed successfully.")


if __name__ == "__main__":
    preprocess_pricing()
