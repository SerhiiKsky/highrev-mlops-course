"""Shared ordered feature contract from Lab 06."""

FEATURES = [
    "pages_visited", "age_first_order", "gender", "campaign",
    "ip_address_country", "browser", "os",
]
TARGET = "high_revenue"
MAX_BATCH_ROWS = 256  # POST /predict/batch
