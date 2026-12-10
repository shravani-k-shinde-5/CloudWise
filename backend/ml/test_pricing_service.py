import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(BASE_DIR))

from services.pricing_service import PricingService


REPORT_DIR = BASE_DIR / "reports"


def main():

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 65)
    print("CLOUDWISE - PRICING SERVICE TESTING")
    print("=" * 65)

    # -------------------------------------------------
    # 1. CATALOG VALIDATION
    # -------------------------------------------------

    print("\n1. PRICING CATALOG VALIDATION")

    service = PricingService()

    summary = service.get_catalog_summary()

    print(
        json.dumps(
            summary,
            indent=4,
            allow_nan=False
        )
    )

    assert summary["total_instances"] == 92

    print("Catalog validation: PASSED")

    # -------------------------------------------------
    # 2. INSTANCE LOOKUP
    # -------------------------------------------------

    print("\n2. INSTANCE LOOKUP")

    current = service.get_instance(
        "c6i.large"
    )

    print(
        json.dumps(
            current,
            indent=4
        )
    )

    assert current["vcpu"] == 2

    assert current["memory_gib"] == 4

    assert np.isclose(
        current["hourly_price_usd"],
        0.085
    )

    assert np.isclose(
        current["monthly_price_usd"],
        62.05
    )

    print("Instance lookup: PASSED")

    # -------------------------------------------------
    # 3. COST CALCULATION
    # -------------------------------------------------

    print("\n3. COST CALCULATION")

    comparison_instance = (
        service.get_instance("t3a.medium")
    )

    savings = service.calculate_savings(
        current,
        comparison_instance
    )

    print(
        json.dumps(
            savings,
            indent=4
        )
    )

    assert np.isclose(
        savings[
            "estimated_monthly_savings_usd"
        ],
        44.092
    )

    assert np.isclose(
        savings[
            "estimated_annual_savings_usd"
        ],
        529.104
    )

    print("Cost calculation: PASSED")

    print(
        "Note: Price comparison only. "
        "Not a performance-equivalent recommendation."
    )

    # -------------------------------------------------
    # 4. CANDIDATE FILTERING
    # -------------------------------------------------

    print("\n4. COMPATIBLE CANDIDATE FILTERING")

    candidates = service.find_candidates(
        current_instance=current,
        required_vcpu=2,
        required_memory_gib=4,
        allow_burstable=False,
        cheaper_only=True
    )

    for candidate in candidates:

        assert candidate["vcpu"] >= 2

        assert candidate["memory_gib"] >= 4

        assert not candidate["is_burstable"]

        assert (
            candidate["hourly_price_usd"]
            < current["hourly_price_usd"]
        )

        assert (
            candidate["instance_type"]
            != current["instance_type"]
        )

        for column in (
            service.COMPATIBILITY_COLUMNS
        ):

            assert (
                candidate[column].casefold()
                == current[column].casefold()
            )

    prices = [
        candidate["hourly_price_usd"]
        for candidate in candidates
    ]

    assert prices == sorted(prices)

    print(
        "Compatible cheaper candidates:",
        len(candidates)
    )

    if candidates:

        print(
            pd.DataFrame(candidates)[[
                "instance_type",
                "vcpu",
                "memory_gib",
                "hourly_price_usd",
                "estimated_monthly_savings_usd"
            ]].head(10).round(4).to_string(
                index=False
            )
        )

    else:

        print(
            "No cheaper non-burstable candidates "
            "satisfy this scenario."
        )

    print("Candidate filtering: PASSED")

    # -------------------------------------------------
    # 5. BURSTABLE POLICY
    # -------------------------------------------------

    print("\n5. BURSTABLE POLICY")

    burstable_candidates = (
        service.find_candidates(
            current_instance=current,
            required_vcpu=2,
            required_memory_gib=4,
            allow_burstable=True,
            cheaper_only=True
        )
    )

    candidate_names = [
        item["instance_type"]
        for item in burstable_candidates
    ]

    assert "t3a.medium" in candidate_names

    assert "t3a.medium" not in [
        item["instance_type"]
        for item in candidates
    ]

    print(
        "Candidates with burstable disabled:",
        len(candidates)
    )

    print(
        "Candidates with burstable enabled:",
        len(burstable_candidates)
    )

    print("Burstable policy: PASSED")

    # -------------------------------------------------
    # 6. IMPOSSIBLE CAPACITY TEST
    # -------------------------------------------------

    print("\n6. IMPOSSIBLE CAPACITY TEST")

    impossible = service.find_candidates(
        current_instance=current,
        required_vcpu=100000,
        required_memory_gib=100000
    )

    assert impossible == []

    print("Impossible capacity rejection: PASSED")

    # -------------------------------------------------
    # 7. INVALID INPUT TESTS
    # -------------------------------------------------

    print("\n7. INVALID INPUT TESTS")

    try:

        service.get_instance(
            "invalid.instance"
        )

    except ValueError:

        print("Unknown instance rejection: PASSED")

    else:

        raise AssertionError(
            "Unknown instance was not rejected."
        )

    try:

        service.find_candidates(
            current_instance=current,
            required_vcpu=-2,
            required_memory_gib=4
        )

    except ValueError:

        print("Negative capacity rejection: PASSED")

    else:

        raise AssertionError(
            "Negative capacity was not rejected."
        )

    try:

        service.get_instance(
            "c6i.large",
            monthly_hours=900
        )

    except ValueError:

        print("Invalid running hours rejection: PASSED")

    else:

        raise AssertionError(
            "Invalid hours were not rejected."
        )

    # -------------------------------------------------
    # 8. CUSTOM MONTHLY HOURS
    # -------------------------------------------------

    print("\n8. CUSTOM MONTHLY HOURS")

    custom = service.get_instance(
        "c6i.large",
        monthly_hours=160
    )

    assert np.isclose(
        custom["monthly_price_usd"],
        13.60
    )

    print(
        "160-hour compute cost: $"
        f"{custom['monthly_price_usd']:.2f}"
    )

    print("Custom running hours: PASSED")

    # -------------------------------------------------
    # 9. POSITIVE CANDIDATE SEARCH
    # -------------------------------------------------

    print("\n9. POSITIVE CANDIDATE SEARCH")

    all_compatible = service.find_candidates(
        current_instance=current,
        required_vcpu=2,
        required_memory_gib=4,
        allow_burstable=False,
        cheaper_only=False
    )

    assert len(all_compatible) > 0

    for candidate in all_compatible:

        assert candidate["vcpu"] >= 2

        assert candidate["memory_gib"] >= 4

        assert not candidate["is_burstable"]

        for column in (
            service.COMPATIBILITY_COLUMNS
        ):

            assert (
                candidate[column].casefold()
                == current[column].casefold()
            )

    print(
        "Compatible alternatives:",
        len(all_compatible)
    )

    print("Positive candidate search: PASSED")

    # -------------------------------------------------
    # 10. SAVE TEST REPORTS
    # -------------------------------------------------

    print("\n10. REPORT GENERATION")

    report = {
        "catalog_summary": summary,

        "current_instance": current,

        "price_comparison": savings,

        "non_burstable_cheaper_candidates": (
            candidates
        ),

        "burstable_enabled_candidates": (
            burstable_candidates
        ),

        "all_non_burstable_alternatives": (
            all_compatible
        ),

        "custom_hours_example": custom,

        "live_pricing": False,

        "performance_equivalence_verified": False,

        "status": "passed"
    }

    report_path = (
        REPORT_DIR
        / "pricing_service_test_results.json"
    )

    report_path.write_text(
        json.dumps(
            report,
            indent=4,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    candidate_path = (
        REPORT_DIR
        / "pricing_service_candidates.csv"
    )

    pd.DataFrame(
        all_compatible
    ).to_csv(
        candidate_path,
        index=False
    )

    print("JSON serialization: PASSED")

    print("\n" + "=" * 65)
    print("FINAL PRICING SERVICE TEST SUMMARY")
    print("=" * 65)

    print("Catalog validation: PASSED")
    print("Instance lookup: PASSED")
    print("Cost calculation: PASSED")
    print("Candidate filtering: PASSED")
    print("Burstable policy: PASSED")
    print("Impossible capacity rejection: PASSED")
    print("Input validation: PASSED")
    print("Custom running hours: PASSED")
    print("Positive candidate search: PASSED")
    print("Report generation: PASSED")

    print("\nReports saved:")
    print(report_path)
    print(candidate_path)

    print(
        "\nPRICING SERVICE TESTING "
        "COMPLETED SUCCESSFULLY"
    )


if __name__ == "__main__":

    main()
