"""Fixed safety limit for M1, including queue wait and cold start."""
import math
import time

BUDGET = 10*3600
WAIT_LIMIT = 90*60
RESERVE = 360
_END = None
_UTC_LIMIT = None

def begin(deadline,epoch):
    global _END,_UTC_LIMIT
    if not (math.isfinite(deadline) and math.isfinite(epoch)):raise ValueError('Non-finite time limit')
    _END=min(deadline,time.monotonic()+BUDGET)
    _UTC_LIMIT=min(epoch,time.time()+BUDGET)

def seconds_left():
    if _END is None:raise RuntimeError('Safety window not initialized')
    # Never extend the job after either a forward or backward wall-clock adjustment.
    return min(_END-time.monotonic(),_UTC_LIMIT-time.time())

def require_window():
    if seconds_left()<=RESERVE:raise TimeoutError('Cleanup reserve reached')
    return seconds_left()
