thi# Quick Start Guide

## Setup (1 minute)

```bash
# Install dependencies
pip install -r requirements.txt

# Initialize database
python init_db.py

# Start the server
python app.py
```

Server runs on: **http://localhost:5000**

---

## UI Features

Open `http://localhost:5000/` in your browser to see the interactive dashboard with 3 panels:

### Panel 1: Event Submission
- Paste JSON events
- Toggle "Simulate DB Failure" to test retry logic
- See success/duplicate/error responses

### Panel 2: Statistics & Aggregation
- Real-time stat updates
- View per-client aggregations
- Filter by client

### Panel 3: Recent Events
- List of processed events
- Filter by status (success, duplicate, failed)
- Audit trail of all processing attempts

---

## Test Scenarios

### Test 1: Normal Event Submission
```json
{
  "source": "client_A",
  "payload": {
    "metric": "value",
    "amount": "1200",
    "timestamp": "2024-01-01"
  }
}
```
→ Click "Send Event" → See "status": "stored"

### Test 2: Duplicate Detection
- Submit the same JSON twice
- First time: "status": "stored"
- Second time: "status": "duplicate" with original_status
- Check `/stats` → duplicate_events_prevented increases

### Test 3: Malformed Data
```json
{
  "source": "client_B",
  "payload": {
    "type": "temperature",
    "value": "$98.50",
    "time": "12/28/2024"
  }
}
```
→ System normalizes despite different field names and currency format
→ Check events list to see normalized data

### Test 4: Simulate Failure & Retry
- Enable "Simulate DB Failure" checkbox
- Submit an event
- Get HTTP 500 response
- Disable checkbox and resubmit same event
- System detects duplicate (safe retry)

---

## API Endpoints

### POST /ingest
Submit a single event

**Request:**
```json
{
  "source": "client_A",
  "payload": {
    "metric": "sales",
    "amount": "1200",
    "timestamp": "2024-01-01"
  }
}
```

**Response (Success):**
```json
{
  "status": "stored",
  "event_hash": "abc123def...",
  "canonical": {
    "client_id": "client_A",
    "metric": "sales",
    "amount": 1200,
    "timestamp": "2024-01-01T00:00:00Z"
  }
}
```

**Response (Duplicate):**
```json
{
  "status": "duplicate",
  "event_hash": "abc123def...",
  "message": "Event already processed",
  "original_status": "success"
}
```

### GET /aggregate
Aggregated statistics by client

**Query Parameters:**
- `client` (optional): Filter by client ID
- `start_date` (optional): Filter by start timestamp
- `end_date` (optional): Filter by end timestamp

**Response:**
```json
{
  "summary": {
    "client_A": {
      "count": 5,
      "total": 6000,
      "average": 1200,
      "min": 1000,
      "max": 1500
    }
  }
}
```

### GET /events
List processed events

**Query Parameters:**
- `status`: Filter by status (success, duplicate, failed)
- `limit`: Number of events to return (default 100)
- `offset`: Pagination offset (default 0)

**Response:**
```json
{
  "events": [
    {
      "id": 1,
      "event_hash": "abc123...",
      "client_id": "client_A",
      "metric": "sales",
      "amount": 1200,
      "timestamp": "2024-01-01T00:00:00Z",
      "status": "success",
      "created_at": "2024-12-28 10:30:45"
    }
  ],
  "count": 1
}
```

### GET /stats
System statistics

**Response:**
```json
{
  "total_events": 42,
  "total_amount": 50400,
  "unique_clients": 3,
  "duplicate_events_prevented": 8
}
```

### GET /health
Health check

**Response:**
```json
{
  "status": "healthy"
}
```

---

## Design Highlights

✅ **Idempotent:** Same event submitted twice = no double count
✅ **Resilient:** DB failures don't corrupt state; clients can retry safely
✅ **Flexible:** New client formats can be added via schema config
✅ **Auditable:** Full event log of processing attempts
✅ **Testable:** Simulate failure mode for testing retry logic

See `README.md` for detailed architecture and design rationale.
