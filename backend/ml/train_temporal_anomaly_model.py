from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import IsolationForest


BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data" / "processed"
MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"

MODEL_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)


FEATURE_COLUMNS = [
    "cpu_change",
    "memory_change",
    "cpu_absolute_change",
    "memory_absolute_change"
]

SOURCE_COLUMNS = [
    "cpu_mean",
    "cpu_lag_1",
    "memory_mean",
    "memory_lag_1"
]

CONTAMINATION = 0.03


def create_features(df):

    df = df.copy()

    df["cpu_change"] = (
        df["cpu_mean"] - df["cpu_lag_1"]
    )

    df["memory_change"] = (
        df["memory_mean"] - df["memory_lag_1"]
    )

    df["cpu_absolute_change"] = (
        df["cpu_change"].abs()
    )

    df["memory_absolute_change"] = (
        df["memory_change"].abs()
    )

    return df


def load_dataset():

    print("\n1. DATASET AND FEATURE VALIDATION")
    print("-" * 60)

    df = pd.read_csv(
        DATA_DIR / "workload_features.csv"
    )

    required = [
        "machine_id",
        "hour_index"
    ] + SOURCE_COLUMNS

    missing = [
        col for col in required
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing columns: {missing}"
        )

    if df[required].isna().any().any():
        raise ValueError(
            "Missing required values."
        )

    for col in SOURCE_COLUMNS + ["hour_index"]:

        df[col] = pd.to_numeric(
            df[col], errors="raise"
        )

    if not np.isfinite(
        df[SOURCE_COLUMNS + ["hour_index"]]
        .to_numpy()
    ).all():
        raise ValueError(
            "Invalid numeric values."
        )

    if not (df["hour_index"] % 1 == 0).all():
        raise ValueError(
            "Non-integer hour indices."
        )

    for col in SOURCE_COLUMNS:

        if not df[col].between(0, 100).all():

            raise ValueError(
                f"Invalid utilization in {col}"
            )

    if df.duplicated(
        subset=["machine_id", "hour_index"]
    ).any():

        raise ValueError(
            "Duplicate machine-hour records."
        )

    df = df.sort_values(
        ["hour_index", "machine_id"]
    ).reset_index(drop=True)

    df = create_features(df)

    print("Dataset records:", len(df))

    print(
        "Unique machines:",
        df["machine_id"].nunique()
    )

    print("\nTemporal feature statistics:")

    print(
        df[FEATURE_COLUMNS]
        .describe()
        .round(4)
        .to_string()
    )

    return df


def chronological_split(df):

    print("\n2. CHRONOLOGICAL SPLIT")
    print("-" * 60)

    hours = np.sort(
        df["hour_index"].unique()
    )

    train_end = hours[
        int(len(hours) * 0.70)
    ]

    validation_end = hours[
        int(len(hours) * 0.85)
    ]

    train = df[
        df["hour_index"] < train_end
    ].copy()

    validation = df[
        (df["hour_index"] >= train_end)
        & (df["hour_index"] < validation_end)
    ].copy()

    test = df[
        df["hour_index"] >= validation_end
    ].copy()

    for name, part in [
        ("Training", train),
        ("Validation", validation),
        ("Testing", test)
    ]:

        if part.empty:
            raise ValueError(
                f"{name} partition is empty."
            )

        print(f"\n{name} records:", len(part))

        print(
            "Hour range:",
            part["hour_index"].min(),
            "to",
            part["hour_index"].max()
        )

    return train, validation, test


def create_model():

    return IsolationForest(
        n_estimators=200,
        contamination=CONTAMINATION,
        max_samples="auto",
        random_state=42,
        n_jobs=-1
    )


def evaluate(model, df):

    X = df[FEATURE_COLUMNS]

    predictions = model.predict(X)

    scores = -model.score_samples(X)

    count = int(
        np.sum(predictions == -1)
    )

    return {
        "records": len(df),
        "anomaly_count": count,
        "normal_count": len(df) - count,
        "anomaly_percentage": float(
            count / len(df) * 100
        ),
        "mean_anomaly_score": float(
            np.mean(scores)
        ),
        "maximum_anomaly_score": float(
            np.max(scores)
        )
    }


def synthetic_diagnostics(model):

    print("\n5. SYNTHETIC TEMPORAL TESTS")
    print("-" * 60)

    synthetic = pd.DataFrame([

        {
            "scenario": "Stable workload",
            "cpu_lag_1": 40,
            "cpu_mean": 41,
            "memory_lag_1": 90,
            "memory_mean": 91
        },

        {
            "scenario": "Sudden CPU increase",
            "cpu_lag_1": 10,
            "cpu_mean": 95,
            "memory_lag_1": 90,
            "memory_mean": 90
        },

        {
            "scenario": "Sudden memory decrease",
            "cpu_lag_1": 40,
            "cpu_mean": 40,
            "memory_lag_1": 95,
            "memory_mean": 5
        },

        {
            "scenario": "Combined CPU and memory increase",
            "cpu_lag_1": 15,
            "cpu_mean": 98,
            "memory_lag_1": 30,
            "memory_mean": 98
        },

        {
            "scenario": "Persistently idle workload",
            "cpu_lag_1": 1,
            "cpu_mean": 1,
            "memory_lag_1": 5,
            "memory_mean": 5
        }

    ])

    synthetic = create_features(
        synthetic
    )

    X = synthetic[FEATURE_COLUMNS]

    synthetic["prediction"] = (
        model.predict(X)
    )

    synthetic["anomaly_score"] = (
        -model.score_samples(X)
    )

    print(
        synthetic[
            ["scenario"]
            + FEATURE_COLUMNS
            + ["prediction", "anomaly_score"]
        ].round(4).to_string(index=False)
    )

    synthetic.to_csv(
        REPORT_DIR /
        "temporal_anomaly_synthetic_tests.csv",
        index=False
    )

    print(
        "\nSynthetic tests are diagnostic only."
    )


def main():

    print("=" * 60)
    print("CLOUDWISE - TEMPORAL ANOMALY DETECTION")
    print("=" * 60)

    df = load_dataset()

    train, validation, test = (
        chronological_split(df)
    )

    print("\n3. MODEL TRAINING AND VALIDATION")
    print("-" * 60)

    validation_model = create_model()

    validation_model.fit(
        train[FEATURE_COLUMNS]
    )

    validation_metrics = evaluate(
        validation_model,
        validation
    )

    print("\nValidation results:")

    for key, value in validation_metrics.items():

        print(f"{key}: {value}")

    # Preserve the original chronological test period.

    development = pd.concat(
        [train, validation],
        ignore_index=True
    )

    model = create_model()

    model.fit(
        development[FEATURE_COLUMNS]
    )

    print("\n4. TEST EVALUATION")
    print("-" * 60)

    test_metrics = evaluate(
        model,
        test
    )

    for key, value in test_metrics.items():

        print(f"{key}: {value}")

    threshold = float(
        -model.offset_
    )

    print(
        "\nTemporal anomaly threshold:",
        round(threshold, 6)
    )

    test_report = test[
        [
            "machine_id",
            "hour_index"
        ]
        + SOURCE_COLUMNS
        + FEATURE_COLUMNS
    ].copy()

    X_test = test[FEATURE_COLUMNS]

    test_report["temporal_prediction"] = (
        model.predict(X_test)
    )

    test_report["temporal_anomaly_score"] = (
        -model.score_samples(X_test)
    )

    test_report["temporal_anomaly"] = (
        test_report["temporal_prediction"] == -1
    )

    test_report.to_csv(
        REPORT_DIR /
        "temporal_anomaly_test_predictions.csv",
        index=False
    )

    print("\nTop 10 temporal anomalies:")

    print(
        test_report.nlargest(
            10, "temporal_anomaly_score"
        )[
            [
                "machine_id",
                "hour_index",
                "cpu_change",
                "memory_change",
                "temporal_anomaly_score",
                "temporal_anomaly"
            ]
        ].round(4).to_string(index=False)
    )

    synthetic_diagnostics(model)

    print("\n6. COMBINED ANOMALY ANALYSIS")
    print("-" * 60)

    global_report = pd.read_csv(
        REPORT_DIR /
        "anomaly_test_predictions.csv"
    )

    global_report = global_report[
        [
            "machine_id",
            "hour_index",
            "anomaly_prediction",
            "anomaly_score"
        ]
    ].rename(columns={
        "anomaly_prediction":
            "global_prediction",
        "anomaly_score":
            "global_anomaly_score"
    })

    combined = test_report.merge(
        global_report,
        on=["machine_id", "hour_index"],
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    if not combined["_merge"].eq("both").all():

        raise ValueError(
            "Global and temporal test records "
            "do not match."
        )

    combined = combined.drop(
        columns="_merge"
    )

    combined["global_anomaly"] = (
        combined["global_prediction"] == -1
    )

    combined["anomaly_type"] = np.select(

        [
            combined["global_anomaly"]
            & combined["temporal_anomaly"],

            combined["global_anomaly"],

            combined["temporal_anomaly"]
        ],

        [
            "Both",
            "Global Only",
            "Temporal Only"
        ],

        default="Neither"
    )

    combined["requires_investigation"] = (
        combined["global_anomaly"]
        | combined["temporal_anomaly"]
    )

    print("\nCombined classification counts:")

    counts = combined[
        "anomaly_type"
    ].value_counts()

    print(counts.to_string())

    print(
        "\nUnique machines requiring investigation:",
        combined.loc[
            combined["requires_investigation"],
            "machine_id"
        ].nunique()
    )

    combined.to_csv(
        REPORT_DIR /
        "combined_anomaly_predictions.csv",
        index=False
    )

    print("\n7. LARGE CHANGE COMPARISON")
    print("-" * 60)

    comparison = {}

    for resource in ["cpu", "memory"]:

        col = f"{resource}_absolute_change"

        largest = combined.nlargest(
            10, col
        )

        global_count = int(
            largest["global_anomaly"].sum()
        )

        temporal_count = int(
            largest["temporal_anomaly"].sum()
        )

        combined_count = int(
            largest["requires_investigation"].sum()
        )

        comparison[resource] = {
            "observations": len(largest),
            "global_flagged": global_count,
            "temporal_flagged": temporal_count,
            "combined_flagged": combined_count
        }

        print(
            f"\nTop 10 absolute {resource.upper()} changes:"
        )

        print("Global flagged:", global_count)
        print("Temporal flagged:", temporal_count)
        print("Combined flagged:", combined_count)

        print(
            largest[
                [
                    "machine_id",
                    "hour_index",
                    col,
                    "global_anomaly",
                    "temporal_anomaly",
                    "anomaly_type"
                ]
            ].round(4).to_string(index=False)
        )

    print("\n8. MODEL SAVING AND VERIFICATION")
    print("-" * 60)

    artifact = {
        "model": model,
        "model_name": "Temporal Isolation Forest",
        "feature_columns": FEATURE_COLUMNS,
        "source_columns": SOURCE_COLUMNS,
        "contamination": CONTAMINATION,
        "anomaly_threshold": threshold,
        "training_records": len(development),
        "last_training_hour": int(
            development["hour_index"].max()
        ),
        "normal_label": 1,
        "anomaly_label": -1,
        "score_direction":
            "higher_means_more_unusual"
    }

    model_path = (
        MODEL_DIR /
        "temporal_anomaly_model.joblib"
    )

    joblib.dump(
        artifact,
        model_path
    )

    loaded = joblib.load(
        model_path
    )

    sample = X_test.head(5)

    if not np.array_equal(
        model.predict(sample),
        loaded["model"].predict(sample)
    ):

        raise ValueError(
            "Prediction consistency test failed."
        )

    if not np.allclose(
        model.score_samples(sample),
        loaded["model"].score_samples(sample)
    ):

        raise ValueError(
            "Score consistency test failed."
        )

    print("Saved model loading test: PASSED")

    info = {
        "model_name": "Temporal Isolation Forest",
        "learning_type": "unsupervised",
        "feature_columns": FEATURE_COLUMNS,
        "contamination": CONTAMINATION,
        "anomaly_threshold": threshold,
        "training_records": len(train),
        "validation_records": len(validation),
        "testing_records": len(test),
        "final_training_records": len(development),
        "validation_metrics": validation_metrics,
        "test_metrics": test_metrics,
        "combined_classification_counts": {
            str(key): int(value)
            for key, value in counts.items()
        },
        "large_change_comparison": comparison,
        "ground_truth_labels_available": False,
        "classification_accuracy": None
    }

    with open(
        REPORT_DIR /
        "temporal_anomaly_model_info.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            info,
            file,
            indent=4
        )

    print("\nModel saved:", model_path)

    print("\n" + "=" * 60)
    print("TEMPORAL ANOMALY TRAINING COMPLETED")
    print("=" * 60)


if __name__ == "__main__":
    main()
