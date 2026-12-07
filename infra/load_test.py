#!/usr/bin/env python3
"""load_test.py  -  send lots of requests at once so Cloud Run has to start more containers.
No installs needed (Python standard library only, works in Cloud Shell).

  python3 infra/load_test.py URL [seconds=120] [workers=50]
  e.g. python3 infra/load_test.py https://api-xxxx.a.run.app/api/health/db 180 60

Prints one line every 5 seconds: requests/second, errors, status codes and latency.
"""
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter

url = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
duration = int(sys.argv[2]) if len(sys.argv) > 2 else 120
workers = int(sys.argv[3]) if len(sys.argv) > 3 else 50

lock = threading.Lock()
codes, latencies, total = Counter(), [], [0]
stop_at = time.time() + duration


def worker():
    while time.time() < stop_at:
        t0 = time.time()
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                r.read()
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception:
            code = "conn-error"
        ms = (time.time() - t0) * 1000
        with lock:
            codes[code] += 1
            latencies.append(ms)
            total[0] += 1


print(f"Load test: {workers} parallel users for {duration}s -> {url}\n")
threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
for t in threads:
    t.start()

start, last_total = time.time(), 0
while any(t.is_alive() for t in threads):
    time.sleep(5)
    with lock:
        lat = sorted(latencies)
        latencies.clear()
        done, snapshot = total[0], dict(codes)
    rps = (done - last_total) / 5
    last_total = done
    p50 = lat[len(lat) // 2] if lat else 0
    p95 = lat[int(len(lat) * 0.95)] if lat else 0
    print(f"t={int(time.time() - start):>4}s  {rps:7.1f} req/s  p50={p50:6.0f}ms  p95={p95:6.0f}ms  total={done}  codes={snapshot}", flush=True)

print(f"\nDone: {total[0]} requests. Status codes: {dict(codes)}")
