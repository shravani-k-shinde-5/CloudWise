from pathlib import Path

import joblib


BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models"

MODEL_NAMES = [
    "cost_model",
    "usage_cost_model",
    "cpu_model",
    "memory_model",
    "anomaly_model",
    "temporal_anomaly_model",
    "clustering_model"
]


def main():

    print("=" * 65)
    print("CLOUDWISE - MODEL INTERFACE INSPECTION")
    print("=" * 65)

    successful = 0
    failed = 0

    for name in MODEL_NAMES:

        print("\n" + "-" * 65)
        print("MODEL:", name)
        print("-" * 65)

        path = MODEL_DIR / f"{name}.joblib"

        if not path.exists():

            print("ERROR: Model file not found.")
            failed += 1
            continue

        try:

            artifact = joblib.load(path)

            if not isinstance(artifact, dict):
                raise TypeError(
                    "Expected a dictionary artifact."
                )

            print("File size:", path.stat().st_size, "bytes")

            print("Artifact keys:", list(artifact.keys()))

            estimator = artifact["model"]

            print(
                "Estimator:",
                type(estimator).__name__
            )

            print("\nMetadata:")

            for key, value in artifact.items():

                if key not in [
                    "model",
                    "cluster_profiles"
                ]:

                    print(f"{key}: {value}")

            features = artifact.get(
                "feature_columns", []
            )

            print("\nExpected feature count:", len(features))

            print("Expected feature order:")

            for index, feature in enumerate(
                features, start=1
            ):

                print(f"  {index}. {feature}")

            if hasattr(estimator, "feature_names_in_"):

                actual_features = list(
                    estimator.feature_names_in_
                )

                if actual_features != features:

                    raise ValueError(
                        "Saved feature order does not "
                        "match estimator feature order."
                    )

                print("Feature order verification: PASSED")

            else:

                print(
                    "Feature-name verification unavailable "
                    "for this estimator."
                )

            print("Model loading: PASSED")

            successful += 1

        except Exception as error:

            print("ERROR:", str(error))

            failed += 1

    print("\n" + "=" * 65)
    print("INSPECTION SUMMARY")
    print("=" * 65)

    print("Expected models:", len(MODEL_NAMES))
    print("Successful:", successful)
    print("Failed:", failed)

    if failed == 0:

        print("All primary models loaded successfully.")

    else:

        print("Some models require investigation.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
