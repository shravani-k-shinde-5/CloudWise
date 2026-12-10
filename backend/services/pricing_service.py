from pathlib import Path

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent.parent

PRICING_PATH = (
    BASE_DIR
    / "data"
    / "processed"
    / "ec2_pricing.csv"
)


class PricingService:

    REQUIRED_COLUMNS = [
        "instance_type",
        "instance_family",
        "vcpu",
        "memory_gib",
        "hourly_price_usd",
        "family_code",
        "region",
        "operating_system",
        "tenancy",
        "pricing_model",
        "currency",
        "architecture",
        "is_burstable",
        "monthly_price_usd"
    ]

    COMPATIBILITY_COLUMNS = [
        "region",
        "operating_system",
        "tenancy",
        "pricing_model",
        "currency",
        "architecture"
    ]

    def __init__(self, pricing_path=PRICING_PATH):

        self.pricing_path = Path(pricing_path)

        self.catalog = self.load_catalog()

    # -------------------------------------------------
    # 1. LOAD AND VALIDATE PRICING CATALOG
    # -------------------------------------------------

    def load_catalog(self):

        if not self.pricing_path.exists():

            raise FileNotFoundError(
                f"Pricing catalog not found: "
                f"{self.pricing_path}"
            )

        df = pd.read_csv(self.pricing_path)

        missing_columns = (
            set(self.REQUIRED_COLUMNS)
            - set(df.columns)
        )

        if missing_columns:

            raise ValueError(
                f"Missing pricing columns: "
                f"{missing_columns}"
            )

        df = df[self.REQUIRED_COLUMNS].copy()

        if df.empty:

            raise ValueError(
                "Pricing catalog is empty."
            )

        if df.isna().any().any():

            raise ValueError(
                "Missing values found in pricing catalog."
            )

        numeric_columns = [
            "vcpu",
            "memory_gib",
            "hourly_price_usd",
            "monthly_price_usd"
        ]

        for column in numeric_columns:

            df[column] = pd.to_numeric(
                df[column],
                errors="raise"
            )

        if not np.isfinite(
            df[numeric_columns].to_numpy()
        ).all():

            raise ValueError(
                "Non-finite numeric pricing values."
            )

        if (df[numeric_columns] <= 0).any().any():

            raise ValueError(
                "Capacity and price values must "
                "be positive."
            )

        if not np.equal(
            df["vcpu"],
            np.floor(df["vcpu"])
        ).all():

            raise ValueError(
                "vCPU values must be whole numbers."
            )

        text_columns = [
            "instance_type",
            "instance_family",
            "family_code",
            *self.COMPATIBILITY_COLUMNS
        ]

        for column in text_columns:

            df[column] = (
                df[column]
                .astype(str)
                .str.strip()
            )

            if df[column].eq("").any():

                raise ValueError(
                    f"Empty values in {column}."
                )

        burstable_values = (
            df["is_burstable"]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        df["is_burstable"] = (
            burstable_values.map({
                "true": True,
                "false": False,
                "1": True,
                "0": False
            })
        )

        if df["is_burstable"].isna().any():

            raise ValueError(
                "Invalid burstable instance values."
            )

        df["is_burstable"] = (
            df["is_burstable"].astype(bool)
        )

        identity_columns = [
            "instance_type",
            *self.COMPATIBILITY_COLUMNS
        ]

        if df.duplicated(identity_columns).any():

            raise ValueError(
                "Duplicate instance configurations "
                "found in pricing catalog."
            )

        if not np.allclose(
            df["monthly_price_usd"],
            df["hourly_price_usd"] * 730,
            rtol=0,
            atol=0.01
        ):

            raise ValueError(
                "Monthly prices are inconsistent "
                "with 730-hour estimates."
            )

        return df.sort_values(
            [
                "hourly_price_usd",
                "instance_type"
            ]
        ).reset_index(drop=True)

    # -------------------------------------------------
    # 2. INPUT VALIDATION
    # -------------------------------------------------

    @staticmethod
    def validate_number(
        value,
        name,
        minimum=0,
        maximum=None
    ):

        value = float(value)

        if not np.isfinite(value):

            raise ValueError(
                f"{name} must be finite."
            )

        if value < minimum:

            raise ValueError(
                f"{name} must be at least {minimum}."
            )

        if maximum is not None and value > maximum:

            raise ValueError(
                f"{name} cannot exceed {maximum}."
            )

        return value

    # -------------------------------------------------
    # 3. JSON-SERIALIZABLE INSTANCE INFORMATION
    # -------------------------------------------------

    @staticmethod
    def serialize_instance(row, monthly_hours=730):

        hourly_price = float(
            row["hourly_price_usd"]
        )

        return {
            "instance_type": str(
                row["instance_type"]
            ),

            "instance_family": str(
                row["instance_family"]
            ),

            "family_code": str(
                row["family_code"]
            ),

            "vcpu": int(row["vcpu"]),

            "memory_gib": float(
                row["memory_gib"]
            ),

            "hourly_price_usd": hourly_price,

            "monthly_hours": float(monthly_hours),

            "monthly_price_usd": (
                hourly_price * monthly_hours
            ),

            "region": str(row["region"]),

            "operating_system": str(
                row["operating_system"]
            ),

            "tenancy": str(row["tenancy"]),

            "pricing_model": str(
                row["pricing_model"]
            ),

            "currency": str(row["currency"]),

            "architecture": str(
                row["architecture"]
            ),

            "is_burstable": bool(
                row["is_burstable"]
            )
        }

    # -------------------------------------------------
    # 4. RETRIEVE A SPECIFIC INSTANCE
    # -------------------------------------------------

    def get_instance(
        self,
        instance_type,
        region="ap-south-1",
        operating_system="Linux",
        tenancy="Shared",
        pricing_model="OnDemand",
        currency="USD",
        architecture="x86_64",
        monthly_hours=730
    ):

        monthly_hours = self.validate_number(
            monthly_hours,
            "Monthly hours",
            minimum=1,
            maximum=744
        )

        conditions = {
            "instance_type": instance_type,
            "region": region,
            "operating_system": operating_system,
            "tenancy": tenancy,
            "pricing_model": pricing_model,
            "currency": currency,
            "architecture": architecture
        }

        matches = self.catalog.copy()

        for column, value in conditions.items():

            matches = matches[
                matches[column].str.casefold()
                == str(value).strip().casefold()
            ]

        if matches.empty:

            raise ValueError(
                f"Instance configuration not found: "
                f"{instance_type}"
            )

        if len(matches) != 1:

            raise ValueError(
                "Ambiguous instance configuration."
            )

        return self.serialize_instance(
            matches.iloc[0],
            monthly_hours
        )

    # -------------------------------------------------
    # 5. FIND COMPATIBLE CANDIDATES
    # -------------------------------------------------

    def find_candidates(
        self,
        current_instance,
        required_vcpu,
        required_memory_gib,
        monthly_hours=730,
        allow_burstable=False,
        cheaper_only=True
    ):

        required_vcpu = self.validate_number(
            required_vcpu,
            "Required vCPU"
        )

        required_memory_gib = self.validate_number(
            required_memory_gib,
            "Required memory"
        )

        monthly_hours = self.validate_number(
            monthly_hours,
            "Monthly hours",
            minimum=1,
            maximum=744
        )

        # Revalidate current configuration against
        # the catalog rather than trusting its price.

        current = self.get_instance(
            instance_type=current_instance[
                "instance_type"
            ],

            monthly_hours=monthly_hours,

            **{
                column: current_instance[column]
                for column in
                self.COMPATIBILITY_COLUMNS
            }
        )

        candidates = self.catalog.copy()

        # Preserve deployment compatibility.

        for column in self.COMPATIBILITY_COLUMNS:

            candidates = candidates[
                candidates[column].str.casefold()
                == current[column].casefold()
            ]

        # Enforce both CPU and memory constraints.

        candidates = candidates[
            (
                candidates["vcpu"]
                >= required_vcpu
            )
            &
            (
                candidates["memory_gib"]
                >= required_memory_gib
            )
        ]

        # Burstable instances are excluded by default.

        if not allow_burstable:

            candidates = candidates[
                ~candidates["is_burstable"]
            ]

        # Exclude the current configuration.

        candidates = candidates[
            candidates["instance_type"].str.casefold()
            != current["instance_type"].casefold()
        ]

        # Optional cost-reduction constraint.

        if cheaper_only:

            candidates = candidates[
                candidates["hourly_price_usd"]
                < current["hourly_price_usd"]
            ]

        candidates = candidates.sort_values([
            "hourly_price_usd",
            "vcpu",
            "memory_gib",
            "instance_type"
        ])

        results = []

        for _, row in candidates.iterrows():

            candidate = self.serialize_instance(
                row,
                monthly_hours
            )

            comparison = self.calculate_savings(
                current,
                candidate,
                monthly_hours
            )

            candidate.update(comparison)

            results.append(candidate)

        return results

    # -------------------------------------------------
    # 6. COST AND SAVINGS CALCULATION
    # -------------------------------------------------

    def calculate_savings(
        self,
        current,
        candidate,
        monthly_hours=730
    ):

        monthly_hours = self.validate_number(
            monthly_hours,
            "Monthly hours",
            minimum=1,
            maximum=744
        )

        if (
            current["currency"]
            != candidate["currency"]
        ):

            raise ValueError(
                "Cannot compare different currencies."
            )

        current_hourly = self.validate_number(
            current["hourly_price_usd"],
            "Current hourly price",
            minimum=0.000000001
        )

        candidate_hourly = self.validate_number(
            candidate["hourly_price_usd"],
            "Candidate hourly price",
            minimum=0.000000001
        )

        current_monthly = (
            current_hourly * monthly_hours
        )

        candidate_monthly = (
            candidate_hourly * monthly_hours
        )

        monthly_savings = (
            current_monthly - candidate_monthly
        )

        savings_percentage = (
            monthly_savings
            / current_monthly
            * 100
        )

        return {
            "current_monthly_cost_usd": (
                current_monthly
            ),

            "candidate_monthly_cost_usd": (
                candidate_monthly
            ),

            "estimated_monthly_savings_usd": (
                monthly_savings
            ),

            "estimated_annual_savings_usd": (
                monthly_savings * 12
            ),

            "estimated_savings_percentage": (
                savings_percentage
            )
        }

    # -------------------------------------------------
    # 7. CATALOG SUMMARY
    # -------------------------------------------------

    def get_catalog_summary(self):

        df = self.catalog

        return {
            "total_instances": len(df),

            "regions": sorted(
                df["region"].unique().tolist()
            ),

            "architectures": sorted(
                df["architecture"].unique().tolist()
            ),

            "currencies": sorted(
                df["currency"].unique().tolist()
            ),

            "instance_families": sorted(
                df["instance_family"]
                .unique()
                .tolist()
            ),

            "burstable_instances": int(
                df["is_burstable"].sum()
            ),

            "non_burstable_instances": int(
                (~df["is_burstable"]).sum()
            ),

            "minimum_hourly_price_usd": float(
                df["hourly_price_usd"].min()
            ),

            "maximum_hourly_price_usd": float(
                df["hourly_price_usd"].max()
            ),

            "minimum_vcpu": int(
                df["vcpu"].min()
            ),

            "maximum_vcpu": int(
                df["vcpu"].max()
            ),

            "minimum_memory_gib": float(
                df["memory_gib"].min()
            ),

            "maximum_memory_gib": float(
                df["memory_gib"].max()
            ),

            "pricing_source": "local_ec2_catalog",

            "live_pricing": False
        }
