import uuid
import csv
import os

CSV_FILE = "orders.csv"

# In-memory dictionary to store real orders for the presentation
dummy_db = {
    "orders": {}
}

def load_from_csv():
    if os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode='r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                dummy_db["orders"][row["order_id"]] = row

def save_to_csv():
    with open(CSV_FILE, mode='w', newline='') as f:
        fieldnames = ["order_id", "name", "address", "phone", "size", "status"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for order in dummy_db["orders"].values():
            writer.writerow(order)

# Load existing data on startup
load_from_csv()

def create_order(name: str, address: str, phone: str, size: str) -> str:
    order_id = str(uuid.uuid4())[:8] # Short ID
    dummy_db["orders"][order_id] = {
        "order_id": order_id,
        "name": name,
        "address": address,
        "phone": phone,
        "size": size,
        "status": "PROCESSING" # PROCESSING or SHIPPED
    }
    save_to_csv()
    return order_id

def get_order(order_id: str):
    return dummy_db["orders"].get(order_id)

def update_order(order_id: str, updates: dict):
    if order_id in dummy_db["orders"]:
        dummy_db["orders"][order_id].update(updates)
        save_to_csv()
        return True
    return False

def delete_order(order_id: str):
    if order_id in dummy_db["orders"]:
        del dummy_db["orders"][order_id]
        save_to_csv()
        return True
    return False
