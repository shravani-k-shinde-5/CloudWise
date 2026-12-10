import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(BASE_DIR))

from services.optimization_engine import (
    OptimizationEngine
)


REPORT_DIR = BASE_DIR / "reports"

TEST_MACHINES = [
    "m_1933",
    "m_1971",
    "m_1975",
    "m_1980"
]


def select_demo_instance(engine):

    catalog = (
        engine.pricing_service.catalog.copy()
    )

    eligible = catalog[
        (~catalog["is_burstable"])
        & (catalog["region"] == "ap-south-1")
        & (catalog["architecture"] == "x86_64")
        & (catalog["operating_system"] == "Linux")
        & (catalog["tenancy"] == "Shared")
        & (catalog["pricing_model"] == "OnDemand")
        & (catalog["currency"] == "USD")
    ].copy()

    if eligible.empty:

        raise ValueError(
            "No eligible demonstration instance."
        )

    eligible["scenario_distance"] = (
        abs(eligible["vcpu"] - 16) / 16
        +
        abs(eligible["memory_gib"] - 64) / 64
    )

    eligible = eligible.sort_values([
        "scenario_distance",
        "hourly_price_usd",
        "instance_type"
    ])

    return str(
        eligible.iloc[0]["instance_type"]
    )


def verify_recommendation(result):

    requirements = result[
        "resource_requirements"
    ]

    current = result["current_instance"]

    financial = result["financial_summary"]

    candidate = result["recommended_instance"]

    assert result["automatic_execution"] is False

    assert (
        result["realized_savings_verified"]
        is False
    )

    assert result["manual_review_required"]

    assert requirements["required_vcpu"] >= 0

    assert (
        requirements["required_memory_gib"] >= 0
    )

    assert np.isclose(
        financial["current_monthly_cost_usd"]
        - financial["estimated_monthly_cost_usd"],

        financial[
            "estimated_monthly_savings_usd"
        ]
    )

    assert np.isclose(
        financial["estimated_annual_savings_usd"],

        financial[
            "estimated_monthly_savings_usd"
        ] * 12
    )

    if candidate is not None:

        assert (
            result["recommendation"]
            == "RIGHTSIZE_CANDIDATE"
        )

        assert (
            candidate["vcpu"]
            >= requirements["required_vcpu"]
        )

        assert (
            candidate["memory_gib"]
            >= requirements["required_memory_gib"]
        )

        assert not candidate["is_burstable"]

        assert (
            candidate["hourly_price_usd"]
            < current["hourly_price_usd"]
        )

        assert (
            financial[
                "estimated_monthly_savings_usd"
            ] > 0
        )

        target = requirements[
            "target_max_utilization"
        ]

        assert (
            candidate[
                "estimated_candidate_cpu_percent"
            ] <= target + 0.000001
        )

        assert (
            candidate[
                "estimated_candidate_memory_percent"
            ] <= target + 0.000001
        )

        for column in [
            "region",
            "architecture",
            "operating_system",
            "tenancy",
            "pricing_model",
            "currency"
        ]:

            assert (
                candidate[column].casefold()
                == current[column].casefold()
            )

    else:

        assert (
            financial[
                "estimated_monthly_savings_usd"
            ] == 0
        )

        assert (
            financial[
                "estimated_annual_savings_usd"
            ] == 0
        )


def print_result(result):

    requirements = result[
        "resource_requirements"
    ]

    financial = result["financial_summary"]

    current = result["current_instance"]

    candidate = result["recommended_instance"]

    print("\n" + "-" * 65)

    print("Machine:", result["machine_id"])

    print(
        "Recommendation:",
        result["recommendation"]
    )

    print(
        "Assumed current instance:",
        current["instance_type"]
    )

    print(
        "Current capacity:",
        current["vcpu"],
        "vCPU /",
        current["memory_gib"],
        "GiB"
    )

    print(
        "Required vCPU:",
        round(requirements["required_vcpu"], 4)
    )

    print(
        "Required memory GiB:",
        round(
            requirements["required_memory_gib"],
            4
        )
    )

    print(
        "Candidate count:",
        result["candidate_count"]
    )

    print(
        "Recommended instance:",
        candidate["instance_type"]
        if candidate else "None"
    )

    if candidate:

        print(
            "Candidate capacity:",
            candidate["vcpu"],
            "vCPU /",
            candidate["memory_gib"],
            "GiB"
        )

        print(
            "Estimated candidate CPU utilization:",
            round(
                candidate[
                    "estimated_candidate_cpu_percent"
                ],
                4
            )
        )

        print(
            "Estimated candidate memory utilization:",
            round(
                candidate[
                    "estimated_candidate_memory_percent"
                ],
                4
            )
        )

    print(
        "Current monthly cost: $"
        f"{financial['current_monthly_cost_usd']:.2f}"
    )

    print(
        "Estimated monthly cost: $"
        f"{financial['estimated_monthly_cost_usd']:.2f}"
    )

    print(
        "Estimated monthly savings: $"
        f"{financial['estimated_monthly_savings_usd']:.2f}"
    )

    print(
        "Estimated annual savings: $"
        f"{financial['estimated_annual_savings_usd']:.2f}"
    )

    print(
        "Savings percentage:",
        round(
            financial[
                "estimated_savings_percentage"
            ],
            4
        )
    )

    print("\nRecommendation reasons:")

    for reason in result["reasons"]:

        print("-", reason)

    print("Recommendation verification: PASSED")


def test_invalid_inputs(engine, instance_type):

    tests = [
        {
            "machine_id": "unknown_machine",
            "current_instance_type": instance_type
        },

        {
            "machine_id": "m_1971",
            "current_instance_type": "unknown.instance"
        },

        {
            "machine_id": "m_1971",
            "current_instance_type": instance_type,
            "headroom": 1.0
        },

        {
            "machine_id": "m_1971",
            "current_instance_type": instance_type,
            "monthly_hours": 900
        }
    ]

    for index, arguments in enumerate(
        tests,
        start=1
    ):

        try:

            engine.optimize_machine(**arguments)

        except ValueError:

            print(
                f"Invalid input test {index}: PASSED"
            )

        else:

            raise AssertionError(
                f"Invalid input test {index} failed."
            )


def main():

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 65)
    print("CLOUDWISE - OPTIMIZATION ENGINE TESTING")
    print("=" * 65)

    print("\n1. SERVICE INITIALIZATION")

    engine = OptimizationEngine()

    instance_type = select_demo_instance(
        engine
    )

    print("Service initialization: PASSED")

    print(
        "Hypothetical demonstration instance:",
        instance_type
    )

    print(
        "Note: These are simulated AWS assignments."
    )

    print("\n2. MACHINE RECOMMENDATION TESTS")

    results = []
    summary = []

    for machine_id in TEST_MACHINES:

        result = engine.optimize_machine(
            machine_id=machine_id,
            current_instance_type=instance_type,
            headroom=0.20,
            monthly_hours=730
        )

        verify_recommendation(result)

        print_result(result)

        results.append(result)

        candidate = result["recommended_instance"]

        financial = result["financial_summary"]

        requirements = result[
            "resource_requirements"
        ]

        summary.append({

            "machine_id": machine_id,

            "recommendation": (
                result["recommendation"]
            ),

            "assumed_current_instance": (
                instance_type
            ),

            "recommended_instance": (
                candidate["instance_type"]
                if candidate else None
            ),

            "required_vcpu": (
                requirements["required_vcpu"]
            ),

            "required_memory_gib": (
                requirements["required_memory_gib"]
            ),

            "candidate_count": (
                result["candidate_count"]
            ),

            **financial
        })

    print("\n3. EXPECTED WORKLOAD BEHAVIOR")

    indexed = {
        item["machine_id"]: item
        for item in results
    }

    assert (
        indexed["m_1933"]["recommendation"]
        == "CAPACITY_REVIEW"
    )

    print(
        "High-memory workload safeguard: PASSED"
    )

    for machine_id in [
        "m_1975",
        "m_1980"
    ]:

        assert (
            indexed[machine_id]["recommendation"]
            == "INVESTIGATE_IDLE_RESOURCE"
        )

        assert (
            indexed[machine_id][
                "recommended_instance"
            ] is None
        )

        print(
            f"{machine_id} idle safeguard: PASSED"
        )

    print("\n4. HEADROOM SENSITIVITY TEST")

    low = engine.optimize_machine(
        "m_1971",
        instance_type,
        headroom=0.10
    )

    high = engine.optimize_machine(
        "m_1971",
        instance_type,
        headroom=0.30
    )

    assert (
        high["resource_requirements"][
            "required_vcpu"
        ]
        >= low["resource_requirements"][
            "required_vcpu"
        ]
    )

    assert (
        high["resource_requirements"][
            "required_memory_gib"
        ]
        >= low["resource_requirements"][
            "required_memory_gib"
        ]
    )

    print("Headroom sensitivity: PASSED")

    print("\n5. INVALID INPUT TESTS")

    test_invalid_inputs(
        engine,
        instance_type
    )

    print("\n6. RECOMMENDATION SUMMARY")

    summary_df = pd.DataFrame(summary)

    print(
        summary_df.round(4).to_string(
            index=False
        )
    )

    rightsize_count = sum(
        result["recommendation"]
        == "RIGHTSIZE_CANDIDATE"
        for result in results
    )

    print(
        "\nRight-sizing recommendations:",
        rightsize_count
    )

    if rightsize_count == 0:

        print(
            "WARNING: No positive right-sizing "
            "case was produced. Additional "
            "positive-path testing is required."
        )

    print("\n7. REPORT GENERATION")

    csv_path = (
        REPORT_DIR
        / "optimization_recommendations.csv"
    )

    json_path = (
        REPORT_DIR
        / "optimization_test_results.json"
    )

    summary_df.to_csv(
        csv_path,
        index=False
    )

    report = {
        "analysis_mode": (
            "historical_aws_simulation"
        ),

        "assumed_instance": instance_type,

        "headroom_percentage": 20,

        "monthly_running_hours": 730,

        "machines_tested": len(results),

        "positive_rightsize_cases": (
            rightsize_count
        ),

        "positive_rightsize_path_verified": (
            rightsize_count > 0
        ),

        "realized_savings_verified": False,

        "recommendations": results,

        "functional_test_status": "passed"
    }

    json_path.write_text(
        json.dumps(
            report,
            indent=4,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    print("Report generation: PASSED")

    print("\n" + "=" * 65)
    print("FINAL OPTIMIZATION TEST SUMMARY")
    print("=" * 65)

    print("Service initialization: PASSED")

    print(
        "Machine case studies:",
        len(results),
        "/",
        len(TEST_MACHINES)
    )

    print("Capacity constraint checks: PASSED")
    print("Financial consistency: PASSED")
    print("High-memory safeguard: PASSED")
    print("Idle-resource safeguards: PASSED")
    print("Headroom sensitivity: PASSED")
    print("Invalid input rejection: PASSED")
    print("JSON serialization: PASSED")

    print(
        "Positive right-sizing path:",
        "PASSED"
        if rightsize_count > 0
        else "PENDING"
    )

    print("\nReports saved:")
    print(csv_path)
    print(json_path)

    print(
        "\nOPTIMIZATION FUNCTIONAL TESTING COMPLETED"
    )


if __name__ == "__main__":
    main()
