import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(BASE_DIR))

from services.optimization_engine import OptimizationEngine


REPORT_DIR = BASE_DIR / "reports"

CURRENT_INSTANCE = "m5.4xlarge"

MONTHLY_HOURS = 730

HEADROOM_VALUES = [
    0.10,
    0.20,
    0.30,
    0.40
]


def main():

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 65)
    print("CLOUDWISE - OPTIMIZATION SENSITIVITY ANALYSIS")
    print("=" * 65)

    engine = OptimizationEngine()

    machines = pd.read_csv(
        BASE_DIR
        / "data"
        / "processed"
        / "machine_features.csv"
    )

    machine_ids = sorted(
        machines["machine_id"]
        .unique()
        .tolist()
    )

    print("\nAvailable machines:", len(machine_ids))
    print("Assumed instance:", CURRENT_INSTANCE)
    print("Monthly hours:", MONTHLY_HOURS)

    scenario_rows = []
    machine_rows = []
    review_rows = []

    for headroom in HEADROOM_VALUES:

        print("\n" + "-" * 65)

        print(
            "HEADROOM POLICY:",
            headroom * 100,
            "%"
        )

        results = []

        for index, machine_id in enumerate(
            machine_ids,
            start=1
        ):

            result = engine.optimize_machine(
                machine_id=machine_id,
                current_instance_type=CURRENT_INSTANCE,
                headroom=headroom,
                monthly_hours=MONTHLY_HOURS
            )

            results.append(result)

            requirements = result[
                "resource_requirements"
            ]

            financial = result[
                "financial_summary"
            ]

            candidate = result[
                "recommended_instance"
            ]

            if candidate is not None:

                assert (
                    candidate["vcpu"]
                    >= requirements["required_vcpu"]
                )

                assert (
                    candidate["memory_gib"]
                    >= requirements["required_memory_gib"]
                )

                assert not candidate["is_burstable"]

            else:

                assert (
                    financial[
                        "estimated_monthly_savings_usd"
                    ] == 0
                )

            assert np.isclose(
                financial["current_monthly_cost_usd"]
                - financial["estimated_monthly_cost_usd"],
                financial["estimated_monthly_savings_usd"]
            )

            machine_rows.append({

                "machine_id": machine_id,

                "headroom_percentage": (
                    headroom * 100
                ),

                "recommendation": (
                    result["recommendation"]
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

                "recommended_instance": (
                    candidate["instance_type"]
                    if candidate else None
                ),

                "capacity_review_required": (
                    result["capacity_review_required"]
                ),

                **financial
            })

            # Audit potential opportunities suppressed
            # by the capacity-review priority policy.

            if (
                result["recommendation"]
                == "CAPACITY_REVIEW"
                and result["candidate_count"] > 0
            ):

                alternatives = result[
                    "alternatives_for_review"
                ]

                if alternatives:

                    alternative = alternatives[0]

                    review_rows.append({

                        "machine_id": machine_id,

                        "headroom_percentage": (
                            headroom * 100
                        ),

                        "current_instance": (
                            CURRENT_INSTANCE
                        ),

                        "alternative_instance": (
                            alternative["instance_type"]
                        ),

                        "required_vcpu": (
                            requirements["required_vcpu"]
                        ),

                        "required_memory_gib": (
                            requirements[
                                "required_memory_gib"
                            ]
                        ),

                        "alternative_vcpu": (
                            alternative["vcpu"]
                        ),

                        "alternative_memory_gib": (
                            alternative["memory_gib"]
                        ),

                        "potential_monthly_price_difference": (
                            alternative[
                                "estimated_monthly_savings_usd"
                            ]
                        ),

                        "selected_for_migration": False
                    })

            if index % 50 == 0 or index == len(machine_ids):

                print(
                    f"Processed {index}/{len(machine_ids)}"
                )

        distribution = pd.Series([
            result["recommendation"]
            for result in results
        ]).value_counts()

        original_cost = sum(
            result["financial_summary"][
                "current_monthly_cost_usd"
            ]
            for result in results
        )

        optimized_cost = sum(
            result["financial_summary"][
                "estimated_monthly_cost_usd"
            ]
            for result in results
        )

        monthly_savings = sum(
            result["financial_summary"][
                "estimated_monthly_savings_usd"
            ]
            for result in results
        )

        assert np.isclose(
            original_cost - optimized_cost,
            monthly_savings
        )

        scenario = {

            "headroom_percentage": (
                headroom * 100
            ),

            "target_max_utilization": (
                (1 - headroom) * 100
            ),

            "machines_tested": len(results),

            "capacity_review": int(
                distribution.get(
                    "CAPACITY_REVIEW", 0
                )
            ),

            "rightsize_candidates": int(
                distribution.get(
                    "RIGHTSIZE_CANDIDATE", 0
                )
            ),

            "idle_investigation": int(
                distribution.get(
                    "INVESTIGATE_IDLE_RESOURCE", 0
                )
            ),

            "workload_change_investigation": int(
                distribution.get(
                    "INVESTIGATE_WORKLOAD_CHANGE", 0
                )
            ),

            "insufficient_history": int(
                distribution.get(
                    "INSUFFICIENT_HISTORY", 0
                )
            ),

            "retain_configuration": int(
                distribution.get(
                    "RETAIN_CONFIGURATION", 0
                )
            ),

            "original_monthly_cost_usd": (
                original_cost
            ),

            "estimated_monthly_cost_usd": (
                optimized_cost
            ),

            "estimated_monthly_savings_usd": (
                monthly_savings
            ),

            "estimated_annual_savings_usd": (
                monthly_savings * 12
            ),

            "estimated_savings_percentage": (
                monthly_savings
                / original_cost
                * 100
            )
        }

        scenario_rows.append(scenario)

        print("\nRecommendation distribution:")

        print(distribution.to_string())

        print(
            "\nEstimated monthly savings: $"
            f"{monthly_savings:,.2f}"
        )

    scenario_df = pd.DataFrame(
        scenario_rows
    )

    machine_df = pd.DataFrame(
        machine_rows
    )

    review_columns = [
        "machine_id",
        "headroom_percentage",
        "current_instance",
        "alternative_instance",
        "required_vcpu",
        "required_memory_gib",
        "alternative_vcpu",
        "alternative_memory_gib",
        "potential_monthly_price_difference",
        "selected_for_migration"
    ]

    review_df = pd.DataFrame(
        review_rows,
        columns=review_columns
    )

    print("\n" + "=" * 65)
    print("HEADROOM POLICY COMPARISON")
    print("=" * 65)

    print(
        scenario_df.round(4)
        .to_string(index=False)
    )

    # Verify that increasing headroom never
    # decreases calculated resource requirements.

    print("\nRESOURCE REQUIREMENT MONOTONICITY")

    for machine_id, group in machine_df.groupby(
        "machine_id"
    ):

        group = group.sort_values(
            "headroom_percentage"
        )

        cpu_difference = np.diff(
            group["required_vcpu"].to_numpy()
        )

        memory_difference = np.diff(
            group["required_memory_gib"].to_numpy()
        )

        assert (cpu_difference >= -1e-8).all()

        assert (memory_difference >= -1e-8).all()

    print("CPU requirement monotonicity: PASSED")
    print("Memory requirement monotonicity: PASSED")

    # Verify reproduction of the original
    # 20% batch optimization experiment.

    baseline_path = (
        REPORT_DIR
        / "batch_optimization_results.json"
    )

    if baseline_path.exists():

        baseline = json.loads(
            baseline_path.read_text(
                encoding="utf-8"
            )
        )

        baseline_savings = baseline[
            "financial_summary"
        ]["estimated_monthly_savings_usd"]

        repeated = scenario_df.loc[
            scenario_df["headroom_percentage"] == 20,
            "estimated_monthly_savings_usd"
        ].iloc[0]

        assert np.isclose(
            baseline_savings,
            repeated
        )

        print(
            "Original 20% savings reproduction: PASSED"
        )

    else:

        print(
            "Original batch report unavailable. "
            "Reproduction check skipped."
        )

    print("\nCAPACITY REVIEW ALTERNATIVE AUDIT")

    print(
        "Scenario-machine combinations with "
        "cheaper modeled alternatives:",
        len(review_df)
    )

    if not review_df.empty:

        print(
            review_df.round(4)
            .head(15)
            .to_string(index=False)
        )

    else:

        print(
            "No suppressed alternatives identified."
        )

    scenario_df.to_csv(
        REPORT_DIR
        / "optimization_sensitivity_summary.csv",
        index=False
    )

    machine_df.to_csv(
        REPORT_DIR
        / "optimization_sensitivity_machines.csv",
        index=False
    )

    review_df.to_csv(
        REPORT_DIR
        / "capacity_review_alternatives.csv",
        index=False
    )

    report = {

        "analysis_mode": (
            "historical_aws_simulation"
        ),

        "assumed_instance": CURRENT_INSTANCE,

        "monthly_hours": MONTHLY_HOURS,

        "default_headroom_percentage": 20,

        "headroom_policies": [
            10, 20, 30, 40
        ],

        "total_scenario_machine_evaluations": (
            len(machine_df)
        ),

        "scenario_results": (
            scenario_rows
        ),

        "capacity_review_alternative_count": (
            len(review_df)
        ),

        "default_policy_changed": False,

        "realized_savings_verified": False,

        "status": "passed"
    }

    (
        REPORT_DIR
        / "optimization_sensitivity_results.json"
    ).write_text(
        json.dumps(
            report,
            indent=4,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    print("\nReports generated successfully.")

    print(
        "Total scenario-machine evaluations:",
        len(machine_df)
    )

    print(
        "OPTIMIZATION SENSITIVITY ANALYSIS COMPLETED"
    )


if __name__ == "__main__":

    main()
