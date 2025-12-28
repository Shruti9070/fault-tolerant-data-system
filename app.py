
from flask import Flask, request, jsonify, send_file
import sqlite3
import hashlib
import datetime
import json
import logging
import os
from contextlib import contextmanager

app = Flask(__name__, static_folder='.', static_url_path='')
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================================================
# NORMALIZATION LAYER - Configurable schema mapping
# ============================================================================
class EventNormalizer:
    """
    Configurable normalizer that maps client-specific field names to canonical format.
    Tolerates missing/malformed data without rejecting entire events.
    """
    
    # Client-specific field mappings (extensible)
    CLIENT_SCHEMAS = {
        "client_A": {"source": "source", "metric_field": "metric", "amount_field": "amount", "timestamp_field": "timestamp"},
        "client_B": {"source": "source", "metric_field": "type", "amount_field": "value", "timestamp_field": "time"},
        "default": {"source": "source", "metric_field": "metric", "amount_field": "amount", "timestamp_field": "timestamp"}
    }
    
    @staticmethod
    def get_schema(client_id):
        return EventNormalizer.CLIENT_SCHEMAS.get(client_id, EventNormalizer.CLIENT_SCHEMAS["default"])
    
    @staticmethod
    def normalize_amount(value):
        """Convert amount to integer, handling strings and various formats"""
        if value is None:
            return None
        try:
            if isinstance(value, str):
                # Handle strings with currency symbols or commas
                cleaned = value.replace('$', '').replace(',', '').strip()
                return int(float(cleaned))
            return int(value)
        except (ValueError, TypeError):
            logger.warning(f"Could not normalize amount: {value}")
            return None
    
    @staticmethod
    def normalize_timestamp(value):
        """Convert timestamp to ISO 8601 format (YYYY-MM-DDTHH:MM:SSZ)"""
        if value is None:
            return None
        try:
            if isinstance(value, str):
                # Try various common formats
                formats = [
                    "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M:%S",
                    "%Y/%m/%d",
                    "%Y-%m-%d",
                    "%d/%m/%Y",
                ]
                for fmt in formats:
                    try:
                        dt = datetime.datetime.strptime(value, fmt)
                        return dt.isoformat() + "Z"
                    except ValueError:
                        continue
                # If no format matched, return as-is with warning
                logger.warning(f"Timestamp format not recognized: {value}")
                return value
            return value
        except Exception as e:
            logger.warning(f"Could not normalize timestamp {value}: {e}")
            return None
    
    @staticmethod
    def normalize(raw_event):
        """
        Convert raw event to canonical format.
        Returns: (normalized_dict, event_hash, validation_errors)
        """
        errors = []
        
        # Extract source/client_id
        client_id = raw_event.get("source", "unknown")
        schema = EventNormalizer.get_schema(client_id)
        payload = raw_event.get("payload", {})
        
        # Extract and normalize fields
        metric = payload.get(schema["metric_field"])
        amount = EventNormalizer.normalize_amount(payload.get(schema["amount_field"]))
        timestamp = EventNormalizer.normalize_timestamp(payload.get(schema["timestamp_field"]))
        
        # Create canonical event
        canonical = {
            "client_id": client_id,
            "metric": metric,
            "amount": amount,
            "timestamp": timestamp,
        }
        
        # Generate event hash from stable fields for deduplication
        # Hash includes client_id, metric, amount, and timestamp to detect duplicates
        hash_source = json.dumps({
            "client_id": client_id,
            "metric": metric,
            "amount": amount,
            "timestamp": timestamp
        }, sort_keys=True)
        event_hash = hashlib.sha256(hash_source.encode()).hexdigest()
        
        return canonical, event_hash, errors


# ============================================================================
# DATABASE LAYER
# ============================================================================
@contextmanager
def get_db():
    """Context manager for database connections with automatic cleanup"""
    conn = sqlite3.connect("data.db")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def log_event_attempt(event_hash, attempt_number, status, error_message=None):
    """Log processing attempts for debugging and analytics"""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO event_logs(event_hash, attempt_number, status, error_message)
               VALUES (?, ?, ?, ?)""",
            (event_hash, attempt_number, status, error_message)
        )
        conn.commit()


def get_attempt_count(event_hash):
    """Get number of previous processing attempts for this event"""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM event_logs WHERE event_hash = ?", (event_hash,))
        result = cur.fetchone()
        return result[0] if result else 0


# ============================================================================
# SERVE FRONTEND
# ============================================================================
@app.route("/")
def index():
    """Serve the main UI"""
    return send_file("index.html")


# ============================================================================
# INGESTION LAYER - Handles partial failures safely
# ============================================================================
@app.route("/ingest", methods=["POST"])
def ingest():
    """
    Ingest event with transactional guarantee.
    
    PARTIAL FAILURE HANDLING:
    1. Raw event is received
    2. Event is normalized and validated in memory (no DB writes yet)
    3. Event hash is generated for deduplication
    4. Database check: is this a duplicate?
    5. Single atomic transaction: insert normalized event
    6. If DB write fails, transaction rolls back
    7. Client can safely retry - will detect duplicate on retry
    """
    try:
        raw_data = request.json or {}
        
        # Simulate failure for testing
        simulate_failure = request.args.get('simulate_failure', 'false').lower() == 'true'
        
        # STEP 1: Normalize event (in-memory, no DB dependency)
        canonical, event_hash, validation_errors = EventNormalizer.normalize(raw_data)
        
        logger.info(f"Ingesting event: {event_hash[:8]}... from {canonical['client_id']}")
        
        # STEP 2: Check if this is a retry (duplicate)
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, status FROM events WHERE event_hash = ?", (event_hash,))
            existing = cur.fetchone()
            
            if existing:
                logger.info(f"Duplicate detected: {event_hash[:8]}... (id={existing[0]})")
                attempt_num = get_attempt_count(event_hash) + 1
                log_event_attempt(event_hash, attempt_num, "duplicate_skipped")
                return jsonify({
                    "status": "duplicate",
                    "event_hash": event_hash,
                    "message": "Event already processed",
                    "original_status": existing[1]
                }), 200
        
        # STEP 3: Attempt to persist (with optional simulated failure)
        if simulate_failure:
            logger.warning(f"Simulating DB failure for {event_hash[:8]}...")
            attempt_num = get_attempt_count(event_hash) + 1
            log_event_attempt(event_hash, attempt_num, "simulated_failure", "DB write simulated failure")
            return jsonify({
                "status": "error",
                "event_hash": event_hash,
                "message": "Simulated database failure - client should retry"
            }), 500
        
        # STEP 4: Atomic transaction insert
        try:
            with get_db() as conn:
                cur = conn.cursor()
                cur.execute(
                    """INSERT INTO events(event_hash, client_id, metric, amount, timestamp, 
                                         status, raw_data, processed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                    (event_hash, canonical["client_id"], canonical["metric"],
                     canonical["amount"], canonical["timestamp"], "success",
                     json.dumps(raw_data))
                )
                conn.commit()
            
            attempt_num = get_attempt_count(event_hash) + 1
            log_event_attempt(event_hash, attempt_num, "success")
            
            logger.info(f"Event stored successfully: {event_hash[:8]}...")
            return jsonify({
                "status": "stored",
                "event_hash": event_hash,
                "canonical": canonical
            }), 200
            
        except sqlite3.IntegrityError as e:
            # Should not happen (already checked), but handle gracefully
            logger.warning(f"Integrity error (should be duplicate check): {e}")
            attempt_num = get_attempt_count(event_hash) + 1
            log_event_attempt(event_hash, attempt_num, "integrity_error", str(e))
            return jsonify({
                "status": "duplicate",
                "event_hash": event_hash,
                "message": "Event was already processed"
            }), 200
    
    except Exception as e:
        logger.error(f"Unexpected error in /ingest: {e}", exc_info=True)
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================================
# AGGREGATION & QUERY LAYER
# ============================================================================
@app.route("/aggregate", methods=["GET"])
def aggregate():
    """
    Aggregate events with optional filtering.
    Supports filtering by client and time range.
    """
    try:
        # Parse optional filters
        client_filter = request.args.get('client', None)
        start_date = request.args.get('start_date', None)
        end_date = request.args.get('end_date', None)
        
        with get_db() as conn:
            cur = conn.cursor()
            
            # Build dynamic query
            query = """
                SELECT client_id, COUNT(*) as count, SUM(amount) as total, 
                       AVG(amount) as average, MIN(amount) as min, MAX(amount) as max
                FROM events
                WHERE status = 'success'
            """
            params = []
            
            if client_filter:
                query += " AND client_id = ?"
                params.append(client_filter)
            
            if start_date:
                query += " AND timestamp >= ?"
                params.append(start_date)
            
            if end_date:
                query += " AND timestamp <= ?"
                params.append(end_date)
            
            query += " GROUP BY client_id"
            
            cur.execute(query, params)
            rows = cur.fetchall()
            
            # Convert to dict for JSON serialization
            result = {
                "summary": {row[0]: {
                    "count": row[1],
                    "total": row[2],
                    "average": row[3],
                    "min": row[4],
                    "max": row[5]
                } for row in rows},
                "filters": {
                    "client": client_filter,
                    "start_date": start_date,
                    "end_date": end_date
                }
            }
            
            return jsonify(result), 200
    
    except Exception as e:
        logger.error(f"Error in /aggregate: {e}", exc_info=True)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/events", methods=["GET"])
def get_events():
    """
    Retrieve processed events with status and optional filtering.
    Useful for displaying in UI.
    """
    try:
        status_filter = request.args.get('status', None)  # 'success', 'failed', etc.
        limit = request.args.get('limit', 100, type=int)
        offset = request.args.get('offset', 0, type=int)
        
        with get_db() as conn:
            cur = conn.cursor()
            
            query = "SELECT id, event_hash, client_id, metric, amount, timestamp, status, created_at FROM events WHERE 1=1"
            params = []
            
            if status_filter:
                query += " AND status = ?"
                params.append(status_filter)
            
            query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            
            cur.execute(query, params)
            rows = cur.fetchall()
            
            events = [{
                "id": row[0],
                "event_hash": row[1][:8] + "...",
                "client_id": row[2],
                "metric": row[3],
                "amount": row[4],
                "timestamp": row[5],
                "status": row[6],
                "created_at": row[7]
            } for row in rows]
            
            return jsonify({"events": events, "count": len(events)}), 200
    
    except Exception as e:
        logger.error(f"Error in /events: {e}", exc_info=True)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/stats", methods=["GET"])
def get_stats():
    """Get system statistics"""
    try:
        with get_db() as conn:
            cur = conn.cursor()
            
            cur.execute("SELECT COUNT(*) FROM events WHERE status = 'success'")
            total_events = cur.fetchone()[0]
            
            cur.execute("SELECT SUM(amount) FROM events WHERE status = 'success'")
            total_amount = cur.fetchone()[0] or 0
            
            cur.execute("SELECT COUNT(DISTINCT client_id) FROM events")
            unique_clients = cur.fetchone()[0]
            
            cur.execute("""
                SELECT COUNT(DISTINCT event_hash) FROM event_logs 
                WHERE status = 'duplicate_skipped'
            """)
            duplicate_count = cur.fetchone()[0]
            
            return jsonify({
                "total_events": total_events,
                "total_amount": total_amount,
                "unique_clients": unique_clients,
                "duplicate_events_prevented": duplicate_count
            }), 200
    
    except Exception as e:
        logger.error(f"Error in /stats: {e}", exc_info=True)
        return jsonify({"status": "error", "message": str(e)}), 500


# ============================================================================
# HEALTH CHECK
# ============================================================================
@app.route("/health", methods=["GET"])
def health():
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT 1")
        return jsonify({"status": "healthy"}), 200
    except Exception as e:
        return jsonify({"status": "unhealthy", "error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5000)
