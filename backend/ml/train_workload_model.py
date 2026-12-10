from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import (
    RandomForestRegressor,
    HistGradientBoostingRegressor
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import (
    mean_absolute_error,
    mean_squared_error,
    r2_score
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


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
    "observation_count",
    "cpu_lag_1",
    "memory_lag_1"
]

TARGETS = {
    "cpu": {
        "target": "target_cpu_p95",
        "baseline": "cpu_p95"
    },
    "memory": {
        "target": "target_memory_p95",
        "baseline": "memory_p95"
    }
}


def load_dataset():

    print("\n1. DATASET VALIDATION")
    print("-" * 60)

    df = pd.read_csv(
        DATA_DIR / "workload_features.csv"
    )

    required_columns = (
        ["machine_id", "hour_index"]
        + FEATURE_COLUMNS
        + ["target_cpu_p95", "target_memory_p95"]
    )

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Missing columns: {missing_columns}"
        )

    if df[["machine_id", "hour_index"]].isna().any().any():
        raise ValueError("Missing machine or hour identifiers.")

    numeric_columns = [
        col for col in required_columns
        if col != "machine_id"
    ]

    for col in numeric_columns:
        df[col] = pd.to_numeric(
            df[col], errors="raise"
        )

    if np.isinf(df[numeric_columns].to_numpy()).any():
        raise ValueError("Infinite values detected.")

    if not np.isfinite(df["hour_index"]).all():
        raise ValueError("Invalid hour indices.")

    if not (df["hour_index"] % 1 == 0).all():
        raise ValueError("Non-integer hour indices.")

    duplicate_count = df.duplicated(
        subset=["machine_id", "hour_index"]
    ).sum()

    if duplicate_count > 0:
        raise ValueError(
            f"Duplicate machine-hour records: {duplicate_count}"
        )

    utilization_columns = [
        "cpu_mean",
        "cpu_p95",
        "memory_mean",
        "memory_p95",
        "cpu_lag_1",
        "memory_lag_1",
        "target_cpu_p95",
        "target_memory_p95"
    ]

    for col in utilization_columns:

        if not df[col].between(0, 100).all():
            raise ValueError(
                f"Invalid utilization values in {col}"
            )

    df = df.sort_values(
        ["hour_index", "machine_id"]
    ).reset_index(drop=True)

    print("Dataset shape:", df.shape)
    print("Unique machines:", df["machine_id"].nunique())
    print("Unique hours:", df["hour_index"].nunique())

    print("\nMissing values:")
    print(df[required_columns].isna().sum())

    print("\nDuplicate machine-hour records:", duplicate_count)

    return df


def chronological_split(df):

    print("\n2. CHRONOLOGICAL DATASET SPLIT")
    print("-" * 60)

    hours = np.sort(
        df["hour_index"].unique()
    )

    train_end = hours[int(len(hours) * 0.70)]
    validation_end = hours[int(len(hours) * 0.85)]

    # Targets represent the following hour.
    # Exclude rows whose targets cross split boundaries.

    train = df[
        df["hour_index"] + 1 < train_end
    ].copy()

    validation = df[
        (df["hour_index"] >= train_end)
        & (df["hour_index"] + 1 < validation_end)
    ].copy()

    test = df[
        df["hour_index"] >= validation_end
    ].copy()

    partitions = {
        "Training": train,
        "Validation": validation,
        "Testing": test
    }

    for name, partition in partitions.items():

        if partition.empty:
            raise ValueError(f"{name} partition is empty.")

        print(f"\n{name} records: {len(partition)}")

        print(
            "Hour range:",
            partition["hour_index"].min(),
            "to",
            partition["hour_index"].max()
        )

        print(
            "Machines:",
            partition["machine_id"].nunique()
        )

    excluded = (
        len(df)
        - len(train)
        - len(validation)
        - len(test)
    )

    print("\nExcluded boundary records:", excluded)

    return train, validation, test


def create_models():

    return {

        "Ridge Regression": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("model", Ridge(alpha=10.0))
        ]),

        "Random Forest": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", RandomForestRegressor(
                n_estimators=150,
                max_depth=12,
                min_samples_leaf=5,
                random_state=42,
                n_jobs=-1
            ))
        ]),

        "Histogram Gradient Boosting": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", HistGradientBoostingRegressor(
                max_iter=150,
                learning_rate=0.05,
                max_leaf_nodes=31,
                min_samples_leaf=20,
                early_stopping=False,
                random_state=42
            ))
        ])
    }


def predict_utilization(model, X):

    predictions = model.predict(X)

    # Utilization percentages must remain between 0 and 100.
    return np.clip(predictions, 0, 100)


def calculate_metrics(actual, predicted):

    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)

    errors = actual - predicted

    underprediction = np.maximum(errors, 0)

    return {

        "MAE": float(
            mean_absolute_error(actual, predicted)
        ),

        "RMSE": float(
            np.sqrt(
                mean_squared_error(actual, predicted)
            )
        ),

        "R2": float(
            r2_score(actual, predicted)
        ),

        "Underprediction_Rate": float(
            np.mean(errors > 0) * 100
        ),

        "Mean_Underprediction": float(
            np.mean(underprediction)
        ),

        "P95_Underprediction": float(
            np.percentile(underprediction, 95)
        )
    }


def train_resource_model(
    resource,
    train,
    validation,
    test,
    full_dataset
):

    print("\n" + "=" * 60)
    print(f"{resource.upper()} MODEL TRAINING")
    print("=" * 60)

    target = TARGETS[resource]["target"]
    baseline_col = TARGETS[resource]["baseline"]

    X_train = train[FEATURE_COLUMNS]
    y_train = train[target]

    X_val = validation[FEATURE_COLUMNS]
    y_val = validation[target]

    X_test = test[FEATURE_COLUMNS]
    y_test = test[target]

    models = create_models()

    validation_results = {}

    # Persistence baseline:
    # Next-hour P95 equals current-hour P95.

    validation_results["Persistence Baseline"] = (
        calculate_metrics(
            y_val,
            validation[baseline_col]
        )
    )

    print("\n3. MODEL VALIDATION")
    print("-" * 60)

    for name, model in models.items():

        print(f"Training {name}...")

        model.fit(X_train, y_train)

        predictions = predict_utilization(
            model, X_val
        )

        validation_results[name] = (
            calculate_metrics(y_val, predictions)
        )

    validation_df = pd.DataFrame(
        validation_results
    ).T

    print("\nValidation results:")
    print(validation_df.round(4).to_string())

    best_ml_name = min(
        models,
        key=lambda name: validation_results[name]["MAE"]
    )

    best_overall_name = min(
        validation_results,
        key=lambda name: validation_results[name]["MAE"]
    )

    print("\nSelected ML model:", best_ml_name)
    print("Best overall method:", best_overall_name)

    # Estimate a one-sided error margin using validation
    # data only. This is an empirical margin, not a
    # guaranteed prediction interval.

    validation_predictions = predict_utilization(
        models[best_ml_name],
        X_val
    )

    validation_margin = float(
        np.percentile(
            np.maximum(
                y_val.to_numpy() - validation_predictions,
                0
            ),
            95
        )
    )

    # Refit candidates on training and validation data.
    # The test period remains unseen.

    development = pd.concat(
        [train, validation],
        ignore_index=True
    )

    X_development = development[FEATURE_COLUMNS]
    y_development = development[target]

    test_results = {}

    prediction_df = test[
        ["machine_id", "hour_index"]
    ].copy()

    prediction_df["target_hour_index"] = (
        prediction_df["hour_index"] + 1
    )

    prediction_df["actual"] = y_test.to_numpy()

    baseline_predictions = (
        test[baseline_col].to_numpy()
    )

    prediction_df["baseline_prediction"] = (
        baseline_predictions
    )

    test_results["Persistence Baseline"] = (
        calculate_metrics(
            y_test, baseline_predictions
        )
    )

    print("\n4. TEST SET EVALUATION")
    print("-" * 60)

    for name, model in models.items():

        model.fit(
            X_development,
            y_development
        )

        predictions = predict_utilization(
            model, X_test
        )

        test_results[name] = calculate_metrics(
            y_test, predictions
        )

        column_name = (
            name.lower().replace(" ", "_")
            + "_prediction"
        )

        prediction_df[column_name] = predictions

        if name == best_ml_name:

            prediction_df["selected_ml_prediction"] = (
                predictions
            )

    test_df = pd.DataFrame(test_results).T

    print(test_df.round(4).to_string())

    # Evaluate empirical upper-demand estimates.

    upper_predictions = np.clip(
        prediction_df["selected_ml_prediction"]
        + validation_margin,
        0,
        100
    )

    prediction_df["upper_demand_estimate"] = (
        upper_predictions
    )

    upper_coverage = float(
        np.mean(
            prediction_df["actual"]
            <= upper_predictions
        ) * 100
    )

    print(
        "\nValidation-derived demand margin:",
        f"{validation_margin:.4f} percentage points"
    )

    print(
        "Test upper-estimate coverage:",
        f"{upper_coverage:.2f}%"
    )

    baseline_mae = test_results[
        "Persistence Baseline"
    ]["MAE"]

    selected_mae = test_results[
        best_ml_name
    ]["MAE"]

    improvement = None

    if baseline_mae > 0:

        improvement = (
            (baseline_mae - selected_mae)
            / baseline_mae
        ) * 100

        print(
            "Test MAE reduction vs baseline:",
            f"{improvement:.2f}%"
        )

    # Save evaluation reports.

    validation_df.to_csv(
        REPORT_DIR / f"{resource}_validation_metrics.csv"
    )

    test_df.to_csv(
        REPORT_DIR / f"{resource}_model_metrics.csv"
    )

    prediction_df.to_csv(
        REPORT_DIR / f"{resource}_predictions.csv",
        index=False
    )

    # Preserve the evaluated model for reproducibility.

    evaluated_model = models[best_ml_name]

    joblib.dump(
        evaluated_model,
        MODEL_DIR / f"{resource}_evaluation_model.joblib"
    )

    # Refit the selected model on all available observations
    # for subsequent historical-trace demo inference.

    final_model = create_models()[best_ml_name]

    final_model.fit(
        full_dataset[FEATURE_COLUMNS],
        full_dataset[target]
    )

    model_artifact = {

        "model": final_model,

        "model_name": best_ml_name,

        "resource": resource,

        "feature_columns": FEATURE_COLUMNS,

        "target_column": target,

        "forecast_horizon_hours": 1,

        "training_records": len(full_dataset),

        "prediction_min": 0,

        "prediction_max": 100,

        "validation_error_margin": validation_margin,

        "last_training_hour": int(
            full_dataset["hour_index"].max()
        )
    }

    model_path = (
        MODEL_DIR / f"{resource}_model.joblib"
    )

    joblib.dump(model_artifact, model_path)

    # Verify saved model loading and inference.

    loaded = joblib.load(model_path)

    smoke_predictions = predict_utilization(
        loaded["model"],
        full_dataset[FEATURE_COLUMNS].tail(5)
    )

    if not np.isfinite(smoke_predictions).all():
        raise ValueError("Model inference test failed.")

    print("\nSaved model loading test: PASSED")

    model_info = {

        "resource": resource,

        "selected_ml_model": best_ml_name,

        "best_validation_method": best_overall_name,

        "target_column": target,

        "forecast_horizon_hours": 1,

        "feature_columns": FEATURE_COLUMNS,

        "validation_metrics": validation_results,

        "test_metrics": test_results,

        "test_mae_reduction_percent": improvement,

        "validation_error_margin": validation_margin,

        "test_upper_estimate_coverage_percent": upper_coverage,

        "training_records": len(train),

        "validation_records": len(validation),

        "testing_records": len(test),

        "evaluation_model_training_records": len(development),

        "final_training_records": len(full_dataset),

        "evaluation_type": "chronological_one_hour_ahead",

        "prediction_unit": "percentage",

        "generalization_scope": "future_hours_in_same_trace"
    }

    with open(
        REPORT_DIR / f"{resource}_model_info.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(model_info, file, indent=4)

    if best_overall_name == "Persistence Baseline":

        print(
            "\nWARNING: Persistence baseline performed "
            "best during validation."
        )

    print(f"\n{resource.upper()} MODEL SAVED:")
    print(model_path)

    return model_info


def main():

    print("=" * 60)
    print("CLOUDWISE - WORKLOAD PREDICTION TRAINING")
    print("=" * 60)

    df = load_dataset()

    train, validation, test = chronological_split(df)

    cpu_info = train_resource_model(
        "cpu",
        train,
        validation,
        test,
        df
    )

    memory_info = train_resource_model(
        "memory",
        train,
        validation,
        test,
        df
    )

    print("\n" + "=" * 60)
    print("FINAL WORKLOAD MODEL SUMMARY")
    print("=" * 60)

    for info in [cpu_info, memory_info]:

        name = info["selected_ml_model"]
        metrics = info["test_metrics"][name]

        print(f"\nResource: {info['resource'].upper()}")
        print("Selected model:", name)
        print(f"Test MAE: {metrics['MAE']:.4f}")
        print(f"Test RMSE: {metrics['RMSE']:.4f}")
        print(f"Test R2: {metrics['R2']:.4f}")

    print("\n" + "=" * 60)
    print("WORKLOAD MODEL TRAINING COMPLETED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    main()
