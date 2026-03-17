#!/bin/bash

echo "=========================================="
echo "  SDTM Generator Platform"
echo "  Starting Backend + Frontend"
echo "=========================================="
echo ""

# Check prerequisites
command -v python3 >/dev/null 2>&1 || { echo "Python 3 is required but not installed. Aborting." >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Node.js is required but not installed. Aborting." >&2; exit 1; }

# Backend setup
echo "📦 Setting up Backend..."
cd backend

if [ ! -d "venv" ]; then
    python3 -m venv venv
fi

source venv/bin/activate
pip install -q -r requirements.txt

echo "✅ Backend ready"
echo ""

# Start backend in background
echo "🚀 Starting Backend API on port 8000..."
python start_server.py > server.log 2>&1 &
BACKEND_PID=$!
echo "   Backend PID: $BACKEND_PID"

# Wait for backend
sleep 3

# Frontend setup
echo ""
echo "📦 Setting up Frontend..."
cd ../frontend

if [ ! -d "node_modules" ]; then
    npm install --silent
fi

echo "✅ Frontend ready"
echo ""

# Start frontend
echo "🚀 Starting Frontend on port 3000..."
echo ""
echo "=========================================="
echo "  Platform is starting!"
echo "  Backend:  http://localhost:8000"
echo "  Frontend: http://localhost:3000"
echo "  API Docs: http://localhost:8000/docs"
echo "=========================================="
echo ""
echo "Press Ctrl+C to stop all services"
echo ""

# Trap to kill backend on exit
trap "echo ''; echo 'Shutting down...'; kill $BACKEND_PID 2>/dev/null; exit" INT TERM

npm start

