import os
import json
import asyncio
from typing import List, Tuple
from rupeeflow.models import Transaction
from rupeeflow.database import get_cached_mapping, save_mapping
from google.cloud import aiplatform
from vertexai.language_models import TextGenerationModel

# Mock mode for testing without hitting Vertex API
MOCK_MODE = os.getenv("MOCK_AI", "true").lower() == "true"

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
    # In a real environment, initialize with project, location. 
    # aiplatform.init(...)
    try:
        model = TextGenerationModel.from_pretrained("text-bison")
        
        prompt = (
            "You are a financial categorizer. Given a list of raw transaction descriptions, "
            "extract the clean merchant name and a category for each.\n"
            "Respond ONLY with a valid JSON array of objects with keys 'clean_name' and 'category'.\n"
            "Descriptions:\n" + 
            "\n".join([f"{i}. {d}" for i, d in enumerate(descriptions)])
        )
        
        # To avoid blocking event loop, in an async env you might run this in an executor, 
        # but for simplicity we call it here (TextGenerationModel is synchronous)
        response = await asyncio.to_thread(model.predict, prompt, temperature=0.1, max_output_tokens=1024)
        return parse_llm_response(response.text, len(descriptions))
    except Exception as e:
        print(f"Vertex AI Error: {e}")
        return [("Error processing", "Error")] * len(descriptions)

async def process_transactions(transactions: List[Transaction], batch_size: int = 20):
    to_process = []
    
    for tx in transactions:
        cached = get_cached_mapping(tx.raw_description)
        if cached:
            tx.clean_name, tx.category = cached
        else:
            to_process.append(tx)
            
    # Process the ones not in cache in batches
    for i in range(0, len(to_process), batch_size):
        batch = to_process[i:i + batch_size]
        descriptions = [tx.raw_description for tx in batch]
        
        if MOCK_MODE:
            results = await categorize_batch_mock(descriptions)
        else:
            results = await categorize_batch_vertex(descriptions)
            
        for tx, (clean_name, category) in zip(batch, results):
            tx.clean_name = clean_name
            tx.category = category
            save_mapping(tx.raw_description, clean_name, category)
