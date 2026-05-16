from typing import Any, Dict, List

from rupeeflow.models import Transaction


def analyze_transactions(transactions: List[Transaction]) -> Dict[str, Any]:
    category_spending = {}

    for tx in transactions:
        cat = tx.category or "Other"

        # Category spending
        category_spending[cat] = category_spending.get(cat, 0.0) + tx.amount

    return {
        "category_spending": category_spending,
    }


def project_wealth(monthly_investment: float, years: int = 10, cagr: float = 0.12) -> List[float]:
    """
    Project future wealth assuming monthly SIP compounding monthly at given CAGR.
    Returns a list of values year by year.
    """
    values = []
    current_val = 0.0
    monthly_rate = (1 + cagr) ** (1 / 12) - 1

    for year in range(1, years + 1):
        for _ in range(12):
            current_val = current_val * (1 + monthly_rate) + monthly_investment
        values.append(current_val)

    return values
