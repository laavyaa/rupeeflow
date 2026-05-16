import asyncio
import json
import os
from typing import List, Tuple

import vertexai
from vertexai.generative_models import GenerativeModel

from rupeeflow.database import get_cached_mapping, save_mapping
from rupeeflow.models import Transaction

# Mock mode for testing without hitting Vertex API
MOCK_MODE = os.getenv("MOCK_AI", "false").lower() == "true"

STRICT_CATEGORIES = [
    "Groceries",
    "Dining",
    "Shopping",
    "Transport",
    "Entertainment",
    "Travel",
    "Health",
    "Education",
    "Fees",
    "Transfers",
    "Gifts",
    "Utilities",
    "Loans",
    "Housing",
    "Subscriptions",
    "Other",
]


def identify_csv_columns_sync(csv_snippet: str) -> dict:
    """
    Sends the CSV snippet to Vertex AI to dynamically identify the data columns.
    Extracts Date, Description, Amount, and optionally Income/Expense Type.
    """
    if MOCK_MODE:
        # Mock logic based on headers typically seen during tests
        if "Payee" in csv_snippet:
            return {
                "date_col": "Date",
                "desc_col": "Payee",
                "amount_col": "Amount",
                "type_col": "Type",
                "expense_indicator": "Expense",
            }
        elif "Narration" in csv_snippet or "Particulars" in csv_snippet:
            return {
                "date_col": "Date",
                "desc_col": "Narration" if "Narration" in csv_snippet else "Particulars",
                "amount_col": "Withdrawal" if "Withdrawal" in csv_snippet else "Debit",
                "type_col": None,
                "expense_indicator": None,
            }
        else:
            return {
                "date_col": "Date",
                "desc_col": "Description",
                "amount_col": "Amount",
                "type_col": None,
                "expense_indicator": None,
            }

    try:
        # Using gemini-2.5-flash-lite as 3.1 models give 404 permissions error in the project
        vertexai.init(project="claude-dev-workspace", location="us-central1")
        model = GenerativeModel("gemini-2.5-flash-lite")

        prompt = (
            "You are a financial data parser. I am providing you with the header and a few rows of a bank statement CSV.\n"
            "Identify the exact column names used for Date, Merchant/Description, Amount, and optionally Income/Expense Type.\n"
            "Return ONLY a valid JSON object with the following keys:\n"
            "- 'date_col': string, exact header name for the transaction date.\n"
            "- 'desc_col': string, exact header name for the merchant, description, payee, or narration.\n"
            "- 'amount_col': string, exact header name for the transaction amount or debit amount.\n"
            "- 'type_col': string or null, exact header name for transaction type (e.g., 'Type', 'Cr/Dr') if present.\n"
            "- 'expense_indicator': string or null, the exact string value in type_col that indicates an expense (e.g., 'Expense', 'Dr', 'Debit'). Return null if type_col is null.\n\n"
            f"CSV Snippet:\n{csv_snippet}\n"
        )

        response = model.generate_content(prompt)
        text = response.text.strip()

        # Strip markdown formatting if the model wraps it
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]

        return json.loads(text.strip())
    except Exception as e:
        print(f"Vertex AI Column Identification Error: {e}")
        # Fallback to general defaults
        return {
            "date_col": "Date",
            "desc_col": "Description",
            "amount_col": "Amount",
            "type_col": None,
            "expense_indicator": None,
        }


def parse_llm_response(response_text: str, total_requested: int) -> List[Tuple[str, str]]:
    """
    Parses LLM JSON response. Fallbacks to mock logic if parsing fails.
    """
    try:
        data = json.loads(response_text)
        results = []
        for item in data:
            results.append((item.get("clean_name", "Unknown"), item.get("category", "Other")))

        # ensure length matches
        while len(results) < total_requested:
            results.append(("Unknown", "Other"))
        return results[:total_requested]
    except Exception:
        # Fallback if invalid JSON returned
        return [("Unknown", "Other") for _ in range(total_requested)]


async def categorize_batch_mock(descriptions: List[str]) -> List[Tuple[str, str]]:
    results = []
    for desc in descriptions:
        desc_lower = desc.lower()
        if "zomato" in desc_lower or "swiggy" in desc_lower:
            results.append(("Food Delivery", "Food & Dining"))
        elif "amazon" in desc_lower or "flipkart" in desc_lower:
            results.append(("Shopping", "Shopping"))
        elif "uber" in desc_lower or "ola" in desc_lower:
            results.append(("Cab Ride", "Transport"))
        elif "netflix" in desc_lower or "spotify" in desc_lower:
            results.append(("Subscription", "Entertainment"))
        else:
            results.append(("General Merchant", "Miscellaneous"))

    # Simulate network delay
    await asyncio.sleep(0.5)
    return results


async def categorize_batch_vertex(descriptions: List[str]) -> List[Tuple[str, str]]:
    try:
        vertexai.init(project="claude-dev-workspace", location="us-central1")
        model = GenerativeModel("gemini-2.5-flash-lite")

        prompt = (
            "You are a financial categorizer. Given a list of raw transaction descriptions, "
            "extract the clean merchant name and a category for each.\n"
            "You MUST select the category from this EXACT list. Do not invent your own:\n"
            + str(STRICT_CATEGORIES)
            + "\n\n"
            "Respond ONLY with a valid JSON array of objects with keys 'clean_name' and 'category'.\n"
            "Descriptions:\n" + "\n".join([f"{i}. {d}" for i, d in enumerate(descriptions)])
        )

        response = await asyncio.to_thread(model.generate_content, prompt)
        text = response.text.strip()

        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]

        return parse_llm_response(text, len(descriptions))
    except Exception as e:
        print(f"Vertex AI Categorization Error: {e}")
        return [("Error processing", "Error")] * len(descriptions)


async def process_transactions(
    transactions: List[Transaction], batch_size: int = 20, progress_callback=None
):
    to_process = []

    for tx in transactions:
        cached = get_cached_mapping(tx.raw_description)
        if cached:
            tx.clean_name, tx.category = cached
        else:
            to_process.append(tx)

    # Process the ones not in cache in batches
    total_batches = (len(to_process) + batch_size - 1) // batch_size

    for i in range(0, len(to_process), batch_size):
        batch = to_process[i : i + batch_size]
        descriptions = [tx.raw_description for tx in batch]

        batch_num = i // batch_size + 1
        if progress_callback:
            progress_callback(batch_num, total_batches, len(batch))

        if MOCK_MODE:
            results = await categorize_batch_mock(descriptions)
        else:
            results = await categorize_batch_vertex(descriptions)

        for tx, (clean_name, category) in zip(batch, results):
            tx.clean_name = clean_name
            tx.category = category
            save_mapping(tx.raw_description, clean_name, category)


async def generate_actionable_insights(
    category_totals: dict, days_span: int = 30, monthly_factor: float = 1.0
) -> dict:
    """
    Generates personalized natural language tips and a savings recommendation based on average monthly category spending.
    Returns a dictionary with keys: tips_markdown, recommended_monthly_savings, savings_rationale
    """
    if not category_totals:
        return {
            "tips_markdown": "No spending data available to generate insights.",
            "recommended_monthly_savings": 0.0,
            "savings_rationale": "Insufficient data to calculate savings.",
        }

    if MOCK_MODE:
        await asyncio.sleep(1)
        return {
            "tips_markdown": (
                "### \ud83e\udd16 AI Financial Insights\n\n"
                "**1. Needs vs Wants**\n"
                "Your discretionary spending is slightly high. Reallocating some dining funds can boost your wealth.\n\n"
                "**2. Subscription Audit**\n"
                "You have multiple active subscriptions. Canceling unused ones could save you ₹1500/mo.\n\n"
                "**3. Transportation**\n"
                "Cab rides are adding up. Consider carpooling or public transit for non-urgent trips."
            ),
            "recommended_monthly_savings": 3500.0,
            "savings_rationale": "Based on optimizing discretionary spending like Dining and Subscriptions.",
        }

    try:
        vertexai.init(project="claude-dev-workspace", location="us-central1")
        model = GenerativeModel("gemini-2.5-flash-lite")

        totals_str = "\n".join([f"- {cat}: ₹{amt:,.2f}" for cat, amt in category_totals.items()])
        prompt = (
            f"You are an encouraging, supportive personal financial coach. You are auditing a dataset that spans exactly {days_span} days (approx {monthly_factor:.1f} months). "
            "I will give you a summary of their AVERAGE monthly spending by category.\n\n"
            "Task 1: Generate exactly 3 short, highly actionable financial tips in Markdown format. "
            "Focus on the balance between 'Needs' (essential living costs) and 'Wants' (discretionary spending). "
            "CRITICAL: You MUST explicitly reference the user's actual spending numbers from the summary in your tips to make them personalized. "
            "Use an encouraging tone and relevant emojis.\n"
            "Task 2: Analyze their discretionary spending and calculate a realistic, achievable target amount of money they could save per month without severely impacting their lifestyle. Do not rely on generic percentages; look at the actual numbers.\n"
            "Task 3: Provide a very brief (max 10 words) rationale explaining how you calculated the savings amount.\n\n"
            "Respond ONLY with a valid JSON object containing exactly these three keys:\n"
            "- 'tips_markdown': A string containing the markdown formatted tips.\n"
            "- 'recommended_monthly_savings': A float value representing the total target savings amount.\n"
            "- 'savings_rationale': A string containing the brief rationale.\n\n"
            f"Average Monthly Spending Summary:\n{totals_str}"
        )

        response = await asyncio.to_thread(model.generate_content, prompt)
        text = response.text.strip()

        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]

        return json.loads(text.strip())
    except Exception as e:
        print(f"Vertex AI Insights Error: {e}")
        return {
            "tips_markdown": "⚠️ Could not generate insights at this time.",
            "recommended_monthly_savings": 0.0,
            "savings_rationale": "Could not connect to AI advisor.",
        }
