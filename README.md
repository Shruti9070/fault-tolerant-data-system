
# Fault-Tolerant Data Processing System

A resilient event ingestion and processing service designed to handle unreliable, schema-inconsistent data from multiple clients while maintaining data integrity through deduplication and safe error handling.

## Architecture Overview

The system is built with clean separation of concerns across four main layers:

```
┌─────────────────────────────────────────────────────────────┐
│                    Frontend (HTML/JS)                       │
│              Event Submission & Visualization               │
└─────────────────┬───────────────────────────────────────────┘
                  │ HTTP
┌─────────────────▼───────────────────────────────────────────┐
│                  REST API Layer (Flask)                     │
│  /ingest    /aggregate    /events    /stats    /health      │
└──────────────────┬──────────────────────────────────────────┘
                   │
┌──────────────────▼──────────────────────────────────────────┐
│            Processing Pipeline                             │
│  1. Normalization Layer (EventNormalizer class)            │
│  2. Deduplication Logic (Event Hash + DB UNIQUE)           │
│  3. Transactional Insert (Atomic DB write)                 │
│  4. Aggregation & Query Logic                              │
└──────────────────┬──────────────────────────────────────────┘
                   │
┌──────────────────▼──────────────────────────────────────────┐
│            Data Layer (SQLite)                             │
│  - events table (canonical normalized events)              │
│  - event_logs table (audit trail of attempts)              │
└──────────────────────────────────────────────────────────────┘
```

---

## System Design Decisions

### 1. **Normalization Layer** (EventNormalizer Class)

**Problem:** Clients send data in inconsistent formats with varying field names, types, and completeness.

**Solution:** Dedicated `EventNormalizer` class with configurable schema mapping.

**Design Decisions:**

- **Extensibility:** `CLIENT_SCHEMAS` dict maps client IDs to field mappings. New clients can be added without code changes.
- **Graceful Degradation:** Malformed fields become `null` rather than rejecting the entire event. This prevents a single bad field from losing valid data.
- **Type Normalization:**
  - **Amount:** Handles strings with currency symbols (`$5,234.50`), integers, and floats. Converts to integer.
  - **Timestamp:** Supports multiple formats (`YYYY-MM-DD`, `YYYY/MM/DD`, `DD/MM/YYYY`, ISO 8601). Normalizes to `YYYY-MM-DDTHH:MM:SSZ` for consistency.
  - **Client ID & Metric:** Passed through as-is (strings).

**Trade-offs:**
- ✅ **Pro:** Tolerant of variations, future-proof
- ⚠️ **Con:** Silent failures (malformed data becomes null). Could add validation levels if needed.

---

### 2. **Deduplication & Idempotency**

**Problem:** Clients may resend events. No guaranteed unique event IDs or reliable timestamps.

**Solution:** Content-based hashing with UNIQUE constraint.

**Implementation:**

```python
hash_source = {
    "client_id": client_id,
    "metric": metric,
    "amount": amount,
    "timestamp": timestamp
}
event_hash = hashlib.sha256(json.dumps(hash_source).hexdigest()
```

**Why this approach:**

1. **Deterministic:** Same input always produces same hash (enables retry idempotency).
2. **Collision-resistant:** SHA-256 has negligible collision probability for realistic event volumes.
3. **Stable fields:** Hash includes normalized fields (not raw input), so client formatting variations don't create duplicates.
4. **Database constraint:** UNIQUE constraint on `event_hash` ensures duplicate inserts are automatically rejected by SQLite.

**Retry Scenario:**
```
Request 1: Client sends {client_A, metric=value, amount=1200, ts=2024-01-01}
           → Hash: abc123def...
           → DB: INSERT successful, status="success"

Retry (after failure): Same payload
           → Hash: abc123def... (same as before)
           → DB: UNIQUE constraint violation
           → Response: "duplicate", original_status="success"

Client is safe: No double-counting, consistent response.
```

**Limitations:**
- If client resends with **slightly different data** (e.g., typo corrected), it's treated as a new event. This is acceptable—the system deduplicates exact retries, not semantic variations.
- **Hash collision** at extreme scale (billions of events) is theoretically possible but practically negligible.

---

### 3. **Partial Failure Handling**

**Problem:** Database write can fail mid-request. Client retries. System must not double-count or lose data.

**Design - Transactional Approach:**

```python
# STEP 1: Normalize in memory (no DB dependency)
canonical, event_hash, errors = EventNormalizer.normalize(raw_data)

# STEP 2: Check if duplicate (before insert attempt)
existing = cur.execute("SELECT id FROM events WHERE event_hash = ?")
if existing:
    return "duplicate"  # Safe to return early

# STEP 3: Atomic insert
con = sqlite3.connect()
cur.execute("INSERT INTO events(...) VALUES (...)")
con.commit()  # All-or-nothing
```

**Failure Scenarios:**

| Scenario | Behavior | Safety |
|----------|----------|--------|
| **DB unavailable** | Exception caught, returns HTTP 500 | Client retries; hash still valid |
| **Network timeout** | Client retries with same hash | Duplicate detected, safe response |
| **Simulated failure** | Triggered with `?simulate_failure=true` for testing | Returns 500, allows testing retry logic |
| **Partial write** | SQLite transactions prevent this (ACID guarantee) | Rollback if commit fails |

**Why SQLite works here:**
- SQLite provides ACID transactions in single-process mode.
- For a single-node system, this is sufficient.
- No need for distributed consensus.

---

### 4. **Event Tracking & Auditability**

Two tables maintain system integrity:

**`events` table:**
- Stores normalized, canonical events
- `event_hash`: UNIQUE constraint prevents duplicates
- `status`: "success" or "failed" (extensible)
- `raw_data`: Original client payload (for debugging)
- `created_at`, `processed_at`: Timing information

**`event_logs` table:**
- Audit trail of all processing attempts
- Tracks: which hash, attempt number, outcome, error message
- Useful for:
  - Debugging: See why an event failed
  - Analytics: Understand retry patterns
  - Compliance: Full event history

---

### 5. **Aggregation & Query Layer**

**Design:**

```python
SELECT client_id, COUNT(*), SUM(amount), AVG(amount), MIN(amount), MAX(amount)
FROM events
WHERE status = 'success'
GROUP BY client_id
```

**Features:**

- **Filtering:** By client ID, timestamp range (for future extensibility)
- **Metrics:** Count, Sum, Average, Min, Max
- **Consistency:** Only includes `status='success'` events (excludes failed/pending)
- **Extensibility:** Query is built dynamically; new filters can be added easily

**Trade-offs:**
-  Simple, correct, no eventual consistency issues
-  Not pre-computed (slower at scale). At 10k+ events/sec, materialized views would help.

---

### 6. **Frontend Features**

**Manual Event Submission:**
- JSON textarea with template selection
- Visual feedback for success/duplicate/error

**Simulate Failure Mode:**
- Checkbox toggles `?simulate_failure=true` parameter
- Backend returns 500 error
- Tests client retry logic and system's duplicate detection

**Dashboards:**

1. **Statistics Panel:**
   - Total events, total amount, unique clients
   - Duplicate events prevented (proof of deduplication)
   - Aggregation by client with filters

2. **Recent Events Panel:**
   - List of processed events with status badges
   - Filter by status, limit results
   - Shows client, metric, amount, timestamp

3. **Event Submission Panel:**
   - Raw JSON editor
   - Failure simulation checkbox
   - Response visibility

---

## Assumptions Made

1. **Single-node deployment:** SQLite is appropriate. No clustering, no distributed consensus needed.
2. **No authentication/authorization:** All endpoints are public (suitable for internal service).
3. **Client retry responsibility:** Clients are expected to implement exponential backoff and retry logic.
4. **Timestamps not fully reliable:** System uses content hash, not timestamps, for deduplication.
5. **Data is eventually correct:** While individual fields may be malformed, the general shape is always JSON with `source` and `payload`.
6. **Event volumes < 100k/day:** Suitable for SQLite. Beyond that, would need Postgres + materialized views.
7. **No data retention policy:** Events are persisted indefinitely (could add TTL pruning if needed).

---

## How Does Your System Prevent Double Counting?

### Multi-layer Deduplication:

**Layer 1: Content Hash**
- Event hash computed from normalized canonical fields (client_id, metric, amount, timestamp)
- Deterministic: same data → same hash
- Enables idempotent retries

**Layer 2: Database UNIQUE Constraint**
```sql
CREATE TABLE events (
    event_hash TEXT UNIQUE NOT NULL,
    ...
)
```
- SQLite enforces uniqueness at insert time
- Retry of same event hits constraint, returns `sqlite3.IntegrityError`
- System responds gracefully: "duplicate"

**Layer 3: Pre-insert Check**
```python
cur.execute("SELECT id FROM events WHERE event_hash = ?", (event_hash,))
if existing:
    return "duplicate"
```
- Before attempting insert, check if hash exists
- Avoids unnecessary exception handling
- Logs attempt for audit trail

**Layer 4: Event Logs Audit**
- Every processing attempt is logged (attempt #, status, timestamp)
- Enables forensic analysis: "Why was this event retried N times?"
- Proof that duplicates were detected and skipped

### Why This Works:

```
Client Sends: {client: A, metric: sales, amount: 1000, ts: 2024-01-01}
              ↓
Hash = SHA256({client_A, sales, 1000, 2024-01-01T...})
              = "abc123def..."
              ↓
First Insert:  INSERT INTO events (event_hash, ...) VALUES ("abc123def...", ...)
               ✓ Success
              ↓
Retry (network failure):  INSERT INTO events (event_hash, ...) VALUES ("abc123def...", ...)
                          ✗ UNIQUE constraint violation
                          → System returns "duplicate", HTTP 200
                          → No second INSERT succeeds
```

**Proof:** `/stats` endpoint returns `duplicate_events_prevented` count. Test by:
1. Submitting an event
2. Submitting the same event again
3. Verify counter increments without double-counting amount

---

## What Happens If the Database Fails Mid-Request?

### Scenario: DB crashes during INSERT

```python
try:
    con = sqlite3.connect("data.db")
    cur.execute("INSERT INTO events(...) VALUES (...)")
    con.commit()  # ← DB crashes here
except Exception as e:
    # con.rollback() automatic on exception
    return HTTP 500
finally:
    con.close()
```

### System Behavior:

| Phase | State | Recovery |
|-------|-------|----------|
| **Normalization** | Event in memory, not persisted | Safe: normalization is pure function, no DB dependency |
| **Duplicate Check** | Checked, confirmed new event | Safe: DB is being read |
| **Insert Attempt** | Partial write or connection drop | SQLite transaction guarantee: either fully written or rolled back |
| **Commit Fails** | Exception caught in try/except | Return HTTP 500 to client |
| **Client Receives** | Error response (500) | Client retries with same payload |
| **Retry Processing** | Hash is recalculated (same value) | Duplicate check either finds it (if partial write succeeded) or retries insert |

### Key Properties:

✅ **No Data Loss:** If commit succeeded (even partially), SQLite's WAL ensures it's recoverable. If commit failed, nothing was written.

 **No Double Counting:** Hash prevents duplicate inserts. Even if DB crashed mid-commit, the transaction is atomic—either fully in or fully out.

 **Client Safety:** Receiving a 500 error is expected; client retries. On retry, system responds with "duplicate" (if it was inserted) or retries the insert (if it wasn't).

 **Consistent State:** Never intermediate states like "half-processed event" visible to queries.

### Test This:

1. Submit an event
2. Check `/stats` - count increases
3. Stop Flask app (simulates DB failure)
4. Retry the exact same event
5. Restart app
6. Check `/stats` - count does NOT double

---

## What Would Break First at Scale?

### Bottleneck Analysis (estimated thresholds):

**1. SQLite Write Contention** (First to break ~1k events/sec)
- SQLite uses file-level locking for writes
- Only one writer at a time
- At >1000 events/sec, writers queue up, latency spikes
- **Fix:** Migrate to PostgreSQL with WAL mode

**2. Hash Collision Risk** (Negligible until ~10^18 events)
- SHA-256 has 256-bit output space
- Birthday paradox: collision probability ~50% at 2^128 events (~3.4×10^38)
- For realistic volumes (<1B events), this is not a concern
- **If needed:** Use event ID from client + timestamp instead of content hash

**3. Aggregation Query Performance** (Noticeable at >10M events)
- Current aggregation scans entire events table
- GROUP BY becomes slow without indices
- **Fix:** Add `CREATE INDEX ON events(client_id)`, materialized views, or pre-computed aggregates

**4. Memory Usage** (Not a concern for typical workloads)
- SQLite in-memory overhead is minimal
- Each event row ~500 bytes
- 1M events ~500 MB
- At 10k events/day, reaches 1M in ~273 days

**5. Event Log Table Growth** (At scale)
- Audit trail logs every attempt
- High-retry scenarios explode log size
- **Fix:** Archive old logs, implement retention policy

### Scaling Path:

```
< 1000 events/sec
      ↓ (SQLite bottleneck)
PostgreSQL + indexes
      ↓ (Aggregation slowness)
Materialized views + replication
      ↓ (Distributed deduplication)
Kafka + micro-services with distributed tracing
```

---

## Running the System

### Prerequisites:
```bash
pip install flask
```

### Initialize Database:
```bash
python init_db.py
```

### Start Server:
```bash
python app.py
```

Server runs on `http://localhost:5000`

### Test Event Submission:
```bash
curl -X POST http://localhost:5000/ingest \
  -H "Content-Type: application/json" \
  -d '{"source":"client_A","payload":{"metric":"sales","amount":"1200","timestamp":"2024-01-01"}}'
```

### View Statistics:
```bash
curl http://localhost:5000/stats
```

### View Aggregation:
```bash
curl http://localhost:5000/aggregate
```

### Simulate Failure Test:
```bash
curl -X POST "http://localhost:5000/ingest?simulate_failure=true" \
  -H "Content-Type: application/json" \
  -d '{"source":"client_A","payload":{"metric":"test","amount":"100","timestamp":"2024-01-01"}}'
```

---

## Files Overview

- **`app.py`** - Flask API with normalization, deduplication, and aggregation logic
- **`init_db.py`** - Database schema initialization with indices
- **`index.html`** - Interactive frontend with event submission, statistics, and visualization
- **`README.md`** - This document

---

## Summary

This system prioritizes **correctness and clarity** over raw performance:

**Idempotent:** Retries are safe via content hashing and database constraints
 **Resilient:** Partial failures don't corrupt state; clients can safely retry
**Extensible:** New clients and field mappings require only schema changes
**Auditable:** Full event logs track processing history
**Testable:** "Simulate failure" mode lets you verify retry logic

The architecture cleanly separates concerns (normalization, deduplication, aggregation) making it easy to reason about and modify. For a single-node system handling <10k events/day, this design is production-ready. Beyond that, the identified bottlenecks guide the scaling strategy.
