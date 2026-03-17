"""
Quick test script to verify Ollama connection
"""
import requests
import json

def test_ollama_connection(model='llama3'):
    """Test if Ollama is running and accessible"""
    
    print("=" * 60)
    print("Testing Ollama Connection")
    print("=" * 60)
    print(f"\nModel: {model}")
    print(f"Endpoint: http://localhost:11434/api/generate\n")
    
    # Simple test prompt
    test_prompt = "Say 'Hello, Ollama is working!' in one sentence."
    
    try:
        print("Sending test request...")
        response = requests.post(
            'http://localhost:11434/api/generate',
            json={
                'model': model,
                'prompt': test_prompt,
                'stream': False
            },
            timeout=60
        )
        
        if response.status_code == 200:
            result = response.json()
            print("SUCCESS! Ollama is running and responding")
            print(f"\nResponse: {result.get('response', 'No response field')}")
            return True
        else:
            print(f"ERROR: HTTP {response.status_code}")
            print(f"Response: {response.text}")
            return False
            
    except requests.exceptions.ConnectionError:
        print("ERROR: Cannot connect to Ollama")
        print("\nMake sure Ollama is running:")
        print("  1. Install: https://ollama.ai/")
        print("  2. Start: ollama serve")
        print("  3. Pull model: ollama pull llama3")
        return False
        
    except requests.exceptions.Timeout:
        print("WARNING: Request timed out")
        print("   Ollama might be slow or the model might be loading")
        print("   This is normal on first run - the model needs to load into memory")
        print("   Try running the request again, it should work once the model is loaded")
        return False
        
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return False

def test_available_models():
    """Check what models are available in Ollama"""
    try:
        print("\n" + "=" * 60)
        print("Checking Available Models")
        print("=" * 60 + "\n")
        
        response = requests.get('http://localhost:11434/api/tags', timeout=5)
        if response.status_code == 200:
            models = response.json().get('models', [])
            if models:
                print("Available models:")
                for model in models:
                    print(f"  - {model.get('name', 'unknown')}")
            else:
                print("No models found. Install one with: ollama pull llama3")
        else:
            print(f"Could not fetch models: HTTP {response.status_code}")
    except Exception as e:
        print(f"Could not check models: {e}")

if __name__ == "__main__":
    # First check available models
    test_available_models()
    
    # Then test connection
    print("\n")
    success = test_ollama_connection('llama3')
    
    if not success:
        print("\n" + "=" * 60)
        print("Troubleshooting:")
        print("=" * 60)
        print("1. Check if Ollama is installed: ollama --version")
        print("2. Start Ollama service: ollama serve")
        print("3. In another terminal, pull a model: ollama pull llama3")
        print("4. Verify it's running: curl http://localhost:11434/api/tags")
    else:
        print("\n" + "=" * 60)
        print("Ollama is ready to use!")
        print("=" * 60)
