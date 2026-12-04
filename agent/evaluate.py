from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
MANUAL_FILE = ROOT / "data" / "manual_review_first5.csv"
CURRENT_FILE = ROOT / "data" / "first_pass_research_v2_consolidated_100_20261202.csv"

LIST_FIELDS = {"auth_methods", "api_types"}


def normalize(value, field):
    if pd.isna(value):
        return ""

    value = str(value).strip().lower()

    if field in LIST_FIELDS:
        separator = ";" if ";" in value else ","
        parts = {
            part.strip()
            for part in value.split(separator)
            if part.strip()
        }
        return ";".join(sorted(parts))

    return " ".join(value.split())


def main():
    manual = pd.read_csv(MANUAL_FILE).fillna("")
    current = pd.read_csv(CURRENT_FILE).fillna("")

    if current["app_name"].duplicated().any():
        raise ValueError("Current dataset contains duplicate app names.")

    current_by_app = current.set_index("app_name")

    results = []

    for _, review in manual.iterrows():
        app = review["app_name"]
        field = review["field_name"]

        if app not in current_by_app.index:
            predicted = ""
            missing_app = True
        else:
            predicted = current_by_app.loc[app].get(field, "")
            missing_app = False

        expected = review["human_review_value"]
        status = review["review_status"]

        predicted_norm = normalize(predicted, field)
        expected_norm = normalize(expected, field)

        results.append({
            "app_name": app,
            "field_name": field,
            "predicted": str(predicted),
            "expected": str(expected),
            "review_status": status,
            "match": (
                not missing_app
                and predicted_norm == expected_norm
            ),
            "unresolved": status == "needs_human",
        })

    result_df = pd.DataFrame(results)

    total = len(result_df)
    matched = int(result_df["match"].sum())
    unresolved = int(result_df["unresolved"].sum())

    resolved_df = result_df[~result_df["unresolved"]]
    resolved_total = len(resolved_df)
    resolved_matched = int(resolved_df["match"].sum())

    print("===== EXTRACTOR EVALUATION =====")
    print(f"Manual review cases:          {total}")
    print(f"Prediction/review agreement:  {matched}/{total} ({matched / total:.1%})")

    print()
    print("===== RESOLVED CASES =====")
    print(f"Resolved cases:               {resolved_total}")
    if resolved_total:
        print(
            f"Resolved agreement:           "
            f"{resolved_matched}/{resolved_total} "
            f"({resolved_matched / resolved_total:.1%})"
        )

    print()
    print("===== HUMAN REVIEW REQUIRED =====")
    print(f"Unresolved cases:             {unresolved}")
    for _, row in result_df[result_df["unresolved"]].iterrows():
        print(
            f"- {row['app_name']} | {row['field_name']} "
            f"| prediction agrees: {row['match']}"
        )

    mismatches = result_df[~result_df["match"]]

    print()
    print("===== MISMATCHES =====")
    if mismatches.empty:
        print("No mismatches.")
    else:
        for _, row in mismatches.iterrows():
            print(
                f"- {row['app_name']} | {row['field_name']}\n"
                f"  Predicted: {row['predicted']}\n"
                f"  Expected:  {row['expected']}\n"
                f"  Review:    {row['review_status']}"
            )

    print()
    print(
        "NOTE: Agreement measures consistency with this manual sample. "
        "It is not a statistically representative estimate of accuracy "
        "across all 100 apps."
    )


if __name__ == "__main__":
    main()
