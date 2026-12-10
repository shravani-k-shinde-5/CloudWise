from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data" / "processed"


def percentile_95(series):
    return series.quantile(0.95)


def create_cost_features():

    print("\n1. COST FEATURE ENGINEERING")
    print("-" * 50)

    df = pd.read_csv(
        DATA_DIR / "daily_costs.csv"
    )

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # Verify consecutive daily observations
    if df["date"].duplicated().any():
        raise ValueError("Duplicate billing dates found.")

    if not df["date"].diff().dropna().eq(
        pd.Timedelta(days=1)
    ).all():
        raise ValueError("Missing dates in billing history.")

    # Calendar features
    df["day_of_week"] = df["date"].dt.dayofweek
    df["day_of_month"] = df["date"].dt.day

    df["is_weekend"] = (
        df["day_of_week"] >= 5
    ).astype(int)

    # Historical cost features
    for lag in [1, 2, 3, 7]:

        df[f"cost_lag_{lag}"] = (
            df["actual_cost"].shift(lag)
        )

    # Shift first to prevent target leakage
    historical_cost = df["actual_cost"].shift(1)

    df["rolling_mean_3"] = (
        historical_cost.rolling(3).mean()
    )

    df["rolling_mean_7"] = (
        historical_cost.rolling(7).mean()
    )

    df["rolling_std_7"] = (
        historical_cost.rolling(7).std()
    )

    # Forecasting target
    df["target_cost"] = df["actual_cost"]

    feature_columns = [
        "day_of_week",
        "day_of_month",
        "is_weekend",
        "cost_lag_1",
        "cost_lag_2",
        "cost_lag_3",
        "cost_lag_7",
        "rolling_mean_3",
        "rolling_mean_7",
        "rolling_std_7"
    ]

    result = df[
        ["date"] + feature_columns + ["target_cost"]
    ].dropna().reset_index(drop=True)

    result.to_csv(
        DATA_DIR / "cost_features.csv",
        index=False
    )

    print("Original daily records:", len(df))
    print("Training-ready records:", len(result))
    print("Number of input features:", len(feature_columns))
    print("Output shape:", result.shape)

    print("\nFirst five cost feature records:")
    print(result.head().to_string(index=False))


def load_workload_with_metadata():

    print("\n2. TIME-AWARE METADATA MATCHING")
    print("-" * 50)

    usage = pd.read_csv(
        DATA_DIR / "cleaned_usage.csv"
    )

    metadata = pd.read_csv(
        DATA_DIR / "cleaned_metadata.csv"
    )

    metadata = metadata[
        [
            "machine_id",
            "time_stamp",
            "cpu_capacity_cores",
            "memory_capacity_normalized",
            "status"
        ]
    ].drop_duplicates()

    if metadata.duplicated(
        ["machine_id", "time_stamp"]
    ).any():
        raise ValueError(
            "Conflicting machine metadata records found."
        )

    # Match each observation to the most recent
    # configuration available at that timestamp.
    usage = usage.sort_values("time_stamp")
    metadata = metadata.sort_values("time_stamp")

    merged = pd.merge_asof(
        usage,
        metadata,
        on="time_stamp",
        by="machine_id",
        direction="backward"
    )

    print("Original workload rows:", len(usage))
    print("Merged workload rows:", len(merged))

    unmatched = merged[
        "cpu_capacity_cores"
    ].isna().sum()

    print("Unmatched timestamped observations:", unmatched)

    merged = merged.dropna(
        subset=[
            "cpu_capacity_cores",
            "memory_capacity_normalized",
            "status"
        ]
    ).copy()

    # Retain operational machines
    merged = merged[
        merged["status"] == "USING"
    ].copy()

    if merged.empty:
        raise ValueError(
            "No valid operational workload records."
        )

    print("Operational workload rows:", len(merged))
    print("Operational machines:",
          merged["machine_id"].nunique())

    # CPU demand in source-machine core equivalents
    merged["cpu_demand_cores"] = (
        merged["cpu_util_percent"] / 100
        * merged["cpu_capacity_cores"]
    )

    # Memory remains in normalized units, not GiB
    merged["memory_demand_normalized"] = (
        merged["mem_util_percent"] / 100
        * merged["memory_capacity_normalized"]
    )

    return merged


def create_machine_features(df):

    print("\n3. MACHINE FEATURE ENGINEERING")
    print("-" * 50)

    features = df.groupby("machine_id").agg(

        cpu_mean=("cpu_util_percent", "mean"),
        cpu_max=("cpu_util_percent", "max"),
        cpu_min=("cpu_util_percent", "min"),
        cpu_p95=("cpu_util_percent", percentile_95),
        cpu_std=("cpu_util_percent", "std"),

        memory_mean=("mem_util_percent", "mean"),
        memory_max=("mem_util_percent", "max"),
        memory_min=("mem_util_percent", "min"),
        memory_p95=("mem_util_percent", percentile_95),
        memory_std=("mem_util_percent", "std"),

        disk_mean=("disk_io_percent", "mean"),
        disk_p95=("disk_io_percent", percentile_95),

        network_in_mean=("net_in", "mean"),
        network_out_mean=("net_out", "mean"),

        cpu_demand_p95=(
            "cpu_demand_cores", percentile_95
        ),

        memory_demand_p95_normalized=(
            "memory_demand_normalized", percentile_95
        ),

        cpu_capacity_cores=(
            "cpu_capacity_cores", "max"
        ),

        memory_capacity_normalized=(
            "memory_capacity_normalized", "max"
        ),

        observation_count=("time_stamp", "size"),
        start_timestamp=("time_stamp", "min"),
        end_timestamp=("time_stamp", "max")

    ).reset_index()

    features["observation_hours"] = (
        features["end_timestamp"]
        - features["start_timestamp"]
    ) / 3600

    # Do not train on machines with very few readings
    features = features[
        features["observation_count"] >= 30
    ].copy()

    features = features.replace(
        [np.inf, -np.inf], np.nan
    )

    features.to_csv(
        DATA_DIR / "machine_features.csv",
        index=False
    )

    print("Machine feature dataset:", features.shape)
    print("Machines retained:", len(features))

    print("\nMissing feature values:")
    print(features.isna().sum())

    print("\nFirst five machine summaries:")
    print(
        features[
            [
                "machine_id",
                "cpu_mean",
                "cpu_p95",
                "memory_mean",
                "memory_p95",
                "observation_count",
                "observation_hours"
            ]
        ].head().to_string(index=False)
    )


def create_workload_features(df):

    print("\n4. WORKLOAD PREDICTION FEATURES")
    print("-" * 50)

    df = df.copy()

    # Aggregate measurements into one-hour windows
    df["hour_index"] = (
        df["time_stamp"] // 3600
    ).astype(int)

    hourly = df.groupby(
        ["machine_id", "hour_index"]
    ).agg(

        cpu_mean=("cpu_util_percent", "mean"),
        cpu_p95=("cpu_util_percent", percentile_95),

        memory_mean=("mem_util_percent", "mean"),
        memory_p95=("mem_util_percent", percentile_95),

        disk_mean=("disk_io_percent", "mean"),
        network_in_mean=("net_in", "mean"),
        network_out_mean=("net_out", "mean"),

        observation_count=("time_stamp", "size")

    ).reset_index()

    # Exclude very sparse hourly windows
    hourly = hourly[
        hourly["observation_count"] >= 30
    ].copy()

    hourly = hourly.sort_values(
        ["machine_id", "hour_index"]
    ).reset_index(drop=True)

    grouped = hourly.groupby("machine_id")

    # Previous-hour features
    hourly["cpu_lag_1"] = grouped[
        "cpu_mean"
    ].shift(1)

    hourly["memory_lag_1"] = grouped[
        "memory_mean"
    ].shift(1)

    hourly["previous_hour"] = grouped[
        "hour_index"
    ].shift(1)

    # Next-hour prediction targets
    hourly["target_cpu_p95"] = grouped[
        "cpu_p95"
    ].shift(-1)

    hourly["target_memory_p95"] = grouped[
        "memory_p95"
    ].shift(-1)

    hourly["next_hour"] = grouped[
        "hour_index"
    ].shift(-1)

    # Ensure lag and target windows are consecutive
    hourly = hourly[
        (hourly["hour_index"]
         - hourly["previous_hour"] == 1)
        &
        (hourly["next_hour"]
         - hourly["hour_index"] == 1)
    ].copy()

    hourly = hourly.drop(
        columns=["previous_hour", "next_hour"]
    )

    hourly = hourly.dropna(
        subset=[
            "cpu_lag_1",
            "memory_lag_1",
            "target_cpu_p95",
            "target_memory_p95"
        ]
    ).reset_index(drop=True)

    hourly.to_csv(
        DATA_DIR / "workload_features.csv",
        index=False
    )

    print("Workload feature dataset:", hourly.shape)
    print("Unique machines:",
          hourly["machine_id"].nunique())

    print("\nMissing feature values:")
    print(hourly.isna().sum())

    print("\nFirst five workload feature records:")
    print(hourly.head().to_string(index=False))


def main():

    print("=" * 60)
    print("CLOUDWISE - FEATURE ENGINEERING")
    print("=" * 60)

    create_cost_features()

    workload = load_workload_with_metadata()

    create_machine_features(workload)

    create_workload_features(workload)

    print("\n" + "=" * 60)
    print("FEATURE ENGINEERING COMPLETED SUCCESSFULLY")
    print("=" * 60)

    print("\nGenerated files:")

    for name in [
        "cost_features.csv",
        "machine_features.csv",
        "workload_features.csv"
    ]:
        print(DATA_DIR / name)


if __name__ == "__main__":
    main()
