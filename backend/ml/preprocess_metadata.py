from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

RAW_FILE = BASE_DIR / "data" / "raw" / "machine_meta.csv"

OUTPUT_DIR = BASE_DIR / "data" / "processed"

OUTPUT_FILE = OUTPUT_DIR / "cleaned_metadata.csv"

USAGE_FILE = OUTPUT_DIR / "cleaned_usage.csv"

COLUMNS = [
    "machine_id",
    "time_stamp",
    "failure_domain_1",
    "failure_domain_2",
    "cpu_num",
    "mem_size",
    "status"
]


def preprocess_metadata():

    print("=" * 50)
    print("CLOUDWISE - MACHINE METADATA PREPROCESSING")
    print("=" * 50)

    # 1. Check required files
    if not RAW_FILE.exists():
        raise FileNotFoundError(
            f"Metadata file not found: {RAW_FILE}"
        )

    if not USAGE_FILE.exists():
        raise FileNotFoundError(
            f"Cleaned usage file not found: {USAGE_FILE}"
        )

    # 2. Load headerless metadata
    df = pd.read_csv(
        RAW_FILE,
        header=None,
        low_memory=False
    )

    print("\nOriginal dataset shape:", df.shape)

    if df.shape[1] != len(COLUMNS):
        raise ValueError(
            f"Expected 7 columns, found {df.shape[1]}"
        )

    df.columns = COLUMNS

    # 3. Standardize text fields
    df["machine_id"] = (
        df["machine_id"].astype("string").str.strip()
    )

    df["status"] = (
        df["status"].astype("string")
        .str.strip().str.upper()
    )

    # 4. Convert numerical fields
    numeric_columns = [
        "time_stamp",
        "cpu_num",
        "mem_size"
    ]

    for col in numeric_columns:
        df[col] = pd.to_numeric(
            df[col],
            errors="coerce"
        )

    df = df.replace([np.inf, -np.inf], np.nan)

    # 5. Remove exact duplicates
    before = len(df)

    df = df.drop_duplicates().copy()

    print("Duplicates removed:", before - len(df))

    # 6. Validate essential fields
    before = len(df)

    df = df.dropna(
        subset=[
            "machine_id",
            "time_stamp",
            "cpu_num",
            "mem_size",
            "status"
        ]
    ).copy()

    df = df[
        (df["machine_id"] != "") &
        (df["status"] != "") &
        (df["time_stamp"] >= 0) &
        (df["cpu_num"] > 0) &
        (df["mem_size"] > 0)
    ].copy()

    print("Invalid records removed:", before - len(df))

    if df.empty:
        raise ValueError("No valid metadata records remain.")

    # 7. Rename capacity fields clearly
    df = df.rename(columns={
        "cpu_num": "cpu_capacity_cores",
        "mem_size": "memory_capacity_normalized"
    })

    # 8. Preserve chronological machine history
    df = df.sort_values(
        ["machine_id", "time_stamp"]
    ).reset_index(drop=True)

    # Check conflicting machine-timestamp records
    repeated_pairs = df.duplicated(
        subset=["machine_id", "time_stamp"],
        keep=False
    ).sum()

    print("Rows with repeated machine-timestamp pairs:",
          repeated_pairs)

    # 9. Load workload machine identifiers
    usage = pd.read_csv(
        USAGE_FILE,
        usecols=["machine_id"],
        dtype={"machine_id": "string"}
    )

    usage_ids = set(
        usage["machine_id"].dropna().str.strip()
    )

    metadata_ids = set(df["machine_id"].dropna())

    matched_ids = usage_ids.intersection(metadata_ids)

    unmatched_ids = usage_ids - metadata_ids

    match_percentage = (
        len(matched_ids) / len(usage_ids) * 100
        if usage_ids else 0
    )

    # 10. Save cleaned metadata
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    df.to_csv(OUTPUT_FILE, index=False)

    # 11. Display validation summary
    print("\nPREPROCESSING SUMMARY")
    print("-" * 50)

    print("Cleaned dataset shape:", df.shape)
    print("Unique metadata machines:", len(metadata_ids))
    print("Unique workload machines:", len(usage_ids))
    print("Matched machines:", len(matched_ids))
    print("Unmatched machines:", len(unmatched_ids))
    print("Machine matching percentage:",
          round(match_percentage, 2))

    print("\nCPU capacity values:")
    print(df["cpu_capacity_cores"].value_counts())

    print("\nNormalized memory capacity values:")
    print(df["memory_capacity_normalized"].value_counts())

    print("\nMachine status distribution:")
    print(df["status"].value_counts())

    print("\nRemaining missing values:")
    print(df.isna().sum())

    if unmatched_ids:
        print("\nUnmatched machine IDs:")
        print(sorted(unmatched_ids)[:20])

    print("\nFirst five cleaned records:")
    print(df.head().to_string(index=False))

    print("\nOutput saved to:", OUTPUT_FILE)
    print("\nMetadata preprocessing completed successfully.")


if __name__ == "__main__":
    preprocess_metadata()
