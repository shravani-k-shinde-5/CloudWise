from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import (
    mean_absolute_error,
    mean_squared_error,
    r2_score
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data" / "processed"
MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"

FEATURE_COLUMNS = [
    "day_of_week",
    "day_of_month",
    "is_weekend",
    "usage_lag_1",
    "usage_lag_2",
    "usage_lag_3",
    "usage_lag_7",
    "rolling_mean_3",
    "rolling_mean_7",
    "rolling_std_7"
]

TARGET_COLUMN = "target_usage_cost"


def create_usage_features():

    print("\n1. USAGE COST FEATURE ENGINEERING")
    print("-" * 50)

    df = pd.read_csv(DATA_DIR / "daily_costs.csv")

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    df["usage_cost"] = pd.to_numeric(
        df["usage_cost"],
        errors="coerce"
    )

    if not np.isfinite(df["usage_cost"]).all():
        raise ValueError("Invalid usage cost values.")

    if (df["usage_cost"] < 0).any():
        raise ValueError("Negative usage costs detected.")

    if df["date"].duplicated().any():
        raise ValueError("Duplicate dates detected.")

    if not df["date"].diff().dropna().eq(
        pd.Timedelta(days=1)
    ).all():
        raise ValueError("Non-consecutive dates detected.")

    # Calendar features
    df["day_of_week"] = df["date"].dt.day_of_week
    df["day_of_month"] = df["date"].dt.day

    df["is_weekend"] = (
        df["day_of_week"] >= 5
    ).astype(int)

    # Historical usage cost features
    for lag in [1, 2, 3, 7]:

        df[f"usage_lag_{lag}"] = (
            df["usage_cost"].shift(lag)
        )

    # Shift before rolling to prevent data leakage
    historical = df["usage_cost"].shift(1)

    df["rolling_mean_3"] = (
        historical.rolling(3).mean()
    )

    df["rolling_mean_7"] = (
        historical.rolling(7).mean()
    )

    df["rolling_std_7"] = (
        historical.rolling(7).std()
    )

    # Prediction target
    df[TARGET_COLUMN] = df["usage_cost"]

    features = df[
        ["date"] + FEATURE_COLUMNS + [TARGET_COLUMN]
    ].dropna().reset_index(drop=True)

    if len(features) < 20:
        raise ValueError("Insufficient feature records.")

    if not np.isfinite(
        features[
            FEATURE_COLUMNS + [TARGET_COLUMN]
        ].to_numpy(dtype=float)
    ).all():
        raise ValueError("Invalid generated features.")

    features.to_csv(
        DATA_DIR / "usage_cost_features.csv",
        index=False
    )

    print("Original observations:", len(df))
    print("Feature dataset shape:", features.shape)
    print("Missing values:", features.isna().sum().sum())

    return features


def create_models():

    return {

        "Ridge Regression": Pipeline([
            ("scaler", StandardScaler()),
            ("model", Ridge(alpha=10.0))
        ]),

        "Random Forest": RandomForestRegressor(
            n_estimators=200,
            max_depth=3,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=-1
        )
    }


def calculate_metrics(actual, predicted):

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
        )
    }


def predict_nonnegative(model, X):

    # Usage costs cannot be negative in this dataset
    return np.maximum(model.predict(X), 0.0)


def train_usage_cost_model():

    print("=" * 60)
    print("CLOUDWISE - USAGE COST MODEL TRAINING")
    print("=" * 60)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    df = create_usage_features()

    X = df[FEATURE_COLUMNS]
    y = df[TARGET_COLUMN]

    # Chronological 80:20 split
    split_index = int(len(df) * 0.8)

    X_train = X.iloc[:split_index]
    X_test = X.iloc[split_index:]

    y_train = y.iloc[:split_index]
    y_test = y.iloc[split_index:]

    print("\n2. TRAIN-TEST SPLIT")
    print("-" * 50)

    print("Training records:", len(X_train))
    print("Testing records:", len(X_test))

    print(
        "Training period:",
        df["date"].iloc[0].date(),
        "to",
        df["date"].iloc[split_index - 1].date()
    )

    print(
        "Testing period:",
        df["date"].iloc[split_index].date(),
        "to",
        df["date"].iloc[-1].date()
    )

    # Cross-validation
    models = create_models()

    validation_scores = {
        "Naive Baseline": [],
        "Ridge Regression": [],
        "Random Forest": []
    }

    tscv = TimeSeriesSplit(n_splits=3)

    print("\n3. TIME-SERIES CROSS-VALIDATION")
    print("-" * 50)

    for fold, (train_idx, val_idx) in enumerate(
        tscv.split(X_train), start=1
    ):

        X_fold_train = X_train.iloc[train_idx]
        y_fold_train = y_train.iloc[train_idx]

        X_val = X_train.iloc[val_idx]
        y_val = y_train.iloc[val_idx]

        baseline = X_val["usage_lag_1"]

        validation_scores["Naive Baseline"].append(
            mean_absolute_error(y_val, baseline)
        )

        for name, model in models.items():

            model.fit(X_fold_train, y_fold_train)

            predictions = predict_nonnegative(
                model, X_val
            )

            validation_scores[name].append(
                mean_absolute_error(y_val, predictions)
            )

        print(f"Validation fold {fold} completed.")

    mean_validation_mae = {
        name: float(np.mean(scores))
        for name, scores in validation_scores.items()
    }

    print("\nAVERAGE VALIDATION MAE")
    print("-" * 50)

    for name, score in mean_validation_mae.items():
        print(f"{name}: {score:.6f}")

    # Select using validation results only
    best_ml_name = min(
        models,
        key=lambda name: mean_validation_mae[name]
    )

    best_overall_name = min(
        mean_validation_mae,
        key=mean_validation_mae.get
    )

    print("\nSelected ML model:", best_ml_name)
    print("Best overall method:", best_overall_name)

    # Test-set evaluation
    print("\n4. TEST SET EVALUATION")
    print("-" * 50)

    results = {}

    prediction_df = pd.DataFrame({
        "date": df["date"].iloc[split_index:].to_numpy(),
        "actual_usage_cost": y_test.to_numpy()
    })

    baseline_predictions = (
        X_test["usage_lag_1"].to_numpy()
    )

    results["Naive Baseline"] = calculate_metrics(
        y_test,
        baseline_predictions
    )

    prediction_df["naive_prediction"] = (
        baseline_predictions
    )

    for name, model in models.items():

        model.fit(X_train, y_train)

        predictions = predict_nonnegative(
            model, X_test
        )

        results[name] = calculate_metrics(
            y_test, predictions
        )

        column_name = (
            name.lower().replace(" ", "_")
            + "_prediction"
        )

        prediction_df[column_name] = predictions

    metrics_df = pd.DataFrame(results).T

    print(metrics_df.round(6).to_string())

    # Save evaluation reports
    metrics_df.to_csv(
        REPORT_DIR / "usage_cost_model_metrics.csv"
    )

    prediction_df.to_csv(
        REPORT_DIR / "usage_cost_predictions.csv",
        index=False
    )

    # Refit selected ML model on all available records
    final_model = create_models()[best_ml_name]
    final_model.fit(X, y)

    model_artifact = {
        "model": final_model,
        "model_name": best_ml_name,
        "feature_columns": FEATURE_COLUMNS,
        "target_column": TARGET_COLUMN,
        "forecast_horizon_days": 1,
        "training_records": len(df),
        "clip_predictions_at_zero": True,
        "last_training_date": str(
            df["date"].iloc[-1].date()
        )
    }

    model_path = MODEL_DIR / "usage_cost_model.joblib"

    joblib.dump(model_artifact, model_path)

    # Verify that saved model can be loaded
    loaded_artifact = joblib.load(model_path)

    smoke_prediction = predict_nonnegative(
        loaded_artifact["model"],
        X.tail(1)
    )

    if not np.isfinite(smoke_prediction).all():
        raise ValueError("Saved model prediction failed.")

    print("\nSaved model loading test: PASSED")

    # Calculate error reduction against baseline
    baseline_mae = results["Naive Baseline"]["MAE"]
    selected_mae = results[best_ml_name]["MAE"]

    improvement = None

    if baseline_mae > 0:

        improvement = (
            (baseline_mae - selected_mae)
            / baseline_mae
        ) * 100

        print(
            "Selected ML test MAE reduction:",
            f"{improvement:.2f}%"
        )

    model_info = {
        "selected_ml_model": best_ml_name,
        "best_validation_method": best_overall_name,
        "prediction_target": "usage_cost",
        "validation_mae": mean_validation_mae,
        "test_metrics": results,
        "test_mae_reduction_percent": improvement,
        "evaluation_training_records": len(X_train),
        "evaluation_testing_records": len(X_test),
        "final_training_records": len(df),
        "evaluation_type": "one_step_ahead",
        "evaluation_status": "exploratory",
        "feature_columns": FEATURE_COLUMNS,
        "clip_predictions_at_zero": True,
        "currency": "USD"
    }

    with open(
        REPORT_DIR / "usage_cost_model_info.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(model_info, file, indent=4)

    print("\n5. ACTUAL VS PREDICTED USAGE COSTS")
    print("-" * 50)

    # Format numeric values without rounding dates
    print(
        prediction_df.to_string(
            index=False,
            float_format=lambda value: f"{value:.6f}"
        )
    )

    if best_overall_name == "Naive Baseline":

        print(
            "\nWARNING: The naive baseline performed "
            "best during validation."
        )

    print("\nGenerated files:")

    print(DATA_DIR / "usage_cost_features.csv")
    print(model_path)
    print(REPORT_DIR / "usage_cost_model_metrics.csv")
    print(REPORT_DIR / "usage_cost_predictions.csv")
    print(REPORT_DIR / "usage_cost_model_info.json")

    print("\n" + "=" * 60)
    print("USAGE COST MODEL TRAINING COMPLETED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    train_usage_cost_model()
