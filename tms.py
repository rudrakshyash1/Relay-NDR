import collections
import hashlib
import json
import random
import subprocess
import threading
import time
from urllib.parse import urlencode

URL = "https://d2fx6o52qv8n2b.cloudfront.net/v1/"
windows = collections.defaultdict(collections.deque)
lock = threading.Lock()


class Unavailable(Exception):
    pass


class Rejected(Exception):
    pass


def throttle(key):
    with lock:
        q = windows[hashlib.sha256(key.encode()).digest()]
    while True:
        with lock:
            now = time.monotonic()
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) < 30:
                q.append(now)
                return
            delay = 60 + q[0] - now
        time.sleep(delay)


def request(key, path, data=None, token=None):
    if not key or any(c.isspace() for c in key):
        raise Rejected
    # Keep both the bearer token and address out of process arguments.
    config = "header = " + json.dumps("Authorization: Bearer " + key) + "\n"
    if data is not None:
        config += (
            'header = "Content-Type: application/json"\nheader = "Idempotency-Key: '
            + token
            + '"\n'
        )
        config += (
            "data = "
            + json.dumps(json.dumps(data, ensure_ascii=False), ensure_ascii=False)
            + "\n"
        )
    for i in range(5):
        throttle(key)
        r = subprocess.run(
            [
                "curl",
                "-q",
                "-s",
                "--max-time",
                "35",
                "-K",
                "-",
                "-w",
                "\\n%{http_code}:%header{retry-after}",
                URL + path,
            ],
            input=config,
            text=True,
            capture_output=True,
        )
        body, _, meta = r.stdout.rpartition("\n")
        status, _, wait = meta.partition(":")
        if not r.returncode:
            if status.startswith("2"):
                try:
                    return json.loads(body or "{}")
                except ValueError:
                    pass
            elif status.startswith("4") and status not in ("408", "429"):
                raise Rejected
        if i < 4:
            time.sleep(
                max(float(wait) if wait.isdigit() else 0, 0.5 * 2**i + random.random())
            )
    raise Unavailable


def events(key, awb=None):
    page = 1
    while page:
        params = {"status": "open", "page": page, "per_page": 50}
        if awb:
            params["awb"] = awb
        result = request(key, "ndr?" + urlencode(params))
        for row in result["data"]:
            if not awb or row["awb"] == awb:
                yield row
        page = result.get("next_page")
