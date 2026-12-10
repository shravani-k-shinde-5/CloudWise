from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

RAW_FILE = (
    BASE_DIR / "data" / "raw"
    / "machine_usage_recovered.csv"
)

OUTPUT_DIR = BASE_DIR / "data" / "processed"
OUTPUT_FILE = OUTPUT_DIR / "cleaned_usage.csv"

COLUMNS = [
    "machine_id",
    "time_stamp",
    "cpu_util_percent",
    "mem_util_percent",
    "mem_gps",
    "mkpi",
    "net_in",
    "net_out",
    "disk_io_percent"
]


def preprocess_usage():

    print("=" * 50)
    print("CLOUDWISE - WORKLOAD DATA PREPROCESSING")
    print("=" * 50)

    # 1. Check dataset availability
    if not RAW_FILE.exists():
        raise FileNotFoundError(
            f"Dataset not found: {RAW_FILE}"
        )

    # 2. Load the headerless CSV
    df = pd.read_csv(
        RAW_FILE,
        header=None,
        low_memory=False
    )

    print("\nOriginal dataset shape:", df.shape)

    if df.shape[1] != len(COLUMNS):
        raise ValueError(
            f"Expected 9 columns, found {df.shape[1]}"
        )

    df.columns = COLUMNS

    # 3. Convert numerical columns
    for col in COLUMNS[1:]:
        df[col] = pd.to_numeric(
            df[col],
            errors="coerce"
        )

    df = df.replace([np.inf, -np.inf], np.nan)

    print("\nMissing values before cleaning:")
    print(df.isna().sum())

    # 4. Remove exact duplicate rows
    before = len(df)
    df = df.drop_duplicates().copy()

    print("\nDuplicates removed:", before - len(df))

    # 5. Validate essential fields
    df["machine_id"] = (
        df["machine_id"].astype("string").str.strip()
    )

    before = len(df)

    df = df.dropna(
        subset=[
            "machine_id",
            "time_stamp",
            "cpu_util_percent",
            "mem_util_percent"
        ]
    ).copy()

    df = df[
        (df["machine_id"] != "") &
        (df["time_stamp"] >= 0) &
        df["cpu_util_percent"].between(0, 100) &
        df["mem_util_percent"].between(0, 100)
    ].copy()

    print("Invalid essential rows removed:",
          before - len(df))

    if df.empty:
        raise ValueError("No valid workload records remain.")

    # 6. Exclude features with excessive missing values
    df = df.drop(columns=["mem_gps", "mkpi"])

    # 7. Flag invalid disk measurements
    invalid_disk = (
        df["disk_io_percent"].notna() &
        ~df["disk_io_percent"].between(0, 100)
    )

    print("Invalid disk readings:",
          int(invalid_disk.sum()))

    df.loc[invalid_disk, "disk_io_percent"] = np.nan

    # 8. Flag negative network measurements
    for col in ["net_in", "net_out"]:

        invalid = df[col] < 0

        print(f"Invalid {col} readings:",
              int(invalid.sum()))

        df.loc[invalid, col] = np.nan

    # 9. Sort observations chronologically
    df = df.sort_values(
        ["machine_id", "time_stamp"]
    ).reset_index(drop=True)

    # 10. Generate elapsed time features
    df["elapsed_hours"] = df["time_stamp"] / 3600

    df["day_index"] = (
        df["time_stamp"] // 86400
    ).astype(int)

    # 11. Save cleaned workload data
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    df.to_csv(OUTPUT_FILE, index=False)

    # 12. Display validation summary
    print("\nPREPROCESSING SUMMARY")
    print("-" * 50)

    print("Cleaned dataset shape:", df.shape)
    print("Unique machines:", df["machine_id"].nunique())

    print("Earliest timestamp:", df["time_stamp"].min())
    print("Latest timestamp:", df["time_stamp"].max())

    duration = (
        df["time_stamp"].max() -
        df["time_stamp"].min()
    ) / 3600

    print("Overall coverage (hours):", round(duration, 2))

    print("Average CPU utilization:",
          round(df["cpu_util_percent"].mean(), 2))

    print("Average memory utilization:",
          round(df["mem_util_percent"].mean(), 2))

    print("\nRemaining missing values:")
    print(df.isna().sum())

    print("\nRepeated machine-timestamp pairs:",
          df.duplicated(
              subset=["machine_id", "time_stamp"]
          ).sum())

    print("\nFirst five cleaned records:")
    print(df.head().to_string(index=False))

    print("\nOutput saved to:", OUTPUT_FILE)
    print("\nWorkload preprocessing completed successfully.")


if __name__ == "__main__":
    preprocess_usage()
