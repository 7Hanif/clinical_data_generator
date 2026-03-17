"""
Quick test to see if backend is working
"""
import requests
import time

BASE_URL = "http://localhost:8000"

print("Testing SDTM Generator Backend...")
print("=" * 60)

# Test 1: Health check
print("\n1. Testing health endpoint...")
try:
    response = requests.get(f"{BASE_URL}/")
    print(f"   Status: {response.status_code}")
    print(f"   Response: {response.json()}")
except Exception as e:
    print(f"   ERROR: {e}")
    print("   Make sure backend is running!")
    exit(1)

# Test 2: Taxonomy
print("\n2. Testing taxonomy endpoint...")
try:
    response = requests.get(f"{BASE_URL}/api/discrepancy-taxonomy")
    data = response.json()
    print(f"   Status: {response.status_code}")
    print(f"   Categories: {len(data.get('categories', []))}")
    
    total_checks = 0
    for cat in data.get('categories', []):
        for subcat in cat.get('subcategories', []):
            total_checks += len(subcat.get('checks', []))
    print(f"   Total checks: {total_checks}")
except Exception as e:
    print(f"   ERROR: {e}")

print("\n" + "=" * 60)
print("Backend is responding! ✅")
print("\nIf generation is stuck:")
print("1. Check backend/server.log for errors")
print("2. Make sure ZIP file uploaded correctly")
print("3. Backend may need your notebook code integrated")

