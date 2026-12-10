from pathlib import Path
from itertools import combinations
import json

import joblib
import numpy as np
import pandas as pd

from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

from sklearn.metrics import (
    silhouette_score,
    davies_bouldin_score,
    calinski_harabasz_score,
    adjusted_rand_score
)


BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data" / "processed"
MODEL_DIR = BASE_DIR / "models"
REPORT_DIR = BASE_DIR / "reports"

MODEL_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)


FEATURE_COLUMNS = [
    "cpu_mean",
    "cpu_p95",
    "cpu_std",
    "memory_mean",
    "memory_p95",
    "memory_std",
    "disk_p95",
    "network_activity_mean"
]

SOURCE_COLUMNS = [
    "cpu_mean",
    "cpu_p95",
    "cpu_std",
    "memory_mean",
    "memory_p95",
    "memory_std",
    "disk_p95",
    "network_in_mean",
    "network_out_mean"
]

K_VALUES = range(2, 9)

RANDOM_SEEDS = [42, 7, 21, 84, 100]


def load_dataset():

    print("\n1. DATASET VALIDATION")
    print("-" * 60)

    df = pd.read_csv(
        DATA_DIR / "machine_features.csv"
    )

    required = [
        "machine_id",
        "observation_count",
        "observation_hours"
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

    if df["machine_id"].duplicated().any():

        raise ValueError(
            "Duplicate machine identifiers."
        )

    numeric_columns = SOURCE_COLUMNS + [
        "observation_count",
        "observation_hours"
    ]

    for col in numeric_columns:

        df[col] = pd.to_numeric(
            df[col],
            errors="raise"
        )

    if not np.isfinite(
        df[numeric_columns].to_numpy()
    ).all():

        raise ValueError(
            "Invalid numeric values."
        )

    utilization_columns = [
        "cpu_mean",
        "cpu_p95",
        "memory_mean",
        "memory_p95",
        "disk_p95"
    ]

    for col in utilization_columns:

        if not df[col].between(0, 100).all():

            raise ValueError(
                f"Invalid utilization in {col}"
            )

    nonnegative_columns = [
        "cpu_std",
        "memory_std",
        "network_in_mean",
        "network_out_mean"
    ]

    for col in nonnegative_columns:

        if (df[col] < 0).any():

            raise ValueError(
                f"Negative values in {col}"
            )

    if (df["observation_count"] <= 0).any():

        raise ValueError(
            "Invalid observation counts."
        )

    if (df["observation_hours"] <= 0).any():

        raise ValueError(
            "Invalid observation duration."
        )

    df = df.sort_values(
        "machine_id"
    ).reset_index(drop=True)

    print("Dataset shape:", df.shape)

    print(
        "Unique machines:",
        df["machine_id"].nunique()
    )

    print("Missing values: 0")
    print("Duplicate machines: 0")

    return df


def create_features(df):

    print("\n2. FEATURE ENGINEERING")
    print("-" * 60)

    df = df.copy()

    df["network_activity_mean"] = (
        df["network_in_mean"]
        + df["network_out_mean"]
    ) / 2

    X = df[FEATURE_COLUMNS]

    constant_columns = [
        col for col in FEATURE_COLUMNS
        if X[col].nunique() <= 1
    ]

    if constant_columns:

        raise ValueError(
            f"Constant features: {constant_columns}"
        )

    print("Selected features:", len(FEATURE_COLUMNS))

    print("\nFeature statistics:")

    print(
        X.describe()
        .round(4)
        .to_string()
    )

    print("\nFeature correlation matrix:")

    correlation = X.corr()

    print(
        correlation.round(4).to_string()
    )

    correlation.to_csv(
        REPORT_DIR /
        "clustering_feature_correlations.csv"
    )

    return df


def create_model(k, seed=42):

    return KMeans(
        n_clusters=k,
        n_init=20,
        max_iter=300,
        random_state=seed
    )


def calculate_stability(X_scaled, k):

    label_sets = []

    for seed in RANDOM_SEEDS:

        model = create_model(k, seed)

        labels = model.fit_predict(
            X_scaled
        )

        label_sets.append(labels)

    ari_scores = [

        adjusted_rand_score(a, b)

        for a, b in combinations(
            label_sets, 2
        )
    ]

    return {

        "mean_ari": float(
            np.mean(ari_scores)
        ),

        "minimum_ari": float(
            np.min(ari_scores)
        )
    }


def evaluate_candidates(X_scaled):

    print("\n3. K-MEANS CANDIDATE EVALUATION")
    print("-" * 60)

    results = []

    for k in K_VALUES:

        if k >= len(X_scaled):
            continue

        model = create_model(k)

        labels = model.fit_predict(
            X_scaled
        )

        actual_clusters = len(
            np.unique(labels)
        )

        if actual_clusters != k:

            print(
                f"Skipping K={k}: "
                f"only {actual_clusters} "
                "distinct clusters."
            )

            continue

        cluster_sizes = pd.Series(
            labels
        ).value_counts()

        stability = calculate_stability(
            X_scaled, k
        )

        result = {

            "k": k,

            "inertia": float(
                model.inertia_
            ),

            "silhouette_score": float(
                silhouette_score(
                    X_scaled,
                    labels
                )
            ),

            "davies_bouldin_index": float(
                davies_bouldin_score(
                    X_scaled,
                    labels
                )
            ),

            "calinski_harabasz_score": float(
                calinski_harabasz_score(
                    X_scaled,
                    labels
                )
            ),

            "mean_stability_ari":
                stability["mean_ari"],

            "minimum_stability_ari":
                stability["minimum_ari"],

            "minimum_cluster_size": int(
                cluster_sizes.min()
            ),

            "maximum_cluster_size": int(
                cluster_sizes.max()
            )
        }

        results.append(result)

        print(
            f"K={k} | "
            f"Silhouette="
            f"{result['silhouette_score']:.4f} | "
            f"Stability="
            f"{result['mean_stability_ari']:.4f}"
        )

    if not results:

        raise ValueError(
            "No valid clustering candidates."
        )

    metrics = pd.DataFrame(results)

    print("\nComplete candidate comparison:")

    print(
        metrics.round(4)
        .to_string(index=False)
    )

    metrics.to_csv(
        REPORT_DIR /
        "clustering_model_metrics.csv",
        index=False
    )

    return metrics


def select_best_k(metrics):

    print("\n4. CLUSTER COUNT SELECTION")
    print("-" * 60)

    ranked = metrics.sort_values(

        [
            "silhouette_score",
            "mean_stability_ari"
        ],

        ascending=[False, False]
    )

    best = ranked.iloc[0]

    best_k = int(best["k"])

    print("Selected K:", best_k)

    print(
        "Silhouette Score:",
        round(best["silhouette_score"], 4)
    )

    print(
        "Davies-Bouldin Index:",
        round(best["davies_bouldin_index"], 4)
    )

    print(
        "Calinski-Harabasz Score:",
        round(best["calinski_harabasz_score"], 4)
    )

    print(
        "Mean stability ARI:",
        round(best["mean_stability_ari"], 4)
    )

    print(
        "Minimum cluster size:",
        int(best["minimum_cluster_size"])
    )

    if best["minimum_cluster_size"] < 3:

        print(
            "\nWARNING: Selected model contains "
            "a very small cluster."
        )

        print(
            "Inspect cluster membership before "
            "accepting the model."
        )

    if best["mean_stability_ari"] < 0.8:

        print(
            "\nWARNING: Cluster assignments "
            "vary across random seeds."
        )

    return best_k, best


def generate_cluster_profiles(df):

    print("\n6. CLUSTER PROFILE ANALYSIS")
    print("-" * 60)

    profile_columns = [
        "cpu_mean",
        "cpu_p95",
        "cpu_std",
        "memory_mean",
        "memory_p95",
        "memory_std",
        "disk_p95",
        "network_activity_mean",
        "observation_hours",
        "observation_count"
    ]

    profiles = df.groupby(
        "cluster_id"
    )[profile_columns].mean()

    profiles.insert(

        0,

        "machine_count",

        df.groupby(
            "cluster_id"
        ).size()
    )

    profiles.insert(

        1,

        "machine_percentage",

        profiles["machine_count"]
        / len(df) * 100
    )

    print(
        profiles.round(4).to_string()
    )

    profiles.to_csv(
        REPORT_DIR /
        "cluster_profiles.csv"
    )

    return profiles


def inspect_case_studies(df):

    print("\n7. IMPORTANT MACHINE CASE STUDIES")
    print("-" * 60)

    case_ids = [
        "m_1933",
        "m_1971",
        "m_1975",
        "m_1980"
    ]

    cases = df[
        df["machine_id"].isin(case_ids)
    ]

    columns = [
        "machine_id",
        "cluster_id",
        "cpu_mean",
        "cpu_p95",
        "memory_mean",
        "memory_p95",
        "observation_hours",
        "distance_to_centroid"
    ]

    print(
        cases[columns]
        .round(4)
        .to_string(index=False)
    )

    cases.to_csv(
        REPORT_DIR /
        "clustering_case_studies.csv",
        index=False
    )


def main():

    print("=" * 60)
    print("CLOUDWISE - K-MEANS RESOURCE PROFILING")
    print("=" * 60)

    df = load_dataset()

    df = create_features(df)

    X = df[FEATURE_COLUMNS]

    scaler = StandardScaler()

    X_scaled = scaler.fit_transform(X)

    metrics = evaluate_candidates(
        X_scaled
    )

    best_k, best_metrics = select_best_k(
        metrics
    )

    print("\n5. FINAL MODEL TRAINING")
    print("-" * 60)

    pipeline = Pipeline([

        (
            "scaler",
            StandardScaler()
        ),

        (
            "model",
            create_model(best_k)
        )
    ])

    pipeline.fit(X)

    labels = pipeline.predict(X)

    df["cluster_id"] = labels

    # Distance in standardized feature space.

    distances = pipeline.transform(X)

    df["distance_to_centroid"] = (
        distances[
            np.arange(len(df)),
            labels
        ]
    )

    if df["cluster_id"].nunique() != best_k:

        raise ValueError(
            "Unexpected final cluster count."
        )

    print("Final cluster count:", best_k)

    print("\nCluster distribution:")

    print(
        df["cluster_id"]
        .value_counts()
        .sort_index()
        .to_string()
    )

    df.to_csv(
        REPORT_DIR /
        "machine_cluster_assignments.csv",
        index=False
    )

    profiles = generate_cluster_profiles(
        df
    )

    # Convert centroids back to original units.

    final_scaler = pipeline.named_steps[
        "scaler"
    ]

    final_model = pipeline.named_steps[
        "model"
    ]

    centroids = final_scaler.inverse_transform(
        final_model.cluster_centers_
    )

    centroid_df = pd.DataFrame(
        centroids,
        columns=FEATURE_COLUMNS
    )

    centroid_df.insert(
        0,
        "cluster_id",
        range(best_k)
    )

    print("\nCluster centroids in original units:")

    print(
        centroid_df.round(4)
        .to_string(index=False)
    )

    centroid_df.to_csv(
        REPORT_DIR /
        "cluster_centroids.csv",
        index=False
    )

    inspect_case_studies(df)

    print("\n8. MODEL SAVING AND VERIFICATION")
    print("-" * 60)

    artifact = {

        "model": pipeline,

        "model_name": "K-Means",

        "feature_columns": FEATURE_COLUMNS,

        "source_columns": SOURCE_COLUMNS,

        "n_clusters": best_k,

        "training_records": len(df),

        "network_feature_formula":
            "(network_in_mean + network_out_mean) / 2",

        "selection_metric":
            "silhouette_score",

        "cluster_profiles":
            profiles.reset_index()
            .to_dict(orient="records"),

        "cluster_labels":
            "pending_manual_interpretation"
    }

    model_path = (
        MODEL_DIR /
        "clustering_model.joblib"
    )

    joblib.dump(
        artifact,
        model_path
    )

    loaded = joblib.load(
        model_path
    )

    original_labels = pipeline.predict(X)

    loaded_labels = loaded["model"].predict(X)

    if not np.array_equal(
        original_labels,
        loaded_labels
    ):

        raise ValueError(
            "Cluster prediction consistency failed."
        )

    if not np.allclose(
        pipeline.transform(X),
        loaded["model"].transform(X)
    ):

        raise ValueError(
            "Centroid distance consistency failed."
        )

    print("Saved model loading test: PASSED")

    info = {

        "model_name": "K-Means",

        "learning_type": "unsupervised",

        "feature_columns": FEATURE_COLUMNS,

        "training_records": len(df),

        "evaluated_k_values":
            metrics["k"].astype(int).tolist(),

        "selected_k": best_k,

        "selection_metric":
            "silhouette_score",

        "silhouette_score": float(
            best_metrics["silhouette_score"]
        ),

        "davies_bouldin_index": float(
            best_metrics["davies_bouldin_index"]
        ),

        "calinski_harabasz_score": float(
            best_metrics["calinski_harabasz_score"]
        ),

        "inertia": float(
            best_metrics["inertia"]
        ),

        "mean_stability_ari": float(
            best_metrics["mean_stability_ari"]
        ),

        "minimum_stability_ari": float(
            best_metrics["minimum_stability_ari"]
        ),

        "cluster_sizes": {

            str(key): int(value)

            for key, value in
            df["cluster_id"]
            .value_counts().items()
        },

        "evaluation_type":
            "internal_exploratory_clustering",

        "independent_test_dataset_available":
            False,

        "ground_truth_labels_available":
            False,

        "classification_accuracy":
            None
    }

    with open(

        REPORT_DIR /
        "clustering_model_info.json",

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
    print("K-MEANS RESOURCE PROFILING COMPLETED")
    print("=" * 60)


if __name__ == "__main__":
    main()
