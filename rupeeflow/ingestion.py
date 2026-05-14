import pandas as pd
import pymupdf4llm
import re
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
    # We will assume some common columns or do basic heuristics
    df = pd.read_csv(filepath)
    # Make column names lowercase for easier matching
    df.columns = [str(c).lower().strip() for c in df.columns]
    
    date_col = next((c for c in df.columns if 'date' in c), None)
    desc_col = next((c for c in df.columns if 'narration' in c or 'description' in c or 'particulars' in c), None)
    # HDFC might have withdrawal/deposit columns
    amt_col = next((c for c in df.columns if 'amount' in c or 'withdrawal' in c or 'debit' in c), None)
    
    if not (date_col and desc_col and amt_col):
        # Fallback if names are weird
        if len(df.columns) >= 3:
            date_col, desc_col, amt_col = df.columns[0], df.columns[1], df.columns[2]
            
    transactions = []
    for _, row in df.iterrows():
        try:
            amt = float(str(row[amt_col]).replace(',', ''))
            if pd.isna(amt) or amt == 0:
                continue
            
            date_val = parse_date(str(row[date_col]))
            desc = str(row[desc_col])
            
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
