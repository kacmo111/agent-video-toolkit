#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

DISTRO="debian"
WORKSPACE="/data/data/com.termux/files/home/agent-video-toolkit"
BACKEND="$WORKSPACE/backend"
VENV="$BACKEND/.venv-proot"

proot-distro login "$DISTRO" -- sh -lc "set -e
apt-get update
apt-get install -y python3 python3-venv python3-pip

if [ ! -x '$VENV/bin/python' ]; then
  python3 -m venv '$VENV'
fi

'$VENV/bin/python' -m pip install --upgrade pip
'$VENV/bin/python' -m pip install -r '$BACKEND/requirements.txt'

cd '$WORKSPACE'
if [ -f '$BACKEND/.env' ]; then
  exec '$VENV/bin/uvicorn' backend.app.main:app --host 127.0.0.1 --port 8000 --env-file '$BACKEND/.env'
else
  exec '$VENV/bin/uvicorn' backend.app.main:app --host 127.0.0.1 --port 8000
fi
"
