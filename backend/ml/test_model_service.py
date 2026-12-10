import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(BASE_DIR))

from services.model_service import ModelService


DATA_DIR = BASE_DIR / "data" / "processed"
REPORT_DIR = BASE_DIR / "reports"


TEST_MACHINES = [
    "m_1933",
    "m_1971",
    "m_1975",
    "m_1980"
]


def test_financial_models(service):

    print("\n" + "=" * 65)
    print("2. FINANCIAL MODEL INFERENCE")
    print("=" * 65)

    billed_data = pd.read_csv(
        DATA_DIR / "cost_features.csv"
    )

    usage_data = pd.read_csv(
        DATA_DIR / "usage_cost_features.csv"
    )

    billed_row = (
        billed_data
        .sort_values("date")
        .iloc[-1]
        .to_dict()
    )

    usage_row = (
        usage_data
        .sort_values("date")
        .iloc[-1]
        .to_dict()
    )

    billed_inputs = {
        key: value
        for key, value in billed_row.items()
        if not key.startswith("target_")
    }

    usage_inputs = {
        key: value
        for key, value in usage_row.items()
        if not key.startswith("target_")
    }

    billed_result = service.predict_billed_cost(
        billed_inputs
    )

    usage_result = service.predict_usage_cost(
        usage_inputs
    )

    assert np.isfinite(
        billed_result["predicted_cost_usd"]
    )

    assert np.isfinite(
        usage_result["predicted_cost_usd"]
    )

    assert (
        usage_result["predicted_cost_usd"] >= 0
    )

    print(
        "Billed feature date:",
        billed_row["date"]
    )

    print(
        "Billed cost prediction: $"
        f"{billed_result['predicted_cost_usd']:.4f}"
    )

    print(
        "Usage feature date:",
        usage_row["date"]
    )

    print(
        "Usage cost prediction: $"
        f"{usage_result['predicted_cost_usd']:.4f}"
    )

    print("Financial inference: PASSED")

    return {
        "billed_feature_date": str(
            billed_row["date"]
        ),

        "usage_feature_date": str(
            usage_row["date"]
        ),

        "billed_cost": billed_result,

        "usage_cost": usage_result
    }


def test_machine_models(service):

    print("\n" + "=" * 65)
    print("3. MACHINE-LEVEL INFERENCE")
    print("=" * 65)

    results = []
    summary = []

    assignments = pd.read_csv(
        REPORT_DIR
        / "machine_cluster_assignments.csv"
    ).set_index("machine_id")

    for machine_id in TEST_MACHINES:

        print("\n" + "-" * 65)
        print("Machine:", machine_id)
        print("-" * 65)

        result = service.analyze_machine(
            machine_id
        )

        forecast = result["forecast"]
        anomalies = result["anomalies"]
        cluster = result["cluster"]

        current = result[
            "current_utilization"
        ]

        workload = service.get_latest_workload(
            machine_id
        )

        assert not any(
            key.startswith("target_")
            for key in workload
        )

        assert (
            0 <= forecast["predicted_cpu_p95"] <= 100
        )

        assert (
            0 <= forecast["predicted_memory_p95"] <= 100
        )

        assert (
            forecast["cpu_upper_estimate"]
            >= forecast["predicted_cpu_p95"]
        )

        assert (
            forecast["memory_upper_estimate"]
            >= forecast["predicted_memory_p95"]
        )

        assert (
            cluster["cluster_id"]
            == int(
                assignments.loc[
                    machine_id,
                    "cluster_id"
                ]
            )
        )

        assert np.isclose(
            cluster["distance_to_centroid"],

            float(
                assignments.loc[
                    machine_id,
                    "distance_to_centroid"
                ]
            )
        )

        assert anomalies[
            "global"
        ]["prediction"] in {-1, 1}

        assert anomalies[
            "temporal"
        ]["prediction"] in {-1, 1}

        print(
            "Current hour:",
            result["current_hour"]
        )

        print(
            "Forecast hour:",
            result["forecast_hour"]
        )

        print(
            "Current CPU P95:",
            round(current["cpu_p95"], 4)
        )

        print(
            "Predicted CPU P95:",
            round(
                forecast["predicted_cpu_p95"],
                4
            )
        )

        print(
            "CPU upper estimate:",
            round(
                forecast["cpu_upper_estimate"],
                4
            )
        )

        print(
            "Current memory P95:",
            round(current["memory_p95"], 4)
        )

        print(
            "Predicted memory P95:",
            round(
                forecast["predicted_memory_p95"],
                4
            )
        )

        print(
            "Memory upper estimate:",
            round(
                forecast["memory_upper_estimate"],
                4
            )
        )

        print(
            "Global anomaly:",
            anomalies["global"]["status"]
        )

        print(
            "Global anomaly score:",
            round(
                anomalies["global"]["anomaly_score"],
                4
            )
        )

        print(
            "Temporal anomaly:",
            anomalies["temporal"]["status"]
        )

        print(
            "Temporal anomaly score:",
            round(
                anomalies["temporal"]["anomaly_score"],
                4
            )
        )

        print(
            "Combined anomaly classification:",
            anomalies["classification"]
        )

        print(
            "Cluster:",
            cluster["cluster_id"]
        )

        print(
            "Cluster label:",
            cluster["cluster_label"]
        )

        print(
            "Distance to centroid:",
            round(
                cluster["distance_to_centroid"],
                4
            )
        )

        print("Machine inference: PASSED")

        results.append(result)

        summary.append({
            "machine_id": machine_id,

            "current_hour": result["current_hour"],

            "forecast_hour": result["forecast_hour"],

            "current_cpu_p95": current["cpu_p95"],

            "predicted_cpu_p95": (
                forecast["predicted_cpu_p95"]
            ),

            "cpu_upper_estimate": (
                forecast["cpu_upper_estimate"]
            ),

            "current_memory_p95": (
                current["memory_p95"]
            ),

            "predicted_memory_p95": (
                forecast["predicted_memory_p95"]
            ),

            "memory_upper_estimate": (
                forecast["memory_upper_estimate"]
            ),

            "global_anomaly": (
                anomalies["global"]["is_anomaly"]
            ),

            "temporal_anomaly": (
                anomalies["temporal"]["is_anomaly"]
            ),

            "anomaly_classification": (
                anomalies["classification"]
            ),

            "cluster_id": cluster["cluster_id"],

            "cluster_label": cluster["cluster_label"],

            "distance_to_centroid": (
                cluster["distance_to_centroid"]
            )
        })

    summary_df = pd.DataFrame(summary)

    print("\n" + "=" * 65)
    print("MACHINE INFERENCE SUMMARY")
    print("=" * 65)

    print(
        summary_df.round(4).to_string(
            index=False
        )
    )

    summary_df.to_csv(
        REPORT_DIR / "model_service_predictions.csv",
        index=False
    )

    return results


def test_invalid_inputs(service):

    print("\n" + "=" * 65)
    print("4. INPUT VALIDATION TESTS")
    print("=" * 65)

    try:

        service.analyze_machine(
            "invalid_machine_id"
        )

    except ValueError:

        print(
            "Unknown machine rejection: PASSED"
        )

    else:

        raise AssertionError(
            "Unknown machine was not rejected."
        )

    try:

        service.predict_workload({})

    except ValueError:

        print(
            "Missing feature rejection: PASSED"
        )

    else:

        raise AssertionError(
            "Missing features were not rejected."
        )

    invalid_values = service.get_latest_workload(
        TEST_MACHINES[0]
    )

    invalid_values["cpu_mean"] = 150

    try:

        service.predict_workload(
            invalid_values
        )

    except ValueError:

        print(
            "Invalid utilization rejection: PASSED"
        )

    else:

        raise AssertionError(
            "Invalid utilization was not rejected."
        )


def main():

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 65)
    print("CLOUDWISE - MODEL SERVICE TESTING")
    print("=" * 65)

    print("\n1. MODEL SERVICE INITIALIZATION")

    service = ModelService()

    status = service.get_model_status()

    print(
        json.dumps(
            status,
            indent=4,
            allow_nan=False
        )
    )

    assert status["loaded_models"] == 7

    assert status["available_machines"] == 148

    assert status["status"] == "ready"

    print("Model initialization: PASSED")

    financial_results = test_financial_models(
        service
    )

    machine_results = test_machine_models(
        service
    )

    test_invalid_inputs(service)

    print("\n" + "=" * 65)
    print("5. JSON SERIALIZATION TEST")
    print("=" * 65)

    report = {
        "model_status": status,

        "financial_predictions": (
            financial_results
        ),

        "machine_predictions": (
            machine_results
        ),

        "test_type": (
            "historical_functional_inference"
        ),

        "independent_accuracy_evaluation": False,

        "status": "passed"
    }

    json_text = json.dumps(
        report,
        indent=4,
        allow_nan=False
    )

    report_path = (
        REPORT_DIR
        / "model_service_test_results.json"
    )

    report_path.write_text(
        json_text,
        encoding="utf-8"
    )

    print("JSON serialization: PASSED")

    print("\n" + "=" * 65)
    print("FINAL TEST SUMMARY")
    print("=" * 65)

    print("Models loaded: 7 / 7")
    print("Financial models tested: 2 / 2")

    print(
        "Machine case studies tested:",
        len(machine_results),
        "/",
        len(TEST_MACHINES)
    )

    print("Target exclusion: PASSED")
    print("Cluster consistency: PASSED")
    print("Input validation: PASSED")
    print("JSON serialization: PASSED")

    print("\nReports saved:")

    print(
        REPORT_DIR
        / "model_service_predictions.csv"
    )

    print(report_path)

    print(
        "\nMODEL SERVICE TESTING COMPLETED SUCCESSFULLY"
    )


if __name__ == "__main__":

    main()
