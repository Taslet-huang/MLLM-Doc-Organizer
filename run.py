#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import sys
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app

if __name__ == '__main__':
    host = os.getenv('FLASK_HOST', '0.0.0.0')
    port = int(os.getenv('FLASK_PORT', 5000))
    debug = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'
    
    print("=" * 60)
    print('[NOTE] Note Scanner')
    print("=" * 60)
    print('[LAUNCH] Server starting...')
    print(f'[ADDR] http://localhost:{port}')
    print("=" * 60)
    
    app.run(debug=debug, host=host, port=port, threaded=True)
