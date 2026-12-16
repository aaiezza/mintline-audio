"""Transport-free supervisor policy; native process/token handling lives in service.py."""

from __future__ import annotations

import time


class Supervisor:
    def __init__(self, runtime, authorized_sid, clock=time.monotonic, on_agent_exit=None):
        self.runtime = runtime
        self.authorized_sid = authorized_sid
        self.clock = clock
        self.on_agent_exit = on_agent_exit
        self.child = None
        self.session = None
        self.suppressed = None
        self.retry_at = 0.0

    def step(self):
        identity = self.runtime.active_identity()
        allowed = identity is not None and identity["sid"] == self.authorized_sid
        session = identity["session"] if allowed else None
        if self.suppressed != session:
            self.suppressed = None
        if self.child is not None:
            code = self.child.exit_code()
            if code is None and session == self.session:
                return
            old_session = self.session
            self.child.stop()
            self.child = None
            self.session = None
            if code is not None and self.on_agent_exit is not None:
                self.on_agent_exit(code)
            if code == 0 and old_session == session:
                # Local Ctrl+C means stop until next sign-in or service restart.
                self.suppressed = session
            self.retry_at = self.clock() + 15 if code not in (None, 0) else 0
        if (
            session is not None
            and session != self.suppressed
            and self.clock() >= self.retry_at
            and self.runtime.configured(identity)
        ):
            self.child = self.runtime.launch(identity)
            self.session = session

    def stop(self):
        if self.child is not None:
            self.child.stop()
            self.child = None
