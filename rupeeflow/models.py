# Models and internal schema
from dataclasses import dataclass
from datetime import date
from typing import Optional

@dataclass
class Transaction:
    date: date
    raw_description: str
    amount: float
    category: Optional[str] = None
    clean_name: Optional[str] = None
    
    def __post_init__(self):
        # ensure amount is absolute value for spending, we assume these are debits
        if self.amount < 0:
            self.amount = abs(self.amount)
