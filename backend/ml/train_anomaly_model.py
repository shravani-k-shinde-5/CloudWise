from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline


BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data" / "processed"
MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"

MODEL_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)


FEATURE_COLUMNS = [
    "cpu_mean",
    "cpu_p95",
    "memory_mean",
    "memory_p95",
    "disk_mean",
    "network_in_mean",
    "network_out_mean",
    "cpu_lag_1",
    "memory_lag_1"
]

CONTAMINATION_VALUES = [0.01, 0.03, 0.05]

# Initial operational threshold for the MVP.
# This is not a measured ground-truth anomaly rate.
SELECTED_CONTAMINATION = 0.03


def load_dataset():

    print("\n1. DATASET VALIDATION")
    print("-" * 60)

    df = pd.read_csv(
        DATA_DIR / "workload_features.csv"
    )

    required = [
        "machine_id",
        "hour_index"
    ] + FEATURE_COLUMNS

    missing = [
        col for col in required
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing columns: {missing}"
        )

    if df[["machine_id", "hour_index"]].isna().any().any():
        raise ValueError("Missing machine or hour identifiers.")

    for col in ["hour_index"] + FEATURE_COLUMNS:
        df[col] = pd.to_numeric(
            df[col], errors="raise"
        )

    if np.isinf(
        df[["hour_index"] + FEATURE_COLUMNS].to_numpy()
    ).any():
        raise ValueError("Infinite values detected.")

    if not (df["hour_index"] % 1 == 0).all():
        raise ValueError("Invalid hour indices.")

    duplicates = df.duplicated(
        subset=["machine_id", "hour_index"]
    ).sum()

    if duplicates:
        raise ValueError(
            f"Duplicate machine-hour records: {duplicates}"
        )

    df = df.sort_values(
        ["hour_index", "machine_id"]
    ).reset_index(drop=True)

    print("Dataset shape:", df.shape)
    print("Unique machines:", df["machine_id"].nunique())
    print("Selected features:", len(FEATURE_COLUMNS))

    print("\nMissing feature values:")
    print(df[FEATURE_COLUMNS].isna().sum())

    return df


def chronological_split(df):

    print("\n2. CHRONOLOGICAL SPLIT")
    print("-" * 60)

    hours = np.sort(
        df["hour_index"].unique()
    )

    train_end = hours[int(len(hours) * 0.70)]
    validation_end = hours[int(len(hours) * 0.85)]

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


def create_model(contamination):

    return Pipeline([

        (
            "imputer",
            SimpleImputer(strategy="median")
        ),

        (
            "model",
            IsolationForest(
                n_estimators=200,
                contamination=contamination,
                max_samples="auto",
                random_state=42,
                n_jobs=-1
            )
        )
    ])


def get_anomaly_scores(model, X):

    transformed = model.named_steps[
        "imputer"
    ].transform(X)

    # Higher values indicate more unusual observations.
    return -model.named_steps[
        "model"
    ].score_samples(transformed)


def evaluate_model(model, df):

    X = df[FEATURE_COLUMNS]

    predictions = model.predict(X)

    scores = get_anomaly_scores(
        model, X
    )

    anomaly_count = int(
        np.sum(predictions == -1)
    )

    return {

        "records": len(df),

        "normal_count": int(
            np.sum(predictions == 1)
        ),

        "anomaly_count": anomaly_count,

        "anomaly_percentage": float(
            anomaly_count / len(df) * 100
        ),

        "mean_anomaly_score": float(
            np.mean(scores)
        ),

        "maximum_anomaly_score": float(
            np.max(scores)
        )
    }


def compare_thresholds(train, validation):

    print("\n3. CONTAMINATION SENSITIVITY")
    print("-" * 60)

    results = []

    for contamination in CONTAMINATION_VALUES:

        print(
            f"Training contamination={contamination}"
        )

        model = create_model(contamination)

        model.fit(
            train[FEATURE_COLUMNS]
        )

        train_metrics = evaluate_model(
            model, train
        )

        val_metrics = evaluate_model(
            model, validation
        )

        results.append({

            "contamination": contamination,

            "training_anomalies":
                train_metrics["anomaly_count"],

            "training_anomaly_percentage":
                train_metrics["anomaly_percentage"],

            "validation_anomalies":
                val_metrics["anomaly_count"],

            "validation_anomaly_percentage":
                val_metrics["anomaly_percentage"]
        })

    result_df = pd.DataFrame(results)

    print("\nThreshold comparison:")
    print(result_df.round(4).to_string(index=False))

    result_df.to_csv(
        REPORT_DIR / "anomaly_threshold_comparison.csv",
        index=False
    )


def generate_report(model, df):

    X = df[FEATURE_COLUMNS]

    report = df[
        ["machine_id", "hour_index"] + FEATURE_COLUMNS
    ].copy()

    report["anomaly_prediction"] = model.predict(X)

    report["anomaly_score"] = get_anomaly_scores(
        model, X
    )

    report["is_anomaly"] = (
        report["anomaly_prediction"] == -1
    )

    report["status"] = np.where(
        report["is_anomaly"],
        "Potential Anomaly",
        "Normal"
    )

    return report


def synthetic_diagnostic(model, train):

    print("\n5. SYNTHETIC DIAGNOSTIC TEST")
    print("-" * 60)

    typical = train[
        FEATURE_COLUMNS
    ].median().to_dict()

    cpu_spike = typical.copy()
    cpu_spike.update({
        "cpu_mean": 95.0,
        "cpu_p95": 100.0,
        "cpu_lag_1": 10.0
    })

    memory_drop = typical.copy()
    memory_drop.update({
        "memory_mean": 5.0,
        "memory_p95": 8.0,
        "memory_lag_1": 95.0
    })

    combined_spike = typical.copy()
    combined_spike.update({
        "cpu_mean": 98.0,
        "cpu_p95": 100.0,
        "memory_mean": 98.0,
        "memory_p95": 100.0,
        "disk_mean": 95.0
    })

    scenarios = [
        "Typical median profile",
        "CPU spike",
        "Sudden memory drop",
        "Combined resource spike"
    ]

    synthetic = pd.DataFrame([
        typical,
        cpu_spike,
        memory_drop,
        combined_spike
    ])[FEATURE_COLUMNS]

    results = synthetic.copy()

    results.insert(
        0, "scenario", scenarios
    )

    results["prediction"] = model.predict(
        synthetic
    )

    results["anomaly_score"] = get_anomaly_scores(
        model, synthetic
    )

    print(
        results[
            ["scenario", "prediction", "anomaly_score"]
        ].round(4).to_string(index=False)
    )

    results.to_csv(
        REPORT_DIR / "anomaly_synthetic_tests.csv",
        index=False
    )

    print(
        "\nSynthetic results are diagnostic only, "
        "not classification accuracy."
    )


def main():

    print("=" * 60)
    print("CLOUDWISE - ANOMALY DETECTION")
    print("=" * 60)

    df = load_dataset()

    train, validation, test = chronological_split(df)

    compare_thresholds(
        train, validation
    )

    print("\n4. HELD-OUT TEST EVALUATION")
    print("-" * 60)

    print(
        "Selected MVP contamination:",
        SELECTED_CONTAMINATION
    )

    development = pd.concat(
        [train, validation],
        ignore_index=True
    )

    model = create_model(
        SELECTED_CONTAMINATION
    )

    model.fit(
        development[FEATURE_COLUMNS]
    )

    test_metrics = evaluate_model(
        model, test
    )

    print("\nTest results:")

    for key, value in test_metrics.items():

        if isinstance(value, float):
            print(f"{key}: {value:.4f}")
        else:
            print(f"{key}: {value}")

    test_report = generate_report(
        model, test
    )

    test_report.to_csv(
        REPORT_DIR / "anomaly_test_predictions.csv",
        index=False
    )

    comparison = test_report.groupby(
        "status"
    )[FEATURE_COLUMNS].mean()

    print("\nNormal vs anomalous feature averages:")
    print(comparison.round(4).to_string())

    comparison.to_csv(
        REPORT_DIR / "anomaly_feature_comparison.csv"
    )

    synthetic_diagnostic(
        model, development
    )

    print("\n6. SAVE MODEL AND REPORTS")
    print("-" * 60)

    # Preserve the evaluated model without fitting
    # it on the held-out test period.

    artifact = {

        "model": model,

        "model_name": "Isolation Forest",

        "feature_columns": FEATURE_COLUMNS,

        "contamination": SELECTED_CONTAMINATION,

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
        MODEL_DIR / "anomaly_model.joblib"
    )

    joblib.dump(
        artifact, model_path
    )

    loaded = joblib.load(model_path)

    sample = test[
        FEATURE_COLUMNS
    ].head(5)

    original_predictions = model.predict(sample)

    loaded_predictions = loaded[
        "model"
    ].predict(sample)

    if not np.array_equal(
        original_predictions,
        loaded_predictions
    ):
        raise ValueError(
            "Model loading verification failed."
        )

    print("Saved model loading test: PASSED")

    info = {

        "model_name": "Isolation Forest",

        "learning_type": "unsupervised",

        "feature_columns": FEATURE_COLUMNS,

        "contamination": SELECTED_CONTAMINATION,

        "contamination_selection":
            "initial_mvp_operating_threshold",

        "training_records": len(train),

        "validation_records": len(validation),

        "testing_records": len(test),

        "final_model_training_records":
            len(development),

        "test_metrics": test_metrics,

        "ground_truth_anomaly_labels_available":
            False,

        "classification_accuracy":
            None
    }

    with open(
        REPORT_DIR / "anomaly_model_info.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            info, file, indent=4
        )

    print("\nTop 10 potential anomalies:")

    top_anomalies = test_report[
        test_report["is_anomaly"]
    ].sort_values(
        "anomaly_score",
        ascending=False
    ).head(10)

    print(
        top_anomalies[
            [
                "machine_id",
                "hour_index",
                "cpu_p95",
                "memory_p95",
                "anomaly_score"
            ]
        ].round(4).to_string(index=False)
    )

    print("\nModel saved:", model_path)

    print("\n" + "=" * 60)
    print("ANOMALY DETECTION TRAINING COMPLETED")
    print("=" * 60)


if __name__ == "__main__":
    main()
