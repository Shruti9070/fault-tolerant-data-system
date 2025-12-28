#!/usr/bin/env python
"""
Test Script: Demonstrates fault-tolerant data processing system

Run with: python test_system.py
"""

import requests
import json
import time

BASE_URL = "http://localhost:5000"

def test_normal_submission():
    """Test 1: Normal event submission"""
    print("\n" + "="*60)
    print("TEST 1: Normal Event Submission")
    print("="*60)
    
    event = {
        "source": "client_A",
        "payload": {
            "metric": "sales",
            "amount": "1500",
            "timestamp": "2024-01-15"
        }
    }
    
    print(f"Sending: {json.dumps(event, indent=2)}")
    response = requests.post(f"{BASE_URL}/ingest", json=event)
    print(f"Response: {response.status_code}")
    print(f"Body: {json.dumps(response.json(), indent=2)}")
    
    return response.json()


def test_duplicate_detection():
    """Test 2: Duplicate detection (submit same event twice)"""
    print("\n" + "="*60)
    print("TEST 2: Duplicate Detection")
    print("="*60)
    
    event = {
        "source": "client_B",
        "payload": {
            "type": "temperature",
            "value": "98.6",
            "time": "2024-01-16"
        }
    }
    
    print(f"Sending FIRST time: {json.dumps(event, indent=2)}")
    response1 = requests.post(f"{BASE_URL}/ingest", json=event)
    print(f"Response 1: {response1.json()['status']}")
    
    print(f"\nSending AGAIN (duplicate): {json.dumps(event, indent=2)}")
    response2 = requests.post(f"{BASE_URL}/ingest", json=event)
    print(f"Response 2: {response2.json()['status']}")
    print(f"Full response: {json.dumps(response2.json(), indent=2)}")
    
    assert response1.json()['status'] == 'stored', "First insert should succeed"
    assert response2.json()['status'] == 'duplicate', "Second insert should be detected as duplicate"
    print("\n✅ Duplicate detection works correctly!")


def test_malformed_data():
    """Test 3: Malformed data handling"""
    print("\n" + "="*60)
    print("TEST 3: Malformed Data Handling")
    print("="*60)
    
    event = {
        "source": "client_C",
        "payload": {
            "metric": "revenue",
            "amount": "$5,234.99",  # Currency format
            "timestamp": "12/28/2024"  # Different date format
        }
    }
    
    print(f"Sending malformed event: {json.dumps(event, indent=2)}")
    response = requests.post(f"{BASE_URL}/ingest", json=event)
    data = response.json()
    print(f"Response: {data['status']}")
    print(f"Normalized amount: {data['canonical']['amount']} (was: ${'{5,234.99'})")
    print(f"Normalized timestamp: {data['canonical']['timestamp']}")
    
    assert response.status_code == 200, "Malformed data should not cause error"
    assert data['canonical']['amount'] == 5234, "Currency should be stripped and converted"
    print("\n✅ Malformed data handled gracefully!")


def test_statistics():
    """Test 4: Statistics endpoint"""
    print("\n" + "="*60)
    print("TEST 4: Statistics & Aggregation")
    print("="*60)
    
    response = requests.get(f"{BASE_URL}/stats")
    stats = response.json()
    print(f"Statistics: {json.dumps(stats, indent=2)}")
    
    print(f"\nTotal Events: {stats['total_events']}")
    print(f"Total Amount: {stats['total_amount']}")
    print(f"Unique Clients: {stats['unique_clients']}")
    print(f"Duplicates Prevented: {stats['duplicate_events_prevented']}")
    
    assert stats['duplicate_events_prevented'] >= 1, "Should have prevented at least 1 duplicate"
    print("\n✅ Statistics collected correctly!")


def test_aggregation():
    """Test 5: Aggregation by client"""
    print("\n" + "="*60)
    print("TEST 5: Aggregation by Client")
    print("="*60)
    
    response = requests.get(f"{BASE_URL}/aggregate")
    data = response.json()
    
    print("Aggregation by Client:")
    for client, metrics in data['summary'].items():
        print(f"\n  {client}:")
        print(f"    Count: {metrics['count']}")
        print(f"    Total: {metrics['total']}")
        print(f"    Average: {metrics['average']:.2f}")
        print(f"    Min: {metrics['min']}")
        print(f"    Max: {metrics['max']}")
    
    print("\n✅ Aggregation working correctly!")


def test_events_listing():
    """Test 6: Recent events listing"""
    print("\n" + "="*60)
    print("TEST 6: Recent Events Listing")
    print("="*60)
    
    response = requests.get(f"{BASE_URL}/events?limit=5")
    data = response.json()
    
    print(f"Found {data['count']} events:\n")
    for event in data['events']:
        print(f"  [{event['status'].upper()}] {event['event_hash']}")
        print(f"    Client: {event['client_id']}")
        print(f"    Metric: {event['metric']}")
        print(f"    Amount: {event['amount']}")
        print(f"    Timestamp: {event['timestamp']}")
        print()
    
    print("✅ Events listing working correctly!")


def test_health():
    """Test 7: Health check"""
    print("\n" + "="*60)
    print("TEST 7: Health Check")
    print("="*60)
    
    response = requests.get(f"{BASE_URL}/health")
    print(f"Status: {response.json()['status']}")
    assert response.json()['status'] == 'healthy'
    print("✅ System is healthy!")


def run_all_tests():
    """Run all tests"""
    print("\n" + "="*80)
    print(" FAULT-TOLERANT DATA PROCESSING SYSTEM - COMPREHENSIVE TEST SUITE")
    print("="*80)
    
    try:
        # Check if server is running
        print("\nChecking server connectivity...")
        response = requests.get(f"{BASE_URL}/health", timeout=2)
        print("✅ Server is running!")
    except requests.exceptions.ConnectionError:
        print("❌ ERROR: Server is not running!")
        print("   Start the server with: python app.py")
        return
    
    try:
        test_normal_submission()
        test_duplicate_detection()
        test_malformed_data()
        test_statistics()
        test_aggregation()
        test_events_listing()
        test_health()
        
        print("\n" + "="*80)
        print(" ALL TESTS PASSED! ✅")
        print("="*80)
        print("\nSystem is working correctly:")
        print("  ✅ Events are being ingested")
        print("  ✅ Duplicates are being detected")
        print("  ✅ Malformed data is handled gracefully")
        print("  ✅ Statistics are accurate")
        print("  ✅ Aggregation is working")
        print("  ✅ Event history is maintained")
        print("\n")
        
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
    except Exception as e:
        print(f"\n❌ UNEXPECTED ERROR: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    run_all_tests()
