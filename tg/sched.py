# -*- coding: utf-8 -*-
"""مؤقتات بسيطة على thread واحد: تحقق الدخول، مدة الأسئلة، انتهاء الألعاب."""
import heapq
import itertools
import logging
import threading
import time

log = logging.getLogger("tg.sched")


class Scheduler:
    def __init__(self, clock=time.time, sleep=time.sleep):
        self.clock = clock
        self.sleep = sleep
        self._heap = []
        self._ids = itertools.count()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._running = False

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="tg-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def call_later(self, seconds, fn, *args, **kwargs):
        due = self.clock() + max(0.0, float(seconds))
        with self._lock:
            heapq.heappush(self._heap, (due, next(self._ids), fn, args, kwargs))
        return due

    def cancel_all(self):
        with self._lock:
            self._heap = []

    def pending(self):
        with self._lock:
            return len(self._heap)

    def _loop(self):
        while not self._stop.is_set():
            now = self.clock()
            item = None
            with self._lock:
                if self._heap and self._heap[0][0] <= now:
                    item = heapq.heappop(self._heap)
            if item is None:
                self.sleep(0.5)
                continue
            _due, _n, fn, args, kwargs = item
            try:
                fn(*args, **kwargs)
            except Exception:  # noqa: BLE001
                log.exception("مؤقت فشل")
