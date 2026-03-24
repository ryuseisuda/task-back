#!/bin/bash
cd "$(dirname "$0")"
source venv/bin/activate
python api_server.py
