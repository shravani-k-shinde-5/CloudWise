from pathlib import Path

import joblib
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data" / "processed"
MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"


print("=" * 60)
print("CLOUDWISE - ANOMALY DIAGNOSTIC ANALYSIS")
print("=" * 60)


# 1. Load existing reports and model.

report = pd.read_csv(
    REPORT_DIR / "anomaly_test_predictions.csv"
)

workload = pd.read_csv(
    DATA_DIR / "workload_features.csv"
)

machines = pd.read_csv(
    DATA_DIR / "machine_features.csv"
)

synthetic = pd.read_csv(
    REPORT_DIR / "anomaly_synthetic_tests.csv"
)

artifact = joblib.load(
    MODEL_DIR / "anomaly_model.joblib"
)

pipeline = artifact["model"]

forest = pipeline.named_steps["model"]


# 2. Inspect the actual classification threshold.

print("\n1. ANOMALY SCORE THRESHOLD")
print("-" * 60)

threshold = float(-forest.offset_)

print(
    "Contamination:",
    artifact["contamination"]
)

print(
    "Anomaly score threshold:",
    round(threshold, 6)
)

print(
    "Scores above this threshold "
    "are classified as potential anomalies."
)

print("\nTest anomaly score distribution:")

print(
    report["anomaly_score"]
    .describe(
        percentiles=[0.90, 0.95, 0.97, 0.99]
    )
    .round(6)
    .to_string()
)


# 3. Analyze anomaly concentration by machine.

print("\n2. MACHINE-LEVEL ANOMALY DISTRIBUTION")
print("-" * 60)

report["flagged"] = (
    report["anomaly_prediction"] == -1
)

anomalies = report[
    report["flagged"]
].copy()

print("Total test records:", len(report))

print(
    "Total test machines:",
    report["machine_id"].nunique()
)

print(
    "Total anomalous observations:",
    len(anomalies)
)

print(
    "Unique flagged machines:",
    anomalies["machine_id"].nunique()
)

summary = report.groupby(
    "machine_id"
).agg(

    total_test_records=(
        "machine_id", "size"
    ),

    anomaly_count=(
        "flagged", "sum"
    ),

    mean_anomaly_score=(
        "anomaly_score", "mean"
    ),

    maximum_anomaly_score=(
        "anomaly_score", "max"
    ),

    cpu_p95_mean=(
        "cpu_p95", "mean"
    ),

    memory_p95_mean=(
        "memory_p95", "mean"
    )
).reset_index()

summary["anomaly_percentage"] = (
    summary["anomaly_count"]
    / summary["total_test_records"]
    * 100
)

summary = summary.sort_values(
    ["anomaly_count", "maximum_anomaly_score"],
    ascending=False
)

flagged_machines = summary[
    summary["anomaly_count"] > 0
]

print("\nTop 15 flagged machines:")

print(
    flagged_machines.head(15)
    .round(4)
    .to_string(index=False)
)

summary.to_csv(
    REPORT_DIR / "anomaly_machine_summary.csv",
    index=False
)


# 4. Inspect the most frequently flagged machine.

print("\n3. MOST FREQUENTLY FLAGGED MACHINE")
print("-" * 60)

if not flagged_machines.empty:

    top_machine = flagged_machines.iloc[0]

    machine_id = top_machine["machine_id"]

    print("Machine ID:", machine_id)

    print(
        "Flagged observations:",
        int(top_machine["anomaly_count"])
    )

    print(
        "Machine anomaly percentage:",
        round(
            top_machine["anomaly_percentage"], 2
        )
    )

    concentration = (
        top_machine["anomaly_count"]
        / len(anomalies)
        * 100
    )

    print(
        "Share of all anomaly records:",
        round(concentration, 2),
        "%"
    )

    history = workload[
        workload["machine_id"] == machine_id
    ].copy()

    print(
        "\nAvailable hourly history:",
        len(history)
    )

    print(
        "Hour range:",
        history["hour_index"].min(),
        "to",
        history["hour_index"].max()
    )

    columns = [
        "cpu_mean",
        "cpu_p95",
        "memory_mean",
        "memory_p95",
        "disk_mean",
        "network_in_mean",
        "network_out_mean"
    ]

    print("\nHistorical utilization statistics:")

    print(
        history[columns]
        .describe()
        .round(4)
        .to_string()
    )

    profile = machines[
        machines["machine_id"] == machine_id
    ]

    print("\nMachine-level feature profile:")

    print(
        profile.to_string(index=False)
    )

    history.to_csv(
        REPORT_DIR / "top_anomaly_machine_history.csv",
        index=False
    )

else:

    print("No flagged machines found.")


# 5. Inspect machine m_1980 separately.

print("\n4. MACHINE m_1980 ANALYSIS")
print("-" * 60)

case_summary = summary[
    summary["machine_id"] == "m_1980"
]

print(
    case_summary.round(4)
    .to_string(index=False)
)

case_profile = machines[
    machines["machine_id"] == "m_1980"
]

print("\nComplete machine profile:")

print(
    case_profile.to_string(index=False)
)


# 6. Explain the synthetic diagnostic outcomes.

print("\n5. SYNTHETIC SCORE ANALYSIS")
print("-" * 60)

synthetic["classification_threshold"] = (
    threshold
)

synthetic["distance_from_threshold"] = (
    synthetic["anomaly_score"] - threshold
)

synthetic["flagged"] = (
    synthetic["anomaly_score"] > threshold
)

print(
    synthetic[
        [
            "scenario",
            "anomaly_score",
            "classification_threshold",
            "distance_from_threshold",
            "flagged"
        ]
    ].round(6).to_string(index=False)
)

synthetic.to_csv(
    REPORT_DIR / "anomaly_synthetic_diagnostics.csv",
    index=False
)


# 7. Examine utilization changes.

print("\n6. UTILIZATION CHANGE ANALYSIS")
print("-" * 60)

report["cpu_change"] = (
    report["cpu_mean"] - report["cpu_lag_1"]
)

report["memory_change"] = (
    report["memory_mean"] - report["memory_lag_1"]
)

report["cpu_absolute_change"] = (
    report["cpu_change"].abs()
)

report["memory_absolute_change"] = (
    report["memory_change"].abs()
)

change_columns = [
    "cpu_change",
    "memory_change",
    "cpu_absolute_change",
    "memory_absolute_change"
]

change_summary = report.groupby(
    "status"
)[change_columns].agg(
    ["mean", "median", "max"]
)

print(
    change_summary.round(4).to_string()
)

change_summary.to_csv(
    REPORT_DIR / "anomaly_change_analysis.csv"
)

print("\nTop 10 absolute CPU changes:")

print(
    report.nlargest(
        10, "cpu_absolute_change"
    )[
        [
            "machine_id",
            "hour_index",
            "cpu_lag_1",
            "cpu_mean",
            "cpu_absolute_change",
            "anomaly_score",
            "status"
        ]
    ].round(4).to_string(index=False)
)

print("\nTop 10 absolute memory changes:")

print(
    report.nlargest(
        10, "memory_absolute_change"
    )[
        [
            "machine_id",
            "hour_index",
            "memory_lag_1",
            "memory_mean",
            "memory_absolute_change",
            "anomaly_score",
            "status"
        ]
    ].round(4).to_string(index=False)
)


print("\n" + "=" * 60)
print("ANOMALY DIAGNOSTIC ANALYSIS COMPLETED")
print("=" * 60)
