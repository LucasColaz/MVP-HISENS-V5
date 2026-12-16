"""Standalone HI-SENS telemetry simulator. Run one uvicorn worker on localhost."""
import asyncio
import json
import math
import os
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "sim_state.json"
DEFAULT_URL = "https://hisens.nex-biomedicina.com.ar"


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def random_mac():
    octets = bytearray(secrets.token_bytes(6))
    octets[0] = (octets[0] | 2) & 0xFE  # Locally administered, unicast.
    return ":".join(f"{b:02X}" for b in octets)


def random_rom():
    data = bytes([0x28]) + secrets.token_bytes(6)
    crc = 0
    for value in data:
        for _ in range(8):
            mix = (crc ^ value) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            value >>= 1
    return (data + bytes([crc])).hex().upper()


def telemetry_url(value):
    url = urlsplit(value.strip())
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Usá una URL http(s) sin credenciales, query ni fragmento")
    _ = url.port  # Validate port.
    path = url.path.rstrip("/")
    if path not in ("", "/api/v1/telemetry"):
        raise ValueError("Usá la URL base o la ruta /api/v1/telemetry")
    return urlunsplit((url.scheme, url.netloc, "/api/v1/telemetry", "", ""))


class Sensor(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    sensor_id: str = Field(default_factory=random_rom, pattern=r"^[0-9a-fA-F]{16}$")
    name: str = Field(default="DS18B20", min_length=1, max_length=80)
    mode: Literal["manual", "realistic", "ramp_up", "fault"] = "manual"
    value: float = Field(default=22, ge=-55, le=125)
    amplitude: float = Field(default=2, ge=0, le=30)
    period_sec: float = Field(default=120, ge=1, le=86400)
    ramp_per_min: float = Field(default=1, ge=0, le=60)
    started_at: float = Field(default_factory=time.time, ge=0)

    @field_validator("sensor_id")
    @classmethod
    def uppercase(cls, value):
        return value.upper()


class NodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(default="ESP32-C6", min_length=1, max_length=80)
    mac_address: str = Field(default_factory=random_mac)
    api_key: str = Field(default="", max_length=512)
    interval_sec: float = Field(default=10, ge=0.5, le=86400)
    running: bool = False
    sensors: list[Sensor] = Field(default_factory=lambda: [Sensor()], max_length=32)

    @field_validator("mac_address")
    @classmethod
    def normalize_mac(cls, value):
        import re
        value = value.strip().replace("-", ":").upper()
        if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", value):
            raise ValueError("MAC inválida; formato AA:BB:CC:DD:EE:FF")
        return value

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value):
        value = value.strip()
        if any(ord(c) < 33 or ord(c) > 126 for c in value):
            raise ValueError("La clave no puede contener espacios ni caracteres de control")
        return value

    @model_validator(mode="after")
    def unique_sensors(self):
        ids = [s.sensor_id for s in self.sensors]
        if len(ids) != len(set(ids)):
            raise ValueError("ROM duplicada en el nodo")
        return self


class Node(NodeInput):
    id: str = Field(default_factory=lambda: uuid4().hex)
    # Reserve on disk BEFORE posting; never reuse a sequence after a restart.
    next_sequence: int = Field(default_factory=lambda: time.time_ns() // 1000, ge=0, le=2**63 - 1)


class State(BaseModel):
    target_url: str = DEFAULT_URL
    nodes: list[Node] = Field(default_factory=list)

    @field_validator("target_url")
    @classmethod
    def check_url(cls, value):
        telemetry_url(value)
        return value.strip().rstrip("/")


class Settings(BaseModel):
    target_url: str


class Running(BaseModel):
    running: bool


def sensor_value(sensor, now):
    elapsed = max(0, now - sensor.started_at)
    if sensor.mode == "fault":
        return -127.0
    value = sensor.value
    if sensor.mode == "realistic":
        value += sensor.amplitude * math.sin(2 * math.pi * elapsed / sensor.period_sec)
    elif sensor.mode == "ramp_up":
        value += sensor.ramp_per_min * elapsed / 60
    return round(max(-55, min(125, value)), 2)


class Simulator:
    def __init__(self, path=STATE_FILE, client=None):
        self.path = Path(path)
        # Invalid state is never silently overwritten.
        self.state = State.model_validate_json(self.path.read_text(encoding="utf-8")) if self.path.exists() else State()
        self.client = client
        self.logs = deque(maxlen=30)
        self.log_counter = 0
        self.tasks = {}
        self.wakeups = {}
        self.locks = {}
        self.started = time.monotonic()
        self.closing = False

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            stream.write(self.state.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)

    def node(self, node_id):
        node = next((n for n in self.state.nodes if n.id == node_id), None)
        if node is None:
            raise HTTPException(404, "Nodo no encontrado")
        return node

    def validate_unique(self, node, exclude=None):
        for other in self.state.nodes:
            if other.id == exclude:
                continue
            if other.mac_address == node.mac_address:
                raise HTTPException(409, "Ya existe un nodo con esa MAC")
            if {s.sensor_id for s in other.sensors} & {s.sensor_id for s in node.sensors}:
                raise HTTPException(409, "Esa ROM ya pertenece a otro nodo del simulador")

    def reconcile(self):
        for node in self.state.nodes:
            if node.running and node.id not in self.tasks:
                self.wakeups[node.id] = asyncio.Event()
                self.tasks[node.id] = asyncio.create_task(self.worker(node.id))
            elif not node.running and node.id in self.wakeups:
                self.wakeups[node.id].set()

    async def worker(self, node_id):
        try:
            while not self.closing:
                node = self.node(node_id)
                if not node.running:
                    break
                self.wakeups[node_id].clear()
                try:
                    await self.pulse(node_id, automatic=True)
                except Exception as exc:
                    self.log(node, {}, None, f"Error local: {exc}")
                node = self.node(node_id)
                if not node.running:
                    break
                try:
                    await asyncio.wait_for(self.wakeups[node_id].wait(), timeout=node.interval_sec)
                except asyncio.TimeoutError:
                    pass
        except HTTPException:
            pass  # Node deleted while request was in flight.
        finally:
            self.tasks.pop(node_id, None)
            self.wakeups.pop(node_id, None)

    def log(self, node, payload, status_code, response, url=None):
        self.log_counter += 1
        # Headers/keys are deliberately not included in traffic logs.
        text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
        if node.api_key:
            text = text.replace(node.api_key, "[REDACTED]")
        entry = dict(id=self.log_counter, timestamp=utc_now(), mac=node.mac_address,
                     node_id=node.id, payload=payload, status_code=status_code,
                     response=text[:16000], url=url or telemetry_url(self.state.target_url))
        self.logs.append(entry)
        return entry

    async def pulse(self, node_id, automatic=False):
        async with self.locks.setdefault(node_id, asyncio.Lock()):
            node = self.node(node_id)
            if automatic and not node.running:
                return None
            if node.next_sequence >= 2**63 - 1:
                raise HTTPException(409, "Sequence agotado")
            sequence = node.next_sequence
            node.next_sequence += 1
            self.persist()
            # Snapshot: edits while HTTP is in flight affect the next request only.
            node = node.model_copy(deep=True)
            readings = []
            now = time.time()
            for sensor in node.sensors:
                value = sensor_value(sensor, now)
                readings.append(dict(sensor_id=sensor.sensor_id, type="TEMPERATURE",
                                     value=None if value == -127 else value,
                                     status="SENSOR_DISCONNECTED" if value == -127 else "OK"))
            payload = dict(firmware="sim-esp32-c6-1.0.0", uptime=int(time.monotonic() - self.started),
                           reset_reason="SIMULATOR", mac_address=node.mac_address,
                           hardware_id="SIM-C6-" + node.mac_address.replace(":", ""),
                           samples=[dict(sequence=sequence, measured_at=utc_now(), readings=readings)])
            headers = {"Content-Type": "application/json"}
            if node.api_key:
                headers["Authorization"] = "Bearer " + node.api_key
            url = telemetry_url(self.state.target_url)
            try:
                response = await self.client.post(url, json=payload, headers=headers)
                return self.log(node, payload, response.status_code, response.text, url)
            except httpx.RequestError as exc:
                return self.log(node, payload, None, f"{type(exc).__name__}: {exc}", url)

    async def close(self):
        self.closing = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        sim = Simulator(client=client)
        app.state.sim = sim
        sim.persist()
        sim.reconcile()
        try:
            yield
        finally:
            await sim.close()


app = FastAPI(title="HI-SENS · ESP32-C6 Simulator", lifespan=lifespan)


@app.get("/")
async def index():
    return FileResponse(ROOT / "index.html")


@app.get("/api/state")
async def state():
    sim = app.state.sim
    result = sim.state.model_dump()
    result["endpoint"] = telemetry_url(sim.state.target_url)
    return result


@app.put("/api/settings")
async def settings(data: Settings):
    try:
        target = State(target_url=data.target_url).target_url
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    sim = app.state.sim
    sim.state.target_url = target
    sim.persist()
    return await state()


@app.post("/api/nodes", status_code=201)
async def create_node(data: NodeInput):
    sim = app.state.sim
    node = Node(**data.model_dump())
    sim.validate_unique(node)
    sim.state.nodes.append(node)
    sim.persist()
    sim.reconcile()
    return node


@app.put("/api/nodes/{node_id}")
async def update_node(node_id: str, data: NodeInput):
    sim = app.state.sim
    old = sim.node(node_id)
    node = Node(**data.model_dump(), id=old.id, next_sequence=old.next_sequence)
    sim.validate_unique(node, exclude=node_id)
    previous = {s.sensor_id: s for s in old.sensors}
    for sensor in node.sensors:
        prior = previous.get(sensor.sensor_id)
        if not prior or any(getattr(prior, k) != getattr(sensor, k) for k in ("mode", "value", "amplitude", "period_sec", "ramp_per_min")):
            sensor.started_at = time.time()
        else:
            sensor.started_at = prior.started_at
    sim.state.nodes[sim.state.nodes.index(old)] = node
    sim.persist()
    sim.reconcile()
    return node


@app.delete("/api/nodes/{node_id}")
async def delete_node(node_id: str):
    sim = app.state.sim
    sim.state.nodes.remove(sim.node(node_id))
    sim.persist()
    if node_id in sim.wakeups:
        sim.wakeups[node_id].set()
    return {"ok": True}


@app.post("/api/nodes/{node_id}/running")
async def running(node_id: str, data: Running):
    sim = app.state.sim
    sim.node(node_id).running = data.running
    sim.persist()
    sim.reconcile()
    return {"ok": True}


@app.post("/api/running")
async def running_all(data: Running):
    sim = app.state.sim
    for node in sim.state.nodes:
        node.running = data.running
    sim.persist()
    sim.reconcile()
    return {"ok": True}


@app.post("/api/nodes/{node_id}/pulse")
async def pulse(node_id: str):
    return await app.state.sim.pulse(node_id)


@app.post("/api/sensors/new")
async def new_sensor():
    return Sensor()


@app.post("/api/mac/new")
async def new_mac():
    return {"mac_address": random_mac()}


@app.get("/api/logs")
async def logs():
    return list(app.state.sim.logs)
