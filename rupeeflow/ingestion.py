import json
import os
import re
from datetime import datetime

import pandas as pd
import pymupdf4llm

from rupeeflow.ai_worker import identify_csv_columns_sync
from rupeeflow.database import get_header_mapping, save_header_mapping
from rupeeflow.models import Transaction


def parse_date(date_str: str):
    # Try strict ISO parsing first to handle LLM outputs
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        pass

    # Attempt simple parsing for raw CSVs
    try:
        # Many Indian banks use DD/MM/YYYY or DD-MM-YYYY
        return pd.to_datetime(date_str, dayfirst=True).date()
    except Exception:
        return datetime.today().date()


def ingest_csv(filepath: str) -> list[Transaction]:
    header_row_index = 0
    header_string = ""
    lines = []

    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    for i, line in enumerate(lines[:30]):
        row_str = line.lower()
        # Look for typical CSV header keywords in any configuration
        if any(
            x in row_str
            for x in [
                "date",
                "payee",
                "amount",
                "withdrawal",
                "debit",
                "description",
                "narration",
                "particulars",
            ]
        ):
            parts = line.split(",")
            if len(parts) >= 3:
                header_row_index = i
                header_string = line.strip()
                break

    if not header_string:
        print("Could not detect header row.")
        return []

    # Check if we have seen this CSV layout before
    mapping_json = get_header_mapping(header_string)
    if mapping_json:
        mapping = json.loads(mapping_json)
    else:
        # Build snippet of header + ~10 rows
        snippet = "".join(lines[header_row_index : header_row_index + 10])
        # Call Vertex AI (or mock fallback) to dynamically identify columns
        mapping = identify_csv_columns_sync(snippet)
        save_header_mapping(header_string, json.dumps(mapping))

    try:
        df = pd.read_csv(filepath, skiprows=header_row_index, encoding="utf-8", on_bad_lines="skip")
    except Exception as e:
        print(f"Error reading CSV: {e}")
        return []

    date_col = mapping.get("date_col")
    desc_col = mapping.get("desc_col")
    amt_col = mapping.get("amount_col")
    type_col = mapping.get("type_col")
    expense_indicator = mapping.get("expense_indicator")

    if not date_col or not desc_col or not amt_col:
        print(f"Invalid mapping from LLM: {mapping}")
        return []

    # Check if columns actually exist in the dataframe (case-insensitive fallback)
    col_map = {str(c).strip().lower(): str(c) for c in df.columns}

    date_col_real = col_map.get(str(date_col).lower())
    desc_col_real = col_map.get(str(desc_col).lower())
    amt_col_real = col_map.get(str(amt_col).lower())
    type_col_real = col_map.get(str(type_col).lower()) if type_col else None

    if not (date_col_real and desc_col_real and amt_col_real):
        print("Mapped columns not found in dataframe!")
        return []

    transactions = []
    for _, row in df.iterrows():
        try:
            # Filter Income / Salary if type column is defined
            if type_col_real and expense_indicator and pd.notna(row.get(type_col_real)):
                val = str(row[type_col_real]).strip().lower()
                if val != expense_indicator.strip().lower():
                    continue

            raw_amt = str(row.get(amt_col_real, ""))
            if raw_amt.lower() in ["nan", "none", "", "null"]:
                continue

            # Strip currency symbols and commas (e.g., 'Rs. 1,000.50' -> '1000.50')
            clean_amt = re.sub(r"[^\d.]", "", raw_amt)
            if not clean_amt:
                continue

            amt = float(clean_amt)
            if amt <= 0:
                continue

            raw_date = str(row.get(date_col_real, ""))
            if raw_date.lower() in ["nan", "none", "", "null"]:
                continue

            date_val = parse_date(raw_date)

            desc = str(row.get(desc_col_real, "Unknown"))
            if desc.lower() in ["nan", "none", "", "null"]:
                desc = "Unknown"

            transactions.append(Transaction(date=date_val, raw_description=desc, amount=amt))
        except (ValueError, TypeError):
            continue

    return transactions


def ingest_pdf(filepath: str) -> list[Transaction]:
    try:
        md_text = pymupdf4llm.to_markdown(filepath)
    except Exception as e:
        print(f"Error parsing PDF: {e}")
        return []

    # Check for MOCK_AI fallback or regex fallback
    MOCK_MODE = os.getenv("MOCK_AI", "false").lower() == "true"

    if not MOCK_MODE:
        import vertexai
        from vertexai.generative_models import GenerativeModel

        try:
            vertexai.init(project="claude-dev-workspace", location="us-central1")
            model = GenerativeModel("gemini-2.5-flash-lite")

            transactions = []

            prompt = (
                "You are a financial data parser extracting data from an OCR'd bank statement.\n"
                "Extract ONLY outgoing expenditure transactions (withdrawals) from the entire document below.\n"
                "IGNORE running balances, deposits, and incoming transfers completely.\n"
                "Return a JSON array of objects with keys: 'date' (YYYY-MM-DD), 'desc' (clean description), and 'amount' (float).\n\n"
                "--- FULL DOCUMENT ---\n"
                f"{md_text}\n"
            )

            response = model.generate_content(prompt)
            text = response.text.strip()

            if text.startswith("```json"):
                text = text[7:]
            if text.startswith("```"):
                text = text[3:]
            if text.endswith("```"):
                text = text[:-3]

            try:
                data = json.loads(text.strip())
                for item in data:
                    d = parse_date(item.get("date", ""))
                    a = float(item.get("amount", 0))
                    desc = item.get("desc", "Unknown")
                    if d and a > 0:
                        transactions.append(Transaction(date=d, raw_description=desc, amount=a))
            except Exception as parse_err:
                print(f"JSON Parse error: {parse_err}")

            if transactions:
                return transactions

        except Exception as e:
            print(f"Vertex AI PDF parsing failed: {e}. Falling back to Regex.")

    # FALLBACK REGEX PARSER (If Mock Mode or AI Fails)
    transactions = []
    md_text = md_text.replace("<br>", "\n")
    lines = md_text.split("\n")

    date_pattern = re.compile(
        r"(\d{2}[/-]\d{2}[/-]\d{2,4}|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s\d{2},\s\d{4})"
    )

    for line in lines:
        line = line.replace("|", " ").strip()
        if not line:
            continue
        date_match = date_pattern.search(line)
        if not date_match:
            continue

        date_str = date_match.group(1)
        rest_of_line = line[date_match.end() :].strip()
        clean_rest = re.sub(r"[^\w\s.,-]", "", rest_of_line)
        parts = clean_rest.split()

        desc_parts = []
        floats = []
        for p in parts:
            p_clean = p.replace(",", "")
            try:
                val = float(p_clean)
                floats.append(val)
            except ValueError:
                if not floats:
                    desc_parts.append(p)

        if floats:
            amount = next((f for f in floats if f > 0), None)
            if amount:
                desc = " ".join(desc_parts) if desc_parts else "Unknown"
                parsed_d = parse_date(date_str)
                if parsed_d:
                    transactions.append(
                        Transaction(date=parsed_d, raw_description=desc, amount=amount)
                    )

    return transactions


def ingest_file(filepath: str) -> list[Transaction]:
    if filepath.lower().endswith(".csv"):
        return ingest_csv(filepath)
    elif filepath.lower().endswith(".pdf"):
        return ingest_pdf(filepath)
    return []
