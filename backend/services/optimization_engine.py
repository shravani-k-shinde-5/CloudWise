import math

from services.model_service import ModelService
from services.pricing_service import PricingService


class OptimizationEngine:

    def __init__(
        self,
        model_service=None,
        pricing_service=None
    ):

        self.model_service = (
            model_service
            if model_service is not None
            else ModelService()
        )

        self.pricing_service = (
            pricing_service
            if pricing_service is not None
            else PricingService()
        )

    # -------------------------------------------------
    # 1. VALIDATE OPTIMIZATION PARAMETERS
    # -------------------------------------------------

    @staticmethod
    def validate_parameters(
        headroom,
        monthly_hours
    ):

        headroom = float(headroom)
        monthly_hours = float(monthly_hours)

        if not math.isfinite(headroom):
            raise ValueError(
                "Headroom must be finite."
            )

        if not 0.10 <= headroom <= 0.40:
            raise ValueError(
                "Headroom must be between "
                "0.10 and 0.40."
            )

        if not math.isfinite(monthly_hours):
            raise ValueError(
                "Monthly hours must be finite."
            )

        if not 1 <= monthly_hours <= 744:
            raise ValueError(
                "Monthly hours must be "
                "between 1 and 744."
            )

        return headroom, monthly_hours

    # -------------------------------------------------
    # 2. CONSERVATIVE RESOURCE REQUIREMENTS
    # -------------------------------------------------

    @staticmethod
    def calculate_requirements(
        analysis,
        current_instance,
        headroom
    ):

        historical = analysis[
            "historical_utilization"
        ]

        current = analysis[
            "current_utilization"
        ]

        forecast = analysis["forecast"]

        cpu_demand = max(
            historical["cpu_max"],
            current["cpu_p95"],
            forecast["cpu_upper_estimate"]
        )

        memory_demand = max(
            historical["memory_max"],
            current["memory_p95"],
            forecast["memory_upper_estimate"]
        )

        for value in [
            cpu_demand,
            memory_demand
        ]:

            if not math.isfinite(value):
                raise ValueError(
                    "Non-finite resource demand."
                )

            if not 0 <= value <= 100:
                raise ValueError(
                    "Invalid utilization demand."
                )

        estimated_cpu_demand = (
            current_instance["vcpu"]
            * cpu_demand / 100
        )

        estimated_memory_demand = (
            current_instance["memory_gib"]
            * memory_demand / 100
        )

        required_vcpu = (
            estimated_cpu_demand
            / (1 - headroom)
        )

        required_memory_gib = (
            estimated_memory_demand
            / (1 - headroom)
        )

        return {
            "historical_cpu_peak": (
                historical["cpu_max"]
            ),

            "historical_memory_peak": (
                historical["memory_max"]
            ),

            "ml_cpu_upper_estimate": (
                forecast["cpu_upper_estimate"]
            ),

            "ml_memory_upper_estimate": (
                forecast["memory_upper_estimate"]
            ),

            "conservative_cpu_utilization": (
                cpu_demand
            ),

            "conservative_memory_utilization": (
                memory_demand
            ),

            "estimated_cpu_demand_vcpu": (
                estimated_cpu_demand
            ),

            "estimated_memory_demand_gib": (
                estimated_memory_demand
            ),

            "required_vcpu": required_vcpu,

            "required_memory_gib": (
                required_memory_gib
            ),

            "headroom_percentage": (
                headroom * 100
            ),

            "target_max_utilization": (
                (1 - headroom) * 100
            )
        }

    # -------------------------------------------------
    # 3. WORKLOAD CHARACTERISTICS
    # -------------------------------------------------

    @staticmethod
    def classify_workload(analysis):

        historical = analysis[
            "historical_utilization"
        ]

        forecast = analysis["forecast"]

        # Operational policy, not an ML classifier.
        # A long observation span is not proof
        # of uninterrupted monitoring.

        sufficient_history = (
            historical["observation_hours"] >= 72
            and historical["observation_count"] >= 1000
        )

        idle_candidate = (
            sufficient_history
            and historical["cpu_p95"] <= 5
            and historical["cpu_max"] <= 10
            and historical["memory_p95"] <= 10
            and historical["memory_max"] <= 15
            and forecast["predicted_cpu_p95"] <= 5
            and forecast["predicted_memory_p95"] <= 10
        )

        memory_constrained = (
            historical["memory_p95"] >= 80
            or forecast["memory_upper_estimate"] >= 80
        )

        low_cpu = (
            historical["cpu_p95"] <= 25
        )

        temporal_anomaly = analysis[
            "anomalies"
        ]["temporal"]["is_anomaly"]

        global_anomaly = analysis[
            "anomalies"
        ]["global"]["is_anomaly"]

        return {
            "sufficient_history": (
                sufficient_history
            ),

            "idle_candidate": idle_candidate,

            "memory_constrained": (
                memory_constrained
            ),

            "low_cpu": low_cpu,

            "global_anomaly": global_anomaly,

            "temporal_anomaly": temporal_anomaly
        }

    # -------------------------------------------------
    # 4. ESTIMATE CANDIDATE UTILIZATION
    # -------------------------------------------------

    @staticmethod
    def estimate_candidate_utilization(
        candidate,
        requirements
    ):

        cpu = (
            requirements[
                "estimated_cpu_demand_vcpu"
            ]
            / candidate["vcpu"]
            * 100
        )

        memory = (
            requirements[
                "estimated_memory_demand_gib"
            ]
            / candidate["memory_gib"]
            * 100
        )

        return {
            "estimated_candidate_cpu_percent": cpu,

            "estimated_candidate_memory_percent": (
                memory
            )
        }

    # -------------------------------------------------
    # 5. MAIN OPTIMIZATION METHOD
    # -------------------------------------------------

    def optimize_machine(
        self,
        machine_id,
        current_instance_type,
        headroom=0.20,
        monthly_hours=730
    ):

        headroom, monthly_hours = (
            self.validate_parameters(
                headroom,
                monthly_hours
            )
        )

        analysis = (
            self.model_service.analyze_machine(
                machine_id
            )
        )

        current_instance = (
            self.pricing_service.get_instance(
                current_instance_type,
                monthly_hours=monthly_hours
            )
        )

        requirements = (
            self.calculate_requirements(
                analysis,
                current_instance,
                headroom
            )
        )

        workload = self.classify_workload(
            analysis
        )

        capacity_review = (
            requirements["required_vcpu"]
            > current_instance["vcpu"]
            or requirements["required_memory_gib"]
            > current_instance["memory_gib"]
        )

        candidates = (
            self.pricing_service.find_candidates(
                current_instance=current_instance,

                required_vcpu=(
                    requirements["required_vcpu"]
                ),

                required_memory_gib=(
                    requirements[
                        "required_memory_gib"
                    ]
                ),

                monthly_hours=monthly_hours,

                allow_burstable=False,

                cheaper_only=True
            )
        )

        # Enrich each compatible candidate.

        for candidate in candidates:

            candidate.update(
                self.estimate_candidate_utilization(
                    candidate,
                    requirements
                )
            )

        reasons = []
        warnings = []

        warnings.append(
            "The AWS instance assignment is "
            "hypothetical and supplied for simulation."
        )

        warnings.append(
            "Utilization percentages are transferred "
            "to the assumed AWS capacity. Actual "
            "performance equivalence is not verified."
        )

        warnings.append(
            "Prices originate from a local catalog "
            "and are not live AWS prices."
        )

        warnings.append(
            "Savings exclude storage, networking, "
            "taxes, migration and other charges."
        )

        if workload["global_anomaly"]:

            reasons.append(
                "The global Isolation Forest detected "
                "an unusual workload profile."
            )

        if workload["temporal_anomaly"]:

            reasons.append(
                "The temporal Isolation Forest detected "
                "unusual hourly utilization changes."
            )

        if workload["low_cpu"]:

            reasons.append(
                "Historical CPU P95 indicates "
                "relatively low CPU utilization."
            )

        if workload["memory_constrained"]:

            reasons.append(
                "Memory demand is high. CPU-only "
                "downsizing would be inappropriate."
            )

        if current_instance["is_burstable"]:

            warnings.append(
                "The assumed current instance is "
                "burstable. CPU credit behavior "
                "has not been modeled."
            )

        selected_candidate = None

        # ---------------------------------------------
        # Recommendation priority
        # ---------------------------------------------

        if not workload["sufficient_history"]:

            recommendation = (
                "INSUFFICIENT_HISTORY"
            )

            reasons.append(
                "More workload monitoring is required "
                "before a resizing recommendation."
            )

        elif workload["temporal_anomaly"]:

            recommendation = (
                "INVESTIGATE_WORKLOAD_CHANGE"
            )

            reasons.append(
                "Review unusual workload changes "
                "before resizing."
            )

        elif current_instance["is_burstable"]:

            recommendation = (
                "REVIEW_BURSTABLE_CONFIGURATION"
            )

            reasons.append(
                "Review CPU credit and sustained "
                "performance requirements."
            )

        elif capacity_review:

            recommendation = "CAPACITY_REVIEW"

            reasons.append(
                "The current scenario cannot maintain "
                "the configured resource headroom."
            )

        elif workload["idle_candidate"]:

            recommendation = (
                "INVESTIGATE_IDLE_RESOURCE"
            )

            reasons.append(
                "Historical CPU and memory demand "
                "remain consistently low under "
                "the configured idle policy."
            )

            reasons.append(
                "Verify workload ownership and "
                "business requirements before "
                "stopping or resizing the resource."
            )

        elif candidates:

            recommendation = "RIGHTSIZE_CANDIDATE"

            selected_candidate = candidates[0]

            reasons.append(
                "A lower-cost non-burstable instance "
                "satisfies the modeled CPU and "
                "memory requirements."
            )

        else:

            recommendation = (
                "RETAIN_CONFIGURATION"
            )

            reasons.append(
                "No cheaper configuration satisfies "
                "all modeled capacity constraints."
            )

        # ---------------------------------------------
        # Financial summary
        # ---------------------------------------------

        current_cost = current_instance[
            "monthly_price_usd"
        ]

        if selected_candidate is not None:

            estimated_cost = selected_candidate[
                "monthly_price_usd"
            ]

            monthly_savings = selected_candidate[
                "estimated_monthly_savings_usd"
            ]

            annual_savings = selected_candidate[
                "estimated_annual_savings_usd"
            ]

            savings_percentage = selected_candidate[
                "estimated_savings_percentage"
            ]

        else:

            # No selected migration means no
            # resizing savings are claimed.

            estimated_cost = current_cost
            monthly_savings = 0.0
            annual_savings = 0.0
            savings_percentage = 0.0

        return {
            "machine_id": machine_id,

            "analysis_mode": (
                "historical_aws_simulation"
            ),

            "recommendation": recommendation,

            "current_instance": current_instance,

            "resource_requirements": requirements,

            "workload_characteristics": workload,

            "machine_analysis": analysis,

            "capacity_review_required": (
                capacity_review
            ),

            "recommended_instance": (
                selected_candidate
            ),

            "candidate_count": len(candidates),

            "alternatives_for_review": (
                candidates[:5]
            ),

            "financial_summary": {

                "current_monthly_cost_usd": (
                    current_cost
                ),

                "estimated_monthly_cost_usd": (
                    estimated_cost
                ),

                "estimated_monthly_savings_usd": (
                    monthly_savings
                ),

                "estimated_annual_savings_usd": (
                    annual_savings
                ),

                "estimated_savings_percentage": (
                    savings_percentage
                ),

                "monthly_running_hours": (
                    monthly_hours
                )
            },

            "reasons": reasons,

            "warnings": warnings,

            "manual_review_required": True,

            "automatic_execution": False,

            "realized_savings_verified": False
        }
