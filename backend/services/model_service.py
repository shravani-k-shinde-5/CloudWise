from pathlib import Path

import joblib
import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models"
DATA_DIR = BASE_DIR / "data" / "processed"


class ModelService:

    MODEL_FILES = {
        "billed_cost": "cost_model.joblib",
        "usage_cost": "usage_cost_model.joblib",
        "cpu": "cpu_model.joblib",
        "memory": "memory_model.joblib",
        "global_anomaly": "anomaly_model.joblib",
        "temporal_anomaly": "temporal_anomaly_model.joblib",
        "clustering": "clustering_model.joblib"
    }

    EXPECTED_FEATURE_COUNTS = {
        "billed_cost": 10,
        "usage_cost": 10,
        "cpu": 10,
        "memory": 10,
        "global_anomaly": 9,
        "temporal_anomaly": 4,
        "clustering": 8
    }

    CLUSTER_LABELS = {
        0: "Active, Memory-Intensive Workloads",
        1: "Low-CPU Workloads with Mixed Memory Demand"
    }

    def __init__(self):

        self.models = {}

        self.load_models()
        self.load_datasets()

    # -------------------------------------------------
    # 1. MODEL LOADING
    # -------------------------------------------------

    def load_models(self):

        loaded_models = {}

        for name, filename in self.MODEL_FILES.items():

            path = MODEL_DIR / filename

            if not path.exists():

                raise FileNotFoundError(
                    f"Model file not found: {path}"
                )

            artifact = joblib.load(path)

            if not isinstance(artifact, dict):

                raise TypeError(
                    f"{name}: Invalid model artifact."
                )

            required_keys = {
                "model",
                "feature_columns"
            }

            missing_keys = (
                required_keys - set(artifact.keys())
            )

            if missing_keys:

                raise ValueError(
                    f"{name}: Missing metadata: "
                    f"{missing_keys}"
                )

            features = list(
                artifact["feature_columns"]
            )

            expected_count = (
                self.EXPECTED_FEATURE_COUNTS[name]
            )

            if len(features) != expected_count:

                raise ValueError(
                    f"{name}: Expected "
                    f"{expected_count} features, "
                    f"received {len(features)}."
                )

            if len(features) != len(set(features)):

                raise ValueError(
                    f"{name}: Duplicate feature names."
                )

            if any(
                feature.startswith("target_")
                for feature in features
            ):

                raise ValueError(
                    f"{name}: Target leakage detected."
                )

            estimator = artifact["model"]

            if hasattr(estimator, "feature_names_in_"):

                actual_features = list(
                    estimator.feature_names_in_
                )

                if actual_features != features:

                    raise ValueError(
                        f"{name}: Feature order mismatch."
                    )

            loaded_models[name] = artifact

        self.models = loaded_models

    # -------------------------------------------------
    # 2. DATASET LOADING
    # -------------------------------------------------

    def load_datasets(self):

        workload_path = (
            DATA_DIR / "workload_features.csv"
        )

        machine_path = (
            DATA_DIR / "machine_features.csv"
        )

        self.workload_data = pd.read_csv(
            workload_path
        )

        self.machine_data = pd.read_csv(
            machine_path
        )

        if self.machine_data["machine_id"].duplicated().any():

            raise ValueError(
                "Duplicate machine identifiers found."
            )

        if self.workload_data.duplicated(
            ["machine_id", "hour_index"]
        ).any():

            raise ValueError(
                "Duplicate hourly workload records found."
            )

        self.latest_workloads = (
            self.workload_data
            .sort_values("hour_index")
            .groupby("machine_id")
            .tail(1)
            .set_index("machine_id")
        )

        self.machine_profiles = (
            self.machine_data
            .set_index("machine_id")
        )

    # -------------------------------------------------
    # 3. FEATURE PREPARATION
    # -------------------------------------------------

    def prepare_features(
        self,
        model_name,
        values
    ):

        artifact = self.models[model_name]

        feature_columns = list(
            artifact["feature_columns"]
        )

        missing = [
            feature
            for feature in feature_columns
            if feature not in values
        ]

        if missing:

            raise ValueError(
                f"{model_name}: Missing features: "
                f"{missing}"
            )

        row = {
            feature: values[feature]
            for feature in feature_columns
        }

        frame = pd.DataFrame(
            [row],
            columns=feature_columns
        )

        frame = frame.apply(
            pd.to_numeric,
            errors="raise"
        )

        if np.isinf(
            frame.to_numpy(dtype=float)
        ).any():

            raise ValueError(
                f"{model_name}: Infinite feature values."
            )

        # Only disk_mean may be missing in models
        # trained with median imputation.

        missing_columns = (
            frame.columns[
                frame.isna().any()
            ].tolist()
        )

        allowed_missing = (
            {"disk_mean"}
            if model_name in {
                "cpu",
                "memory",
                "global_anomaly"
            }
            else set()
        )

        unexpected_missing = (
            set(missing_columns) - allowed_missing
        )

        if unexpected_missing:

            raise ValueError(
                f"{model_name}: Unexpected missing "
                f"values: {unexpected_missing}"
            )

        utilization_columns = [
            "cpu_mean",
            "cpu_p95",
            "memory_mean",
            "memory_p95",
            "cpu_lag_1",
            "memory_lag_1",
            "disk_mean",
            "disk_p95"
        ]

        for column in utilization_columns:

            if column in frame.columns:

                value = frame[column].iloc[0]

                if pd.notna(value):

                    if not 0 <= value <= 100:

                        raise ValueError(
                            f"{column} must be "
                            "between 0 and 100."
                        )

        return frame

    # -------------------------------------------------
    # 4. REGRESSION INFERENCE
    # -------------------------------------------------

    def predict_value(
        self,
        model_name,
        values
    ):

        artifact = self.models[model_name]

        frame = self.prepare_features(
            model_name,
            values
        )

        prediction = float(
            artifact["model"].predict(frame)[0]
        )

        if not np.isfinite(prediction):

            raise ValueError(
                f"{model_name}: Invalid prediction."
            )

        return prediction

    # -------------------------------------------------
    # 5. FINANCIAL FORECASTING
    # -------------------------------------------------

    def predict_billed_cost(self, values):

        prediction = self.predict_value(
            "billed_cost",
            values
        )

        # Net billed cost may legitimately be
        # negative because of credits.

        return {
            "model": self.models[
                "billed_cost"
            ]["model_name"],

            "predicted_cost_usd": prediction,
            "forecast_horizon_days": 1,
            "cost_type": "net_billed_cost"
        }

    def predict_usage_cost(self, values):

        prediction = self.predict_value(
            "usage_cost",
            values
        )

        prediction = max(0.0, prediction)

        return {
            "model": self.models[
                "usage_cost"
            ]["model_name"],

            "predicted_cost_usd": prediction,
            "forecast_horizon_days": 1,
            "cost_type": "usage_cost"
        }

    # -------------------------------------------------
    # 6. MACHINE DATA RETRIEVAL
    # -------------------------------------------------

    def get_latest_workload(self, machine_id):

        if machine_id not in self.latest_workloads.index:

            raise ValueError(
                f"Unknown workload machine: {machine_id}"
            )

        row = self.latest_workloads.loc[
            machine_id
        ].to_dict()

        # Remove actual future target values.

        return {
            key: value
            for key, value in row.items()
            if not key.startswith("target_")
        }

    def get_machine_profile(self, machine_id):

        if machine_id not in self.machine_profiles.index:

            raise ValueError(
                f"Unknown machine profile: {machine_id}"
            )

        return self.machine_profiles.loc[
            machine_id
        ].to_dict()

    # -------------------------------------------------
    # 7. CPU AND MEMORY FORECASTING
    # -------------------------------------------------

    def predict_workload(self, values):

        cpu_prediction = self.predict_value(
            "cpu",
            values
        )

        memory_prediction = self.predict_value(
            "memory",
            values
        )

        cpu_prediction = float(
            np.clip(cpu_prediction, 0, 100)
        )

        memory_prediction = float(
            np.clip(memory_prediction, 0, 100)
        )

        cpu_margin = float(
            self.models["cpu"][
                "validation_error_margin"
            ]
        )

        memory_margin = float(
            self.models["memory"][
                "validation_error_margin"
            ]
        )

        if not all(
            np.isfinite(margin) and margin >= 0
            for margin in [
                cpu_margin,
                memory_margin
            ]
        ):

            raise ValueError(
                "Invalid forecast error margin."
            )

        cpu_upper = min(
            100.0,
            cpu_prediction + cpu_margin
        )

        memory_upper = min(
            100.0,
            memory_prediction + memory_margin
        )

        return {
            "cpu_model": self.models[
                "cpu"
            ]["model_name"],

            "memory_model": self.models[
                "memory"
            ]["model_name"],

            "forecast_horizon_hours": 1,

            "predicted_cpu_p95": cpu_prediction,

            "predicted_memory_p95": memory_prediction,

            "cpu_error_margin": cpu_margin,

            "memory_error_margin": memory_margin,

            "cpu_upper_estimate": cpu_upper,

            "memory_upper_estimate": memory_upper
        }

    # -------------------------------------------------
    # 8. ANOMALY DETECTION
    # -------------------------------------------------

    def detect_single_anomaly(
        self,
        model_name,
        values
    ):

        artifact = self.models[model_name]

        estimator = artifact["model"]

        frame = self.prepare_features(
            model_name,
            values
        )

        prediction = int(
            estimator.predict(frame)[0]
        )

        score = float(
            -estimator.score_samples(frame)[0]
        )

        if prediction not in {-1, 1}:

            raise ValueError(
                "Unexpected anomaly prediction label."
            )

        if not np.isfinite(score):

            raise ValueError(
                "Invalid anomaly score."
            )

        return {
            "model": artifact["model_name"],
            "prediction": prediction,
            "is_anomaly": prediction == -1,
            "anomaly_score": score,
            "status": (
                "Potential Anomaly"
                if prediction == -1
                else "Normal"
            )
        }

    def detect_anomalies(self, values):

        global_result = self.detect_single_anomaly(
            "global_anomaly",
            values
        )

        cpu_change = (
            float(values["cpu_mean"])
            - float(values["cpu_lag_1"])
        )

        memory_change = (
            float(values["memory_mean"])
            - float(values["memory_lag_1"])
        )

        temporal_features = {
            "cpu_change": cpu_change,

            "memory_change": memory_change,

            "cpu_absolute_change": abs(
                cpu_change
            ),

            "memory_absolute_change": abs(
                memory_change
            )
        }

        temporal_result = self.detect_single_anomaly(
            "temporal_anomaly",
            temporal_features
        )

        global_flag = global_result["is_anomaly"]
        temporal_flag = temporal_result["is_anomaly"]

        if global_flag and temporal_flag:

            classification = "Both"

        elif global_flag:

            classification = "Global Only"

        elif temporal_flag:

            classification = "Temporal Only"

        else:

            classification = "Neither"

        return {
            "global": global_result,

            "temporal": temporal_result,

            "cpu_change": cpu_change,

            "memory_change": memory_change,

            "classification": classification,

            "requires_investigation": (
                global_flag or temporal_flag
            )
        }

    # -------------------------------------------------
    # 9. K-MEANS RESOURCE PROFILING
    # -------------------------------------------------

    def get_cluster_profile(self, values):

        cluster_features = dict(values)

        cluster_features["network_activity_mean"] = (
            float(values["network_in_mean"])
            + float(values["network_out_mean"])
        ) / 2.0

        frame = self.prepare_features(
            "clustering",
            cluster_features
        )

        estimator = self.models[
            "clustering"
        ]["model"]

        cluster_id = int(
            estimator.predict(frame)[0]
        )

        distances = estimator.transform(frame)[0]

        distance = float(
            distances[cluster_id]
        )

        if not np.isfinite(distance):

            raise ValueError(
                "Invalid cluster centroid distance."
            )

        return {
            "cluster_id": cluster_id,

            "cluster_label": self.CLUSTER_LABELS.get(
                cluster_id,
                "Unclassified workload"
            ),

            "distance_to_centroid": distance,

            "model": "K-Means"
        }

    # -------------------------------------------------
    # 10. COMBINED MACHINE ANALYSIS
    # -------------------------------------------------

    def analyze_machine(self, machine_id):

        workload = self.get_latest_workload(
            machine_id
        )

        profile = self.get_machine_profile(
            machine_id
        )

        forecast = self.predict_workload(
            workload
        )

        anomalies = self.detect_anomalies(
            workload
        )

        cluster = self.get_cluster_profile(
            profile
        )

        current_hour = int(
            workload["hour_index"]
        )

        historical = {
            "cpu_mean": float(
                profile["cpu_mean"]
            ),

            "cpu_p95": float(
                profile["cpu_p95"]
            ),

            "cpu_max": float(
                profile["cpu_max"]
            ),

            "memory_mean": float(
                profile["memory_mean"]
            ),

            "memory_p95": float(
                profile["memory_p95"]
            ),

            "memory_max": float(
                profile["memory_max"]
            ),

            "observation_hours": float(
                profile["observation_hours"]
            ),

            "observation_count": int(
                profile["observation_count"]
            )
        }

        current = {
            "cpu_mean": float(
                workload["cpu_mean"]
            ),

            "cpu_p95": float(
                workload["cpu_p95"]
            ),

            "memory_mean": float(
                workload["memory_mean"]
            ),

            "memory_p95": float(
                workload["memory_p95"]
            ),

            "observation_count": int(
                workload["observation_count"]
            )
        }

        return {
            "machine_id": str(machine_id),

            "analysis_mode": "historical_scenario",

            "current_hour": current_hour,

            "forecast_hour": current_hour + 1,

            "historical_utilization": historical,

            "current_utilization": current,

            "forecast": forecast,

            "anomalies": anomalies,

            "cluster": cluster
        }

    # -------------------------------------------------
    # 11. MODEL STATUS
    # -------------------------------------------------

    def get_model_status(self):

        details = {}

        for name, artifact in self.models.items():

            details[name] = {
                "loaded": True,

                "model_name": str(
                    artifact.get(
                        "model_name",
                        name
                    )
                ),

                "feature_count": len(
                    artifact["feature_columns"]
                ),

                "training_records": int(
                    artifact.get(
                        "training_records",
                        0
                    )
                )
            }

        return {
            "expected_models": len(
                self.MODEL_FILES
            ),

            "loaded_models": len(
                self.models
            ),

            "available_machines": len(
                self.latest_workloads
            ),

            "status": (
                "ready"
                if len(self.models)
                == len(self.MODEL_FILES)
                else "incomplete"
            ),

            "models": details
        }
