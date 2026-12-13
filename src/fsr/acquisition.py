import asyncio
import time
from collections import deque
from contextlib import AsyncExitStack, suppress

from PySide6.QtCore import QThread, Signal
from mendi_link import connect, discover
from fsr.session import Session, utc


class Acquisition(QThread):
    event = Signal(str, object)

    def __init__(self, root):
        super().__init__()
        self.root = root
        self.pending = deque(maxlen=4096)
        self.session = self.headset = self.reader = None
        self.address = None
        self.devices = {}
        self.loop = None

    def send(self, command, argument=None):
        if command == "quit":
            self.requestInterruption()
        if self.loop:
            self.loop.call_soon_threadsafe(self.commands.put_nowait, (command, argument))

    def run(self):
        asyncio.run(self.serve())

    async def serve(self):
        self.commands = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.link = AsyncExitStack()
        if self.isInterruptionRequested():
            self.commands.put_nowait(("quit", None))
        self.event.emit("state", ("idle","Power on your headband to begin."))
        try:
            while True:
                command, arg = await self.commands.get()
                try:
                    if command == "scan":
                        self.event.emit("state", ("working","Searching nearby…"))
                        found = await discover(timeout=6)
                        self.devices = {d.address:d for d in found}
                        self.event.emit("devices", [(d.name or "Mendi",d.address) for d in found])
                        self.event.emit("state", ("select" if found else "idle",
                                        "Select your headband." if found else "No headband found. Check power and other connections."))
                    elif command in ("connect","reconnect"):
                        await self.attach(arg or self.address)
                    elif command == "baseline" and self.headset and not self.session:
                        self.root, name, description = arg
                        try:
                            self.session = Session(self.root, self.identity, time.perf_counter_ns(), name, description)
                        except OSError as exc:
                            self.event.emit("state", ("connected", f"Cannot record in {self.root}: {exc}"))
                            continue
                        self.pending.clear()
                        self.event.emit("new", (self.session.folder, self.session.start,
                                                self.session.meta["name"], self.session.meta["started_utc"]))
                        self.session.battery(self.battery_data)
                        self.begin()
                    elif command in ("details","mark","retry_metadata") and self.session:
                        self.update_metadata(command,arg)
                    elif command in ("finish","quit"):
                        await self.stop()
                        if command == "quit":
                            break
                except Exception as exc:
                    await self.disconnect()
                    self.event.emit("state", ("lost" if self.session else "idle",str(exc) or type(exc).__name__))
                    if command in ("finish", "quit") and self.session:
                        self.event.emit("save_error", str(exc))
        finally:
            self.loop = None

    def update_metadata(self,command,arg):
        # A retry flushes the current snapshot, never replays the original command.
        session=self.session
        if command=="mark":
            label,stamp,task_name=arg
            if not session.stage_marker(label,stamp,task_name):
                self.event.emit("rejected_marker", label)
                return
            self.event.emit("marker",(label,session.elapsed(stamp),task_name))
        elif command=="details":
            session.meta.update(name=arg[0],description=arg[1])
        try:
            session.persist()
        except OSError as exc:
            self.event.emit("pending_metadata",(command,str(exc)))
        else:
            self.event.emit("metadata_saved",None)

    async def attach(self, address):
        self.event.emit("state", ("working","Checking connection and battery…"))
        if self.session or address not in self.devices:
            found = await discover(timeout=6)
            device = next((d for d in found if d.address==address),None)
            if device is None:
                raise RuntimeError("The original headband is unavailable. Check power and retry.")
        else:
            device = self.devices[address]
        self.headset = await self.link.enter_async_context(connect(device))
        self.address = address
        self.identity = dict(name=device.name or "Mendi",address=address)
        await self.check_battery()
        if self.session:
            self.session.segment(time.perf_counter_ns())
            self.begin()
        else:
            self.event.emit("state", ("connected","Headband ready. Sit still for the resting baseline."))

    async def check_battery(self):
        async with asyncio.timeout(6):
            b = await self.headset.battery()
        self.battery_data = dict(utc=utc(),percentage=b.percentage,voltage_mv=b.voltage_mv,
                                 charging=b.charging,usb_connected=b.usb_connected)
        if self.session:
            self.session.battery(self.battery_data)
            self.event.emit("metadata_saved",None)
        self.event.emit("battery",self.battery_data)

    def begin(self):
        self.event.emit("baseline", self.session.segment_start)
        self.event.emit("state", ("baseline","Rest quietly with both sensors against your forehead."))
        self.reader = asyncio.create_task(self.capture())

    async def capture(self):
        try:
            next_check = time.perf_counter_ns() + 60_000_000_000
            async with self.headset.timed_frames(request_optical=True) as frames:
                while True:
                    async with asyncio.timeout(15):
                        sample = await anext(frames)
                    now = sample.received_ns
                    was_ready = self.session.base is not None
                    row = self.session.append(sample)
                    self.pending.append((now,self.session.count,row))
                    if not was_ready:
                        self.event.emit("pairs", tuple(map(len,self.session.samples.values())))
                        if self.session.base is not None:
                            self.event.emit("state", ("recording","Recording to disk."))
                    if now>=next_check:
                        await self.check_battery()
                        next_check=now + 60_000_000_000
        except Exception as exc:
            self.session.meta["segments"][-1]["interrupted_utc"]=utc()
            try:
                self.session.persist()
                self.event.emit("metadata_saved",None)
            except OSError as save_error:
                self.event.emit("pending_metadata",("interruption",str(save_error)))
            finally:
                await self.disconnect()
                reason = "The headband disconnected." if isinstance(exc, StopAsyncIteration) else (str(exc) or type(exc).__name__)
                self.event.emit("state", ("lost","Stream interrupted. "+reason))

    async def disconnect(self):
        self.headset=None
        await self.link.aclose()

    async def stop(self):
        if self.reader:
            self.reader.cancel()
            with suppress(asyncio.CancelledError):
                await self.reader
            self.reader=None
        await self.disconnect()
        if self.session:
            self.session.finish(time.perf_counter_ns())
            self.event.emit("saved", (self.session.folder, self.session.meta))
            self.session=None
        self.event.emit("state", ("idle","Headband released."))
