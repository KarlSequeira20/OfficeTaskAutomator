#!/bin/sh
# Starts everything: the AI model, the pretend mailbox, n8n with the workflow in it, and the page.
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Set up Python first: see Run it in README.md."; exit 1; }
command -v tesseract >/dev/null || { echo "Tesseract is missing: brew install tesseract"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker isn't running. Open the Docker app, then try again."; exit 1; }
curl -sf localhost:11434/api/version >/dev/null || (ollama serve >/dev/null 2>&1 &)
for i in 1 2 3 4 5 6 7 8 9 10; do curl -sf localhost:11434/api/version >/dev/null && break; sleep 1; done
ollama list | grep -q "^qwen2.5" || ollama pull qwen2.5
docker compose up -d
until curl -sf localhost:5678/healthz >/dev/null; do sleep 1; done
if ! docker compose exec -T n8n sh -c 'n8n list:workflow --active=true 2>/dev/null' | grep -q "Office task automator"; then
  docker compose exec -T n8n n8n import:credentials --input=/setup/pretend_mailbox.json
  docker compose exec -T n8n n8n import:workflow --input=/setup/workflow.json
  docker compose exec -T n8n n8n publish:workflow --id=officeTaskAuto001
  docker compose restart n8n
fi
echo "Open http://localhost:4860"
exec .venv/bin/python app.py
