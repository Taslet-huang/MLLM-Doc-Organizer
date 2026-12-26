import sys
import time

def log(module, msg, level="INFO"):
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] [{level:5s}] [{module:16s}] {msg}", file=sys.stderr, flush=True)

def log_req(method, path, status=None, duration_ms=None):
    extra = ""
    if status is not None:
        extra += f" status={status}"
    if duration_ms is not None:
        extra += f" ({duration_ms:.0f}ms)"
    log("API", f"{method:6s} {path}{extra}")

def log_err(module, msg, exc=None):
    err_msg = f"{msg}"
    if exc:
        err_msg += f" | {type(exc).__name__}: {str(exc)[:200]}"
    log(module, err_msg, "ERROR")

def log_ok(module, msg):
    log(module, msg, "OK   ")
