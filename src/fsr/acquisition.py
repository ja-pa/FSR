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
        if self.loop:
            self.loop.call_soon_threadsafe(self.commands.put_nowait, (command, argument))

    def run(self):
        asyncio.run(self.serve())

    async def serve(self):
        self.commands = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.link = AsyncExitStack()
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
                        self.session = Session(self.root, self.identity, time.monotonic())
                        self.session.battery(self.battery_data)
                        self.event.emit("new", self.session.folder)
                        self.begin()
                    elif command in ("finish","quit"):
                        await self.stop()
                        if command == "quit":
                            break
                except Exception as exc:
                    await self.disconnect()
                    self.event.emit("state", ("lost" if self.session else "idle",str(exc) or type(exc).__name__))
                    if command == "quit":
                        break
        finally:
            self.loop = None

    async def attach(self, address):
        self.event.emit("state", ("working","Checking connection and battery…"))
        if self.session:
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
            self.session.segment(time.monotonic())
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
        self.event.emit("battery",self.battery_data)

    def begin(self):
        self.event.emit("baseline", self.session.segment_start)
        self.event.emit("state", ("baseline","Rest quietly with both sensors against your forehead."))
        self.reader = asyncio.create_task(self.capture())

    async def capture(self):
        try:
            next_check = time.monotonic()+60
            async with self.headset.frames(request_optical=True, request_pause=1.0) as frames:
                while True:
                    async with asyncio.timeout(15):
                        frame = await anext(frames)
                    now = time.monotonic()
                    was_ready = self.session.base is not None
                    row = self.session.append(frame,now)
                    self.pending.append((now,self.session.count,row))
                    if not was_ready:
                        self.event.emit("pairs", tuple(map(len,self.session.samples.values())))
                        if self.session.base is not None:
                            self.event.emit("state", ("recording","Recording to disk."))
                    if now>=next_check:
                        await self.check_battery()
                        next_check=now+60
        except Exception as exc:
            self.session.meta["segments"][-1]["interrupted_utc"]=utc()
            try:
                self.session.persist()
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
            self.session.finish(time.monotonic())
            self.event.emit("saved",(self.session.folder,self.session.count,self.session.meta["elapsed_seconds"]))
            self.session=None
        self.event.emit("state", ("idle","Headband released."))
