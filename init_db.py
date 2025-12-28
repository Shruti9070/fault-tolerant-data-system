
import sqlite3
import os

# Remove old database if exists for fresh start
if os.path.exists("data.db"):
    os.remove("data.db")

con = sqlite3.connect("data.db")
cur = con.cursor()

# Main events table - normalized canonical format
cur.execute("""
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_hash TEXT UNIQUE NOT NULL,
    client_id TEXT NOT NULL,
    metric TEXT,
    amount INTEGER,
    timestamp TEXT,
    status TEXT DEFAULT 'success',
    raw_data TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP
)
""")

# Event logs table - for tracking processing attempts
cur.execute("""
CREATE TABLE IF NOT EXISTS event_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_hash TEXT NOT NULL,
    attempt_number INTEGER,
    status TEXT,
    error_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(event_hash) REFERENCES events(event_hash)
)
""")

# Indices for performance
cur.execute("CREATE INDEX IF NOT EXISTS idx_client ON events(client_id)")
cur.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON events(timestamp)")
cur.execute("CREATE INDEX IF NOT EXISTS idx_status ON events(status)")
cur.execute("CREATE INDEX IF NOT EXISTS idx_hash ON events(event_hash)")

con.commit()
con.close()
print("DB initialized successfully")
