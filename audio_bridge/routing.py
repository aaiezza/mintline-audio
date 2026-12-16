"""Per-application routes, kept separate from stream devices and mixer volumes."""

from __future__ import annotations

import copy


class SimulatedRouter:
    def __init__(self):
        self.apps = {
            "demo-app": dict(
                id="demo-app",
                name="Demo music app",
                output=[None, None, None],
                input=[None, None, None],
            )
        }

    def snapshot(self):
        return copy.deepcopy(list(self.apps.values()))

    def devices(self):
        return [
            dict(id="speakers", name="Demo speakers", kind="output"),
            dict(id="headphones", name="Demo headphones", kind="output"),
            dict(id="microphone", name="Demo microphone", kind="input"),
        ]

    def set_route(self, app_id, flow, device_id):
        self.apps[app_id][flow] = [device_id] * 3

    def restore(self, saved):
        self.apps[saved["id"]] = copy.deepcopy(saved)

    def public(self, saved):
        return dict(
            id=saved["id"], name=saved["name"], output=saved["output"][1], input=saved["input"][1]
        )


class WindowsRouter:
    def __init__(self, mixer):
        import psutil
        from winappaudiorouter.policy_config import PolicyConfigFactory

        self.mixer = mixer
        self.processes = psutil
        self.factory = PolicyConfigFactory

    def devices(self):
        return [
            dict(id=item["id"].split(":", 1)[1], name=item["name"], kind=item["kind"])
            for item in self.mixer.controls()
            if item["kind"] in ("input", "output")
        ]

    def snapshot(self):
        result = []
        pids = {item["pid"] for item in self.mixer.controls() if item.get("pid")}
        with self.factory() as policy:
            for pid in pids:
                try:
                    process = self.processes.Process(pid)
                    created = process.create_time()
                    saved = dict(
                        id=f"{pid}:{created}",
                        pid=pid,
                        created=created,
                        executable=process.exe(),
                        username=process.username(),
                        name=process.name(),
                    )
                    for flow, number in [("output", 0), ("input", 1)]:
                        saved[flow] = [
                            policy.get_persisted_default_endpoint(pid, number, role)
                            for role in range(3)
                        ]
                    result.append(saved)
                except (self.processes.NoSuchProcess, self.processes.AccessDenied):
                    continue
        return result

    def _process(self, saved):
        try:
            process = self.processes.Process(saved["pid"])
            if process.create_time() == saved["created"]:
                return process.pid
        except self.processes.NoSuchProcess:
            pass
        # Routes persist by application, while the Windows API takes a live PID.
        # A restarted process can restore the same user's executable's saved policy.
        for process in self.processes.process_iter(["exe", "username"]):
            try:
                if (
                    process.info["exe"]
                    and process.info["exe"].casefold() == saved["executable"].casefold()
                    and process.info["username"] == saved["username"]
                ):
                    return process.pid
            except (self.processes.NoSuchProcess, self.processes.AccessDenied):
                continue
        raise RuntimeError(
            f"Reopen {saved['name']} on Windows and restart Mintline Audio "
            "to restore its saved device routes"
        )

    def set_route(self, app_id, flow, device_id):
        from winappaudiorouter.device_ids import pack_capture_device_id, pack_render_device_id

        saved = next((item for item in self.snapshot() if item["id"] == app_id), None)
        if not saved:
            raise ValueError("This application is no longer running")
        packed = (pack_render_device_id if flow == "output" else pack_capture_device_id)(device_id)
        with self.factory() as policy:
            pid = self._process(saved)
            for role in range(3):
                policy.set_persisted_default_endpoint(
                    pid, 0 if flow == "output" else 1, role, packed
                )

    def restore(self, saved):
        pid = self._process(saved)
        with self.factory() as policy:
            for flow, number in [("output", 0), ("input", 1)]:
                for role, packed in enumerate(saved[flow]):
                    policy.set_persisted_default_endpoint(pid, number, role, packed)

    def public(self, saved):
        from winappaudiorouter.device_ids import unpack_device_id

        return dict(
            id=saved["id"],
            name=saved["name"],
            output=unpack_device_id(saved["output"][1]),
            input=unpack_device_id(saved["input"][1]),
        )
