from pymongo import MongoClient
from config import MONGO_URI

client = MongoClient(MONGO_URI)
db = client["log_system"]

logs_collection = db["logs"]
anomalies_collection = db["anomalies"]

users_collection = db["users"]
users_collection.create_index("username", unique=True)

api_keys_collection = db["api_keys"]
api_keys_collection.create_index("key_hash")

chat_history_collection = db["chat_history"]
source_thresholds_collection = db["source_thresholds"]
incidents_collection = db["incidents"]
