"""Publish only the latest successful dashboard API snapshot to Firebase."""
import argparse
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, db

API = 'http://127.0.0.1:8080/api/gpus'
DATABASE = 'https://rbp-gpu-dashboard-default-rtdb.asia-southeast1.firebasedatabase.app/'
KEY = Path.home() / '.config/gpu-monitor/firebase-service-account.json'
INTERVAL = 30


def read_snapshot():
    with urllib.request.urlopen(API, timeout=8) as response:
        data = json.load(response)
    if not data.get('ready') or data.get('stale') or data.get('refresh_error'):
        raise ValueError('Local dashboard is not fresh')
    stamp = datetime.fromisoformat(data['updated_at'].replace('Z', '+00:00'))
    age = (datetime.now(timezone.utc) - stamp).total_seconds()
    if not -10 <= age <= 60:
        raise ValueError('Local snapshot timestamp is not fresh')
    # Keep the fields that the existing dashboard uses. Do not publish raw errors,
    # configuration, credentials, or other internal collector data.
    fields = ('ready', 'updated_at', 'poll_interval', 'stale', 'summary',
              'servers', 'gpus', 'slurm_groups', 'proxmox_groups')
    snapshot = {field: data[field] for field in fields if field in data}
    snapshot['poll_interval'] = INTERVAL
    return stamp, snapshot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true',
                        help='Publish real dashboard details to a publicly readable database')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if not args.publish:
        _, snapshot = read_snapshot()
        print('Local snapshot OK. Bytes:', len(json.dumps(snapshot, ensure_ascii=False).encode()))
        print('No data uploaded. Use --publish only when public disclosure is authorized.')
        return
    app = firebase_admin.initialize_app(credentials.Certificate(str(KEY)), {
        'databaseURL': DATABASE,
        'databaseAuthVariableOverride': {'uid': 'gpu-publisher'},
        'httpTimeout': 10,
    })
    ref = db.reference('/public_status', app=app)
    last_stamp = None
    while True:
        start = time.monotonic()
        try:
            stamp, snapshot = read_snapshot()
            if last_stamp is None or stamp > last_stamp:
                # A JSON string preserves nulls and empty arrays, which RTDB omits
                # when storing them as native nested database values.
                ref.set({'snapshot': json.dumps(snapshot, ensure_ascii=False,
                                                separators=(',', ':'), allow_nan=False)})
                last_stamp = stamp
                print('Published:', snapshot['updated_at'], flush=True)
        except Exception as exc:
            print('Publish skipped:', type(exc).__name__, flush=True)
            if args.once:
                raise SystemExit(1) from None
        if args.once:
            break
        time.sleep(max(0, INTERVAL - (time.monotonic() - start)))


if __name__ == '__main__':
    main()
