"""
Test script to debug protocol upload endpoint
Run this to test if the endpoint is working correctly
"""
import requests
import sys
from pathlib import Path

API_URL = "http://localhost:8000"

def test_protocol_upload():
    """Test the protocol upload endpoint"""
    
    # Test 1: Check if server is running
    print("=" * 60)
    print("Test 1: Checking if server is running...")
    try:
        response = requests.get(f"{API_URL}/", timeout=5)
        print(f"[OK] Server is running: {response.status_code}")
    except requests.exceptions.ConnectionError:
        print("[ERROR] Server is not running. Please start the backend server.")
        return
    except Exception as e:
        print(f"[ERROR] Error connecting to server: {e}")
        return
    
    # Test 2: Check OPTIONS (CORS preflight)
    print("\n" + "=" * 60)
    print("Test 2: Testing OPTIONS request (CORS preflight)...")
    try:
        response = requests.options(f"{API_URL}/api/parse-protocol", timeout=5)
        print(f"Status: {response.status_code}")
        print(f"Headers: {dict(response.headers)}")
        if response.status_code == 200:
            print("[OK] OPTIONS request successful")
        else:
            print(f"[WARNING] OPTIONS returned status {response.status_code}")
    except Exception as e:
        print(f"[ERROR] OPTIONS request failed: {e}")
    
    # Test 3: Try POST with a dummy file
    print("\n" + "=" * 60)
    print("Test 3: Testing POST request with dummy file...")
    
    # Create a dummy text file
    test_file_path = Path("test_protocol.txt")
    test_file_path.write_text("Test Protocol Document\nThis is a test protocol for debugging.")
    
    try:
        with open(test_file_path, 'rb') as f:
            files = {'file': ('test_protocol.txt', f, 'text/plain')}
            response = requests.post(
                f"{API_URL}/api/parse-protocol",
                files=files,
                timeout=30
            )
            print(f"Status: {response.status_code}")
            print(f"Headers: {dict(response.headers)}")
            if response.status_code == 200:
                print("[OK] POST request successful")
                try:
                    data = response.json()
                    print(f"Response: {data}")
                except:
                    print(f"Response text: {response.text[:200]}")
            else:
                print(f"[ERROR] POST returned status {response.status_code}")
                try:
                    error_data = response.json()
                    print(f"Error: {error_data}")
                except:
                    print(f"Error text: {response.text[:500]}")
    except requests.exceptions.Timeout:
        print("[ERROR] Request timed out (this might be normal if Ollama is processing)")
    except Exception as e:
        print(f"[ERROR] POST request failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Clean up test file
        if test_file_path.exists():
            test_file_path.unlink()
    
    print("\n" + "=" * 60)
    print("Testing complete!")
    print("\nTo debug further:")
    print("1. Check the backend server console for logs")
    print("2. Check browser console (F12) for frontend errors")
    print("3. Verify Ollama is running: ollama serve")
    print("4. Check CORS settings in backend")

if __name__ == "__main__":
    test_protocol_upload()
