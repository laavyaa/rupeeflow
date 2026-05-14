import math
from typing import List, Dict, Any
from rupeeflow.models import Transaction

def calculate_spare_change(amount: float, round_to: int = 50) -> float:
    # Example: amt = 120, round_to = 50 -> nearest multiple of 50 upwards is 150. Spare = 30.
    if amount <= 0:
        return 0.0
    
    rounded = math.ceil(amount / round_to) * round_to
    # If it's already a multiple, no spare change
    if rounded == amount:
        return 0.0
        
    return rounded - amount

def analyze_transactions(transactions: List[Transaction]) -> Dict[str, Any]:
    total_spare_change_10 = 0.0
    total_spare_change_50 = 0.0
    
    merchant_counts = {}
    subscriptions = []
    
    category_spending = {}

    for tx in transactions:
        total_spare_change_10 += calculate_spare_change(tx.amount, 10)
        total_spare_change_50 += calculate_spare_change(tx.amount, 50)
        
        name = tx.clean_name or "Unknown"
        cat = tx.category or "Other"
        
        # Frequency Trap
        merchant_counts[name] = merchant_counts.get(name, 0) + 1
        
        # Category spending
        category_spending[cat] = category_spending.get(cat, 0.0) + tx.amount
        
        # Simple subscription logic: anything matching common subscription names
        if "subscription" in cat.lower() or name.lower() in ["netflix", "spotify", "amazon prime"]:
            if name not in [s['name'] for s in subscriptions]:
                subscriptions.append({"name": name, "amount": tx.amount})
                
    frequency_traps = {k: v for k, v in merchant_counts.items() if v > 5} # More than 5 is a trap for demo
    
    return {
        "spare_change_10": total_spare_change_10,
        "spare_change_50": total_spare_change_50,
        "frequency_traps": frequency_traps,
        "subscriptions": subscriptions,
        "category_spending": category_spending
    }

def project_wealth(monthly_investment: float, years: int = 10, cagr: float = 0.12) -> List[float]:
    """
    Project future wealth assuming monthly SIP compounding monthly at given CAGR.
    Returns a list of values year by year.
    """
    values = []
    current_val = 0.0
    monthly_rate = (1 + cagr) ** (1/12) - 1
    
    for year in range(1, years + 1):
        for _ in range(12):
            current_val = current_val * (1 + monthly_rate) + monthly_investment
        values.append(current_val)
        
    return values
