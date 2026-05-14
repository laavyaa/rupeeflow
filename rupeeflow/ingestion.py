import pandas as pd
import pymupdf4llm
import re
import csv
from datetime import datetime
from rupeeflow.models import Transaction

def parse_date(date_str: str):
    # Attempt simple parsing
    try:
        # Many Indian banks use DD/MM/YYYY or DD-MM-YYYY
        return pd.to_datetime(date_str, dayfirst=True).date()
    except Exception:
        return datetime.today().date()

def ingest_csv(filepath: str) -> list[Transaction]:
    # 1. Find the actual table header. Bank CSVs often have 10-20 lines of meta-data at the top.
    header_row_index = 0
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            row_str = " ".join(row).lower()
            # Look for common header keywords
            if ("date" in row_str and 
                ("description" in row_str or "narration" in row_str or "particulars" in row_str or "remarks" in row_str)):
                header_row_index = i
                break
                
    try:
        # 2. Read with pandas, skipping the meta-data rows
        df = pd.read_csv(filepath, skiprows=header_row_index, encoding='utf-8', on_bad_lines='skip')
    except Exception as e:
        print(f"Error reading CSV: {e}")
        return []

    # Make column names lowercase for easier matching
    df.columns = [str(c).lower().strip() for c in df.columns]
    
    date_col = next((c for c in df.columns if 'date' in c), None)
    desc_col = next((c for c in df.columns if 'narration' in c or 'description' in c or 'particulars' in c or 'remarks' in c), None)
    
    # HDFC might have withdrawal/deposit columns. ICICI uses debit/credit.
    debit_col = next((c for c in df.columns if 'debit' in c or 'withdrawal' in c), None)
    amt_col = next((c for c in df.columns if 'amount' in c), None)
    
    # Prioritize debit columns for spending, fallback to general amount
    target_amt_col = debit_col if debit_col else amt_col
    
    if not (date_col and desc_col and target_amt_col):
        # Fallback if names are completely unrecognized
        if len(df.columns) >= 3:
            date_col, desc_col, target_amt_col = df.columns[0], df.columns[1], df.columns[2]
        else:
            return []
            
    transactions = []
    for _, row in df.iterrows():
        try:
            raw_amt = str(row[target_amt_col])
            if raw_amt.lower() in ['nan', 'none', '', 'null']:
                continue
                
            # Strip currency symbols and commas (e.g., 'Rs. 1,000.50' -> '1000.50')
            clean_amt = re.sub(r'[^\d.]', '', raw_amt)
            if not clean_amt:
                continue
                
            amt = float(clean_amt)
            if amt <= 0:
                continue
            
            raw_date = str(row[date_col])
            if raw_date.lower() in ['nan', 'none', '', 'null']:
                continue
                
            date_val = parse_date(raw_date)
            
            desc = str(row[desc_col])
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
