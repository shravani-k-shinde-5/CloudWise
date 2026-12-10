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
HEADROOM = 0.20
MONTHLY_HOURS = 730


def validate_result(result):

    current = result["current_instance"]
    candidate = result["recommended_instance"]
    requirements = result["resource_requirements"]
    financial = result["financial_summary"]

    assert result["automatic_execution"] is False
    assert result["realized_savings_verified"] is False
    assert result["manual_review_required"] is True

    assert np.isclose(
        financial["current_monthly_cost_usd"]
        - financial["estimated_monthly_cost_usd"],
        financial["estimated_monthly_savings_usd"]
    )

    assert np.isclose(
        financial["estimated_annual_savings_usd"],
        financial["estimated_monthly_savings_usd"] * 12
    )

    assert financial["estimated_monthly_savings_usd"] >= 0

    if candidate is not None:

        assert result["recommendation"] == "RIGHTSIZE_CANDIDATE"

        assert candidate["vcpu"] >= requirements["required_vcpu"]

        assert (
            candidate["memory_gib"]
            >= requirements["required_memory_gib"]
        )

        assert not candidate["is_burstable"]

        assert (
            candidate["hourly_price_usd"]
            < current["hourly_price_usd"]
        )

        assert not result["capacity_review_required"]

        target = requirements["target_max_utilization"]

        assert (
            candidate["estimated_candidate_cpu_percent"]
            <= target + 0.000001
        )

        assert (
            candidate["estimated_candidate_memory_percent"]
            <= target + 0.000001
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

        assert result["recommendation"] != "RIGHTSIZE_CANDIDATE"

        assert financial["estimated_monthly_savings_usd"] == 0

    json.dumps(result, allow_nan=False)


def create_summary_row(result):

    requirements = result["resource_requirements"]
    financial = result["financial_summary"]
    candidate = result["recommended_instance"]
    workload = result["workload_characteristics"]

    return {

        "machine_id": result["machine_id"],

        "recommendation": result["recommendation"],

        "assumed_current_instance": (
            result["current_instance"]["instance_type"]
        ),

        "recommended_instance": (
            candidate["instance_type"]
            if candidate else None
        ),

        "historical_cpu_peak": (
            requirements["historical_cpu_peak"]
        ),

        "historical_memory_peak": (
            requirements["historical_memory_peak"]
        ),

        "ml_cpu_upper_estimate": (
            requirements["ml_cpu_upper_estimate"]
        ),

        "ml_memory_upper_estimate": (
            requirements["ml_memory_upper_estimate"]
        ),

        "required_vcpu": requirements["required_vcpu"],

        "required_memory_gib": (
            requirements["required_memory_gib"]
        ),

        "candidate_count": result["candidate_count"],

        "capacity_review_required": (
            result["capacity_review_required"]
        ),

        "global_anomaly": workload["global_anomaly"],

        "temporal_anomaly": workload["temporal_anomaly"],

        "idle_candidate": workload["idle_candidate"],

        "memory_constrained": workload["memory_constrained"],

        **financial
    }


def main():

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 65)
    print("CLOUDWISE - BATCH OPTIMIZATION VALIDATION")
    print("=" * 65)

    print("\n1. SERVICE INITIALIZATION")

    engine = OptimizationEngine()

    machines = pd.read_csv(
        BASE_DIR
        / "data"
        / "processed"
        / "machine_features.csv"
    )

    machine_ids = sorted(
        machines["machine_id"].unique().tolist()
    )

    assert len(machine_ids) == 148

    print("Available machines:", len(machine_ids))
    print("Assumed current instance:", CURRENT_INSTANCE)
    print("Reserved headroom:", HEADROOM * 100, "%")
    print("Monthly running hours:", MONTHLY_HOURS)

    print("\n2. BATCH RECOMMENDATION GENERATION")

    results = []
    summary_rows = []
    failures = []

    for index, machine_id in enumerate(machine_ids, start=1):

        try:

            result = engine.optimize_machine(
                machine_id=machine_id,
                current_instance_type=CURRENT_INSTANCE,
                headroom=HEADROOM,
                monthly_hours=MONTHLY_HOURS
            )

            validate_result(result)

            results.append(result)

            summary_rows.append(
                create_summary_row(result)
            )

        except Exception as error:

            failures.append({
                "machine_id": machine_id,
                "error_type": type(error).__name__,
                "error_message": str(error)
            })

            print(
                f"FAILED: {machine_id} - {error}"
            )

        if index % 20 == 0 or index == len(machine_ids):

            print(
                f"Processed {index}/{len(machine_ids)} machines"
            )

    print("\n3. BATCH EXECUTION RESULTS")

    print("Successful machines:", len(results))
    print("Failed machines:", len(failures))

    failure_path = (
        REPORT_DIR / "batch_optimization_failures.json"
    )

    failure_path.write_text(
        json.dumps(failures, indent=4),
        encoding="utf-8"
    )

    if not summary_rows:

        raise RuntimeError(
            "No successful optimization results."
        )

    summary_df = pd.DataFrame(summary_rows)

    print("\n4. RECOMMENDATION DISTRIBUTION")

    distribution = (
        summary_df["recommendation"]
        .value_counts()
        .rename_axis("recommendation")
        .reset_index(name="machine_count")
    )

    distribution["percentage"] = (
        distribution["machine_count"]
        / len(summary_df)
        * 100
    )

    print(
        distribution.round(4).to_string(index=False)
    )

    print("\n5. FINANCIAL IMPACT ANALYSIS")

    original_cost = float(
        summary_df["current_monthly_cost_usd"].sum()
    )

    optimized_cost = float(
        summary_df["estimated_monthly_cost_usd"].sum()
    )

    monthly_savings = float(
        summary_df["estimated_monthly_savings_usd"].sum()
    )

    annual_savings = monthly_savings * 12

    savings_percentage = (
        monthly_savings / original_cost * 100
    )

    assert np.isclose(
        original_cost - optimized_cost,
        monthly_savings
    )

    financial_summary = {

        "original_monthly_cost_usd": original_cost,

        "estimated_monthly_cost_usd": optimized_cost,

        "estimated_monthly_savings_usd": monthly_savings,

        "estimated_annual_savings_usd": annual_savings,

        "estimated_savings_percentage": savings_percentage
    }

    print(
        json.dumps(financial_summary, indent=4)
    )

    print("\n6. TOP RIGHT-SIZING OPPORTUNITIES")

    rightsize = summary_df[
        summary_df["recommendation"] == "RIGHTSIZE_CANDIDATE"
    ].sort_values(
        "estimated_monthly_savings_usd",
        ascending=False
    )

    columns = [
        "machine_id",
        "assumed_current_instance",
        "recommended_instance",
        "required_vcpu",
        "required_memory_gib",
        "estimated_monthly_savings_usd",
        "estimated_savings_percentage"
    ]

    if rightsize.empty:

        print("No right-sizing opportunities found.")

    else:

        print(
            rightsize[columns]
            .head(10)
            .round(4)
            .to_string(index=False)
        )

    print("\n7. RESOURCE SAFEGUARD ANALYSIS")

    print(
        "Memory-constrained machines:",
        int(summary_df["memory_constrained"].sum())
    )

    print(
        "Capacity review flags:",
        int(summary_df["capacity_review_required"].sum())
    )

    print(
        "Global anomaly flags:",
        int(summary_df["global_anomaly"].sum())
    )

    print(
        "Temporal anomaly flags:",
        int(summary_df["temporal_anomaly"].sum())
    )

    print(
        "Idle candidate flags:",
        int(summary_df["idle_candidate"].sum())
    )

    print("\n8. REPORT GENERATION")

    summary_df.to_csv(
        REPORT_DIR / "batch_optimization_recommendations.csv",
        index=False
    )

    distribution.to_csv(
        REPORT_DIR / "batch_recommendation_distribution.csv",
        index=False
    )

    rightsize.to_csv(
        REPORT_DIR / "batch_rightsizing_opportunities.csv",
        index=False
    )

    report = {

        "analysis_mode": "historical_aws_simulation",

        "assumed_current_instance": CURRENT_INSTANCE,

        "headroom_percentage": HEADROOM * 100,

        "monthly_running_hours": MONTHLY_HOURS,

        "total_machines": len(machine_ids),

        "successful_machines": len(results),

        "failed_machines": len(failures),

        "recommendation_distribution": (
            distribution.to_dict(orient="records")
        ),

        "financial_summary": financial_summary,

        "rightsize_candidates": len(rightsize),

        "live_pricing": False,

        "actual_aws_assignments_verified": False,

        "realized_savings_verified": False,

        "recommendations": results,

        "failures": failures,

        "status": "passed" if not failures else "failed"
    }

    report_path = (
        REPORT_DIR / "batch_optimization_results.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4, allow_nan=False),
        encoding="utf-8"
    )

    print("Reports saved successfully.")

    print("\n" + "=" * 65)
    print("FINAL BATCH VALIDATION SUMMARY")
    print("=" * 65)

    print("Machines tested:", len(machine_ids))
    print("Successful:", len(results))
    print("Failed:", len(failures))
    print("Right-sizing candidates:", len(rightsize))

    print(
        "Estimated monthly savings: $"
        f"{monthly_savings:,.2f}"
    )

    print(
        "Estimated annual savings: $"
        f"{annual_savings:,.2f}"
    )

    print(
        "Estimated savings percentage:",
        round(savings_percentage, 4)
    )

    print(
        "Overall status:",
        "PASSED" if not failures else "FAILED"
    )

    print(
        "\nNote: All savings are hypothetical "
        "catalog-based estimates."
    )

    if failures:

        raise RuntimeError(
            f"{len(failures)} machine validations failed."
        )


if __name__ == "__main__":
    main()
