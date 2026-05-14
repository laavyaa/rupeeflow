import pandas as pd
import pymupdf4llm
import re
import csv
import json
from datetime import datetime
from rupeeflow.models import Transaction
from rupeeflow.database import get_header_mapping, save_header_mapping
from rupeeflow.ai_worker import identify_csv_columns_sync

def parse_date(date_str: str):
    # Attempt simple parsing
    try:
        # Many Indian banks use DD/MM/YYYY or DD-MM-YYYY
        return pd.to_datetime(date_str, dayfirst=True).date()
    except Exception:
        return datetime.today().date()

def ingest_csv(filepath: str) -> list[Transaction]:
    header_row_index = 0
    header_string = ""
    lines = []
    
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()
        
    for i, line in enumerate(lines[:30]):
        row_str = line.lower()
        # Look for typical CSV header keywords in any configuration
        if any(x in row_str for x in ['date', 'payee', 'amount', 'withdrawal', 'debit', 'description', 'narration', 'particulars']):
            parts = line.split(',')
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
        snippet = "".join(lines[header_row_index:header_row_index+10])
        # Call Vertex AI (or mock fallback) to dynamically identify columns
        mapping = identify_csv_columns_sync(snippet)
        save_header_mapping(header_string, json.dumps(mapping))
        
    try:
        df = pd.read_csv(filepath, skiprows=header_row_index, encoding='utf-8', on_bad_lines='skip')
    except Exception as e:
        print(f"Error reading CSV: {e}")
        return []

    date_col = mapping.get('date_col')
    desc_col = mapping.get('desc_col')
    amt_col = mapping.get('amount_col')
    type_col = mapping.get('type_col')
    expense_indicator = mapping.get('expense_indicator')
    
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
                    
            raw_amt = str(row.get(amt_col_real, ''))
            if raw_amt.lower() in ['nan', 'none', '', 'null']:
                continue
                
            # Strip currency symbols and commas (e.g., 'Rs. 1,000.50' -> '1000.50')
            clean_amt = re.sub(r'[^\d.]', '', raw_amt)
            if not clean_amt:
                continue
                
            amt = float(clean_amt)
            if amt <= 0:
                continue
            
            raw_date = str(row.get(date_col_real, ''))
            if raw_date.lower() in ['nan', 'none', '', 'null']:
                continue
                
            date_val = parse_date(raw_date)
            
            desc = str(row.get(desc_col_real, 'Unknown'))
            if desc.lower() in ['nan', 'none', '', 'null']:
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
        
    transactions = []
    date_pattern = re.compile(r'\d{2}[/-]\d{2}[/-]\d{2,4}')
    
    # We will try to find the amount in the 2nd to last or 3rd to last column to avoid balance,
    # or better, just find the largest number that isn't the balance if we can't guess.
    # Actually, a common pattern is [Date, Desc, ..., Debit, Credit, Balance]
    
    for line in md_text.split('\n'):
        if '|' in line and '---' not in line:
            parts = [p.strip() for p in line.split('|') if p.strip()]
            if not parts:
                continue
            
            date_part = None
            date_idx = -1
            for i, p in enumerate(parts):
                if date_pattern.search(p):
                    date_part = date_pattern.search(p).group(0)
                    date_idx = i
                    break
            
            if date_part:
                amt_val = None
                # Check parts after date for amounts. Usually Debit is before Credit and Balance.
                # Let's collect all valid floats after the description.
                floats = []
                for p in parts[date_idx + 1:]:
                    clean_p = p.replace(',', '').strip()
                    try:
                        if clean_p:
                            floats.append(float(clean_p))
                    except ValueError:
                        continue
                
                # If we have at least one float, it's usually [Debit/Credit, Balance] or [Debit, Credit, Balance]
                if floats:
                    # Pick the first non-zero float. It's likely the transaction amount.
                    for f in floats:
                        if f > 0:
                            amt_val = f
                            break
                
                if amt_val:
                    desc = "Unknown"
                    if len(parts) > date_idx + 1:
                        # Find the first non-numeric string after date to be the description
                        for p in parts[date_idx + 1:]:
                            if not p.replace(',', '').replace('.', '').isdigit():
                                desc = p
                                break
                    
                    transactions.append(Transaction(
                        date=parse_date(date_part),
                        raw_description=desc,
                        amount=amt_val
                    ))

    return transactions

def ingest_file(filepath: str) -> list[Transaction]:
    if filepath.lower().endswith('.csv'):
        return ingest_csv(filepath)
    elif filepath.lower().endswith('.pdf'):
        return ingest_pdf(filepath)
    return []
