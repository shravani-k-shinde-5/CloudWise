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

DATA_FILE = (
    BASE_DIR / "data" / "processed" / "cost_features.csv"
)

MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"

FEATURE_COLUMNS = [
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

TARGET_COLUMN = "target_cost"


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


def train_cost_model():

    print("=" * 60)
    print("CLOUDWISE - CLOUD COST MODEL TRAINING")
    print("=" * 60)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Load feature dataset
    df = pd.read_csv(DATA_FILE)

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    required = FEATURE_COLUMNS + [TARGET_COLUMN]

    if not set(required).issubset(df.columns):
        raise ValueError("Required features are missing.")

    if not np.isfinite(
        df[required].to_numpy(dtype=float)
    ).all():
        raise ValueError("Invalid feature or target values.")

    if df["date"].duplicated().any():
        raise ValueError("Duplicate dates detected.")

    if not df["date"].diff().dropna().eq(
        pd.Timedelta(days=1)
    ).all():
        raise ValueError("Non-consecutive dates detected.")

    if len(df) < 20:
        raise ValueError("Insufficient training records.")

    print("\nDataset shape:", df.shape)
    print("Input features:", len(FEATURE_COLUMNS))

    # 2. Prepare inputs and target
    X = df[FEATURE_COLUMNS]
    y = df[TARGET_COLUMN]

    # 3. Chronological train-test split
    split_index = int(len(df) * 0.8)

    X_train = X.iloc[:split_index]
    X_test = X.iloc[split_index:]

    y_train = y.iloc[:split_index]
    y_test = y.iloc[split_index:]

    print("\nTRAIN-TEST SPLIT")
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

    # 4. Create candidate models
    models = create_models()

    # 5. Chronological cross-validation
    # Model selection uses training data only.
    tscv = TimeSeriesSplit(n_splits=3)

    validation_scores = {
        "Naive Baseline": []
    }

    for name in models:
        validation_scores[name] = []

    print("\nTIME-SERIES CROSS-VALIDATION")
    print("-" * 50)

    for fold, (train_idx, val_idx) in enumerate(
        tscv.split(X_train), start=1
    ):

        X_fold_train = X_train.iloc[train_idx]
        y_fold_train = y_train.iloc[train_idx]

        X_val = X_train.iloc[val_idx]
        y_val = y_train.iloc[val_idx]

        baseline_pred = X_val["cost_lag_1"]

        validation_scores["Naive Baseline"].append(
            mean_absolute_error(y_val, baseline_pred)
        )

        for name, model in models.items():

            model.fit(X_fold_train, y_fold_train)

            predictions = model.predict(X_val)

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

    # Select the best ML candidate using validation only
    best_ml_name = min(
        models,
        key=lambda name: mean_validation_mae[name]
    )

    # Also determine the best overall forecasting method
    best_overall_name = min(
        mean_validation_mae,
        key=mean_validation_mae.get
    )

    print("\nSelected ML model:", best_ml_name)
    print("Best overall validation method:", best_overall_name)

    # 6. Evaluate on the untouched test period
    results = {}

    prediction_df = pd.DataFrame({
        "date": df["date"].iloc[split_index:].to_numpy(),
        "actual_cost": y_test.to_numpy()
    })

    baseline_predictions = (
        X_test["cost_lag_1"].to_numpy()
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

        predictions = model.predict(X_test)

        results[name] = calculate_metrics(
            y_test,
            predictions
        )

        column_name = (
            name.lower().replace(" ", "_")
            + "_prediction"
        )

        prediction_df[column_name] = predictions

    # 7. Display evaluation results
    print("\nTEST SET EVALUATION")
    print("-" * 50)

    metrics_df = pd.DataFrame(results).T

    print(metrics_df.round(6).to_string())

    # 8. Save evaluation reports
    metrics_df.to_csv(
        REPORT_DIR / "cost_model_metrics.csv"
    )

    prediction_df.to_csv(
        REPORT_DIR / "cost_predictions.csv",
        index=False
    )

    # 9. Refit selected ML model on all available data
    # Evaluation metrics remain from the earlier holdout.
    final_model = create_models()[best_ml_name]
    final_model.fit(X, y)

    model_artifact = {
        "model": final_model,
        "model_name": best_ml_name,
        "feature_columns": FEATURE_COLUMNS,
        "target_column": TARGET_COLUMN,
        "forecast_horizon_days": 1,
        "training_records": len(df),
        "last_training_date": str(
            df["date"].iloc[-1].date()
        )
    }

    joblib.dump(
        model_artifact,
        MODEL_DIR / "cost_model.joblib"
    )

    # 10. Save model information
    model_info = {
        "selected_ml_model": best_ml_name,
        "best_validation_method": best_overall_name,
        "validation_mae": mean_validation_mae,
        "test_metrics": results,
        "evaluation_training_records": len(X_train),
        "evaluation_testing_records": len(X_test),
        "final_training_records": len(df),
        "evaluation_type": "one_step_ahead",
        "feature_columns": FEATURE_COLUMNS,
        "currency": "USD"
    }

    with open(
        REPORT_DIR / "cost_model_info.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(model_info, file, indent=4)

    # 11. Display actual versus predicted costs
    print("\nACTUAL VS PREDICTED COSTS")
    print("-" * 50)

    print(prediction_df.round(6).to_string(index=False))

    if best_overall_name == "Naive Baseline":
        print(
            "\nWARNING: The naive baseline performed "
            "best during validation."
        )
        print(
            "The saved ML model is experimental and "
            "should not be assumed superior."
        )

    print("\nGenerated files:")
    print(MODEL_DIR / "cost_model.joblib")
    print(REPORT_DIR / "cost_model_metrics.csv")
    print(REPORT_DIR / "cost_predictions.csv")
    print(REPORT_DIR / "cost_model_info.json")

    print("\n" + "=" * 60)
    print("COST MODEL TRAINING COMPLETED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    train_cost_model()
