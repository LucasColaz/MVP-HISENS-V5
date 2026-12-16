# [backend/main.py] - Versión Completa con Emails + Limpieza Automática + Fixes Usuarios

import json
import jwt
import secrets
import logging
import math
from html import escape
from fastapi import FastAPI, HTTPException, Depends, status, Request, Header, BackgroundTasks, Query, Body
from sqlalchemy import create_engine, Column, Integer, BigInteger, String, Float, Boolean, ForeignKey, text, DateTime, Text, func, PrimaryKeyConstraint, UniqueConstraint, CheckConstraint, Index, desc, inspect, or_
from sqlalchemy.orm import sessionmaker, relationship, declarative_base, Session, joinedload
from sqlalchemy.exc import SQLAlchemyError, IntegrityError 
from pydantic import BaseModel, EmailStr, Field, ValidationError, field_validator, model_validator, AliasChoices
from typing import List, Optional, Annotated, Literal, Any
import datetime
from datetime import timedelta
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm, HTTPBearer, HTTPAuthorizationCredentials
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
import re 
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse, JSONResponse
import os
from pathlib import Path
import csv
import io
# --- LIBRERÍAS NUEVAS (Email y Scheduler) ---
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig, MessageType
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
logger = logging.getLogger(__name__)

# --- 1. Configuración de Base de Datos ---
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://hisens_user:hisens_pass@localhost:5432/hisens_db")
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --- 2. Seguridad ---
SECRET_KEY = os.environ["SECRET_KEY"]
DEVICE_BOOTSTRAP_KEY = os.getenv("DEVICE_BOOTSTRAP_KEY")
ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24
password_hash = PasswordHash((Argon2Hasher(), BcryptHasher()))
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/token")
device_bearer = HTTPBearer(auto_error=False)

# --- 3. Modelos de Datos (Tablas) ---
class Nodo(Base):
    __tablename__ = "nodos"
    id = Column(String, primary_key=True, index=True)
    nombre_equipo = Column(String, nullable=True)
    area = Column(String, index=True)
    direccion = Column(String, nullable=True)
    piso = Column(String, nullable=True)
    mac_address = Column(String, unique=True, index=True, nullable=True)
    hardware_id = Column(String, unique=True, index=True, nullable=True)
    min_threshold = Column(Float, nullable=True)
    max_threshold = Column(Float, nullable=True)
    bateria = Column(Integer, default=100)
    estado = Column(String, default="PENDING", index=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    retired_at = Column(DateTime(timezone=True), nullable=True)
    api_key_hash = Column(String, nullable=True)
    last_seen = Column(DateTime(timezone=True), nullable=True)
    firmware_version = Column(String, nullable=True)
    rssi = Column(Integer, nullable=True)
    uptime = Column(Integer, nullable=True)
    reset_reason = Column(String, nullable=True)
    free_heap = Column(Integer, nullable=True)
    registrado_en = Column(DateTime(timezone=True), default=func.now())
    autorizado_en = Column(DateTime(timezone=True), nullable=True)
    sensores = relationship("Sensor", back_populates="nodo")
    node_events = relationship("NodeEvent", back_populates="nodo", order_by="NodeEvent.created_at.desc()")
    __table_args__ = (
        CheckConstraint("estado IN ('PENDING', 'ACTIVE', 'DISABLED', 'RETIRED')", name="ck_nodo_estado"),
    )

    @property
    def status(self) -> str:
        if not self.is_active or self.estado in ("RETIRED", "DISABLED"):
            return "retired"
        if self.estado == "PENDING":
            return "pending"
        return "active"


class PendingDevice(Base):
    __tablename__ = "pending_devices"
    id = Column(Integer, primary_key=True, autoincrement=True)
    mac_address = Column(String, unique=True, index=True, nullable=False)
    hardware_id = Column(String, index=True, nullable=True)
    ip_address = Column(String, nullable=True)
    firmware_version = Column(String, nullable=True)
    last_reading = Column(Text, nullable=True)
    last_temperature = Column(Float, nullable=True)
    rssi = Column(Integer, nullable=True)
    last_seen_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)


class NodeEvent(Base):
    __tablename__ = "node_events"
    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False, index=True)
    username = Column(String, nullable=False)
    node_id = Column(String, ForeignKey("nodos.id"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    detail = Column(String, nullable=False)
    reason = Column(String, nullable=True)
    old_mac_address = Column(String, nullable=True)
    new_mac_address = Column(String, nullable=True)
    nodo = relationship("Nodo", back_populates="node_events")
    __table_args__ = (
        Index("ix_node_events_node_id_created_at", "node_id", created_at.desc()),
    )

class Sensor(Base):
    __tablename__ = "sensores"
    # ROM DS18B20 histórica o device_id:sensor_id para canales locales.
    id = Column(String, primary_key=True, index=True) 
    id_nodo = Column(String, ForeignKey("nodos.id"))
    nombre_tarjeta = Column(String)
    tipo = Column(String)   # Ej: Temperatura, Contacto, Presión
    unidad = Column(String, nullable=True) # [NUEVO] Ej: °C, Pa, %, (vacío para bool)
    limite_alto = Column(Float, nullable=True)
    limite_bajo = Column(Float, nullable=True)
    visible = Column(Boolean, default=True)
    calibration_offset = Column(Float, default=0, nullable=False)
    alarm_delay_seconds = Column(Integer, default=300, nullable=False)
    hysteresis = Column(Float, default=0.5, nullable=False)
    alarm_state = Column(String, default="NORMAL", nullable=False)
    alarm_pending_since = Column(DateTime(timezone=True), nullable=True)
    nodo = relationship("Nodo", back_populates="sensores")
    lecturas = relationship("Lectura", back_populates="sensor")
    eventos = relationship("Evento", back_populates="sensor_obj")

class TelemetrySample(Base):
    __tablename__ = "telemetry_samples"
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    device_id = Column(String, ForeignKey("nodos.id"), nullable=False)
    sequence = Column(BigInteger, nullable=False)
    measured_at = Column(DateTime(timezone=True), nullable=True)
    received_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    # Idempotencia oficial, incluso para adquisiciones sin readings.
    __table_args__ = (UniqueConstraint("device_id", "sequence", name="uq_device_sequence"),)


class Lectura(Base):
    __tablename__ = "lecturas"
    id = Column(Integer, autoincrement=True)
    ts = Column(DateTime(timezone=True), default=func.now(), index=True)  # received_at
    id_nodo = Column(String, ForeignKey("nodos.id"), nullable=False)
    measured_at = Column(DateTime(timezone=True), nullable=True)
    sequence = Column(BigInteger, nullable=False)
    sample_id = Column(BigInteger, ForeignKey("telemetry_samples.id"), nullable=True, index=True)
    status = Column(String, default="OK", nullable=False)
    id_sensor = Column(String, ForeignKey("sensores.id"))
    valor = Column(Float, nullable=True)
    sensor = relationship("Sensor", back_populates="lecturas")
    __table_args__ = (
        PrimaryKeyConstraint('id', 'ts'),
        UniqueConstraint("id_nodo", "sequence", "id_sensor", name="uq_lectura_seq_sensor"),
    )


class HistoricalMeasurement(Base):
    __tablename__ = "mediciones_historicas"
    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    node_id = Column(String, ForeignKey("nodos.id"), nullable=False)
    sensor_id = Column(String, ForeignKey("sensores.id"), nullable=False)
    temperature = Column(Float, nullable=True)
    status = Column(String, nullable=False)
    min_threshold = Column(Float, nullable=True)
    max_threshold = Column(Float, nullable=True)
    recorded_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    __table_args__ = (
        Index("ix_mediciones_hist_node_sensor_recorded_at", "node_id", "sensor_id", recorded_at.desc()),
    )

class Suscripcion(Base):
    __tablename__ = "suscripciones"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, ForeignKey("usuarios.username"))
    area = Column(String) 
    usuario = relationship("Usuario", back_populates="suscripciones")

class Usuario(Base):
    __tablename__ = "usuarios"
    username = Column(String, primary_key=True, index=True)
    nombre_completo = Column(String)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    rol = Column(String, default="Tecnico")
    puesto = Column(String, nullable=True)
    activo = Column(Boolean, default=True)
    force_password_change = Column(Boolean, default=True)
    eventos = relationship("Evento", back_populates="usuario_obj")
    suscripciones = relationship("Suscripcion", back_populates="usuario", cascade="all, delete-orphan")

class Evento(Base):
    __tablename__ = "eventos"
    id = Column(Integer, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), default=func.now(), index=True)
    tipo_evento = Column(String, index=True) 
    username = Column(String, ForeignKey("usuarios.username"), nullable=True) 
    id_sensor = Column(String, ForeignKey("sensores.id"), nullable=True) 
    detalle = Column(String) 
    usuario_obj = relationship("Usuario", back_populates="eventos")
    sensor_obj = relationship("Sensor", back_populates="eventos")

class Configuracion(Base):
    __tablename__ = "configuracion"
    id = Column(String, primary_key=True, index=True) 
    valor = Column(String, nullable=True)


# --- 4. Modelos Pydantic ---
class SensorConfig(BaseModel):
    limite_alto: float
    limite_bajo: float
    visible: bool
    alarm_delay_seconds: int = Field(default=300, ge=0)
    hysteresis: float = Field(default=0.5, ge=0)

class SensorInfo(BaseModel):
    id: str
    nombre_tarjeta: str
    tipo: str
    unidad: Optional[str] = None # [NUEVO]
    limite_alto: Optional[float]
    limite_bajo: Optional[float]
    visible: bool
    calibration_offset: float
    alarm_delay_seconds: int
    hysteresis: float
    alarm_state: str
    class Config: from_attributes = True 

class NodoInfo(BaseModel):
    id: str
    nombre_equipo: Optional[str] = None
    area: str
    direccion: Optional[str] = None
    piso: Optional[str] = None
    mac_address: Optional[str] = None
    hardware_id: Optional[str] = None
    min_threshold: Optional[float] = None
    max_threshold: Optional[float] = None
    bateria: int
    estado: str
    status: str = "active"
    is_active: bool = True
    retired_at: datetime.datetime | None = None
    last_seen: datetime.datetime | None = None
    firmware_version: str | None = None
    rssi: int | None = None
    uptime: int | None = None
    reset_reason: str | None = None
    sensores: List[SensorInfo] = Field(default_factory=list)
    class Config: from_attributes = True

class NodoCreate(BaseModel):
    id: str
    area: str
    direccion: Optional[str] = None
    piso: Optional[str] = None

class NodoUpdate(BaseModel):
    nombre_equipo: Optional[str] = None
    area: str
    direccion: Optional[str] = None
    piso: Optional[str] = None
    min_threshold: Optional[float] = None
    max_threshold: Optional[float] = None

class NodeSensorInput(BaseModel):
    sensor_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("sensor_id", "id"))
    nombre_tarjeta: Optional[str] = None
    tipo: str = "Temperatura"
    unidad: Optional[str] = "°C"
    limite_bajo: Optional[float] = None
    limite_alto: Optional[float] = None
    visible: bool = True

class NodeCreateRequest(BaseModel):
    node_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("node_id", "id"))
    nombre_equipo: str = Field(..., min_length=1, max_length=120)
    area: str = Field(..., min_length=1, max_length=120)
    direccion: Optional[str] = None
    piso: Optional[str] = None
    pending_device_id: Optional[int] = None
    mac_address: Optional[str] = None
    min_threshold: Optional[float] = None
    max_threshold: Optional[float] = None
    sensors: List[NodeSensorInput] = Field(default_factory=list)

class NodeUpdateRequest(BaseModel):
    nombre_equipo: Optional[str] = None
    area: str = Field(..., min_length=1, max_length=120)
    direccion: Optional[str] = None
    piso: Optional[str] = None
    min_threshold: Optional[float] = None
    max_threshold: Optional[float] = None
    apply_thresholds_to_sensors: bool = False

class NodeHardwareReplaceRequest(BaseModel):
    new_mac_address: Optional[str] = Field(default=None, validation_alias=AliasChoices("new_mac_address", "mac_address"))
    pending_device_id: Optional[int] = None
    reason: str = Field(..., min_length=3, max_length=500)

class NodeRetireRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)

class PendingDeviceOut(BaseModel):
    id: int
    mac_address: str
    hardware_id: Optional[str] = None
    ip_address: Optional[str] = None
    firmware_version: Optional[str] = None
    last_reading: Optional[Any] = None
    last_temperature: Optional[float] = None
    rssi: Optional[int] = None
    last_seen_at: datetime.datetime
    created_at: datetime.datetime

class NodeEventOut(BaseModel):
    id: int
    created_at: datetime.datetime
    username: str
    node_id: str
    event_type: str
    detail: str
    reason: Optional[str] = None
    old_mac_address: Optional[str] = None
    new_mac_address: Optional[str] = None
    class Config: from_attributes = True

class NodeCreateResponse(BaseModel):
    node: NodoInfo
    api_key: str

class NodeReplaceResponse(BaseModel):
    status: str
    node_id: str
    old_mac_address: str
    new_mac_address: str
    api_key: str
    event: NodeEventOut

class PendingTelemetryResponse(BaseModel):
    status: str
    mac_address: str
    message: str

class SensorCreate(BaseModel):
    id: str
    nombre_tarjeta: str
    tipo: str
    unidad: Optional[str] = None # [NUEVO]
    id_nodo: str

SensorType = Literal["TEMPERATURE", "HUMIDITY", "PRESSURE", "DIFFERENTIAL_PRESSURE", "AIR_QUALITY", "CONTACT"]
SENSOR_TYPE_INFO = {
    "TEMPERATURE": ("Temperatura", "°C"),
    "HUMIDITY": ("Humedad", "%"),
    "PRESSURE": ("Presión", "Pa"),
    "DIFFERENTIAL_PRESSURE": ("Presión Diferencial", "Pa"),
    "AIR_QUALITY": ("Calidad de Aire", "ppm"),
    "CONTACT": ("Contacto", ""),
}


def resolve_sensor_db_id(device_id: str, sensor_id: str, sensor_type: SensorType | None):
    """Conserva las ROM históricas; ':' queda reservado para aislar IDs locales."""
    if not sensor_id or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", sensor_id):
        raise ValueError("INVALID_SENSOR_ID")
    if re.fullmatch(r"[0-9a-fA-F]{16}", sensor_id):
        if sensor_type not in (None, "TEMPERATURE"):
            raise ValueError("INVALID_SENSOR_TYPE")
        return sensor_id.upper()  # Misma normalización que el receptor legacy.
    if sensor_type not in SENSOR_TYPE_INFO:
        raise ValueError("INVALID_SENSOR_TYPE")
    return f"{device_id}:{sensor_id}"


class ReadingIn(BaseModel):
    sensor_id: str | None = None
    rom: str | None = None  # Solo compatibilidad; sensor_id tiene prioridad.
    type: SensorType | None = None
    value: float | None = None
    status: Literal["OK", "SENSOR_DISCONNECTED", "INVALID_READING"]

    @field_validator("value", mode="before")
    @classmethod
    def reject_boolean_value(cls, v):
        if isinstance(v, bool):
            raise ValueError("El valor numérico no puede ser booleano")
        return v

    @model_validator(mode="after")
    def normalize_identity(self):
        if self.sensor_id is None:
            if not self.rom or not re.fullmatch(r"[0-9a-fA-F]{16}", self.rom):
                raise ValueError("Se requiere sensor_id o una ROM legacy válida")
            self.sensor_id = self.rom
            self.type = "TEMPERATURE"
        resolve_sensor_db_id("", self.sensor_id, self.type)
        if self.type is None:  # ROM explícita en el campo nuevo.
            self.type = "TEMPERATURE"
        return self

class TelemetrySampleIn(BaseModel):
    sequence: int = Field(ge=0, le=9223372036854775807)
    measured_at: datetime.datetime | None = None
    # Un reading genérico mal formado se rechaza en su sample, no en todo el batch.
    readings: list[Annotated[ReadingIn | dict, Field(union_mode="left_to_right")]] = Field(default_factory=list)

    @field_validator("readings")
    @classmethod
    def preserve_legacy_validation(cls, readings):
        for reading in readings:
            if isinstance(reading, dict) and "sensor_id" not in reading and "type" not in reading:
                ReadingIn.model_validate(reading)
        return readings

class TelemetryBatchRequest(BaseModel):
    firmware: str = Field(..., min_length=1, max_length=64)
    uptime: int | None = Field(default=None, ge=0)
    reset_reason: str | None = Field(default=None, max_length=64)
    mac_address: str | None = Field(default=None, max_length=64)
    hardware_id: str | None = Field(default=None, max_length=64)
    rssi: int | None = Field(default=None, ge=-150, le=50)
    samples: list[TelemetrySampleIn] = Field(min_length=1, max_length=60)

class RejectedSequence(BaseModel):
    sequence: int
    reason: str

class TelemetryAck(BaseModel):
    accepted_sequences: list[int] = Field(default_factory=list)
    duplicate_sequences: list[int] = Field(default_factory=list)
    rejected_sequences: list[RejectedSequence] = Field(default_factory=list)

class DeviceDiscoverRequest(BaseModel):
    id_nodo: str = Field(min_length=1)
    firmware: str | None = None
    rssi: int | None = None
    reset_reason: str | None = None
    free_heap: int | None = None

class NodeAuthorizeResponse(BaseModel):
    device_id: str
    api_key: str

class SensorEstado(BaseModel):
    id: str
    valor: Optional[float]
    bateria: Optional[int]
    conectado: bool
    status: str | None
    alarm_state: str
    last_seen: datetime.datetime | None
    
class User(BaseModel):
    username: str
    nombre_completo: str
    email: str
    rol: str
    puesto: Optional[str]
    activo: bool
    suscripciones: List[str] = Field(default_factory=list) 
    class Config: from_attributes = True
    @staticmethod
    def resolve_suscripciones(user_obj):
        return [s.area for s in user_obj.suscripciones]

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    must_reset: bool = False
    rol: str 

UserRole = Literal["Admin", "Supervisor", "Tecnico", "Visitante"]

class PasswordChangeRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)

class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    nombre_completo: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    rol: UserRole
    puesto: Optional[str] = Field(default=None, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    suscripciones: List[str] = Field(default_factory=list)

class UserUpdateRequest(BaseModel):
    nombre_completo: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    rol: UserRole
    puesto: Optional[str] = Field(default=None, max_length=120)
    suscripciones: List[str] = Field(default_factory=list)

class UserDeleteRequest(BaseModel):
    username_to_delete: str
    admin_password: str

class LecturaHistorial(BaseModel):
    ts: datetime.datetime
    valor: float | None
    status: str
    measured_at: datetime.datetime | None
    class Config: from_attributes = True


class HistoricalRecordOut(BaseModel):
    id: int
    node_id: str
    sensor_id: str
    temperature: float | None
    status: str
    min_threshold: float | None
    max_threshold: float | None
    recorded_at: datetime.datetime
    class Config: from_attributes = True


class HistoricalSummaryOut(BaseModel):
    min_temp: float | None
    max_temp: float | None
    avg_temp: float | None
    total_records: int


class HistoricalChartPointOut(BaseModel):
    recorded_at: datetime.datetime
    temperature: float | None
    min_threshold: float | None
    max_threshold: float | None
    status: str


class HistoricalRecordsResponse(BaseModel):
    items: List[HistoricalRecordOut]
    page: int
    page_size: int
    total_pages: int
    summary: HistoricalSummaryOut
    chart_points: List[HistoricalChartPointOut] = Field(default_factory=list)

class EventoLog(BaseModel):
    ts: datetime.datetime
    tipo_evento: str
    username: Optional[str] = None
    id_sensor: Optional[str] = None
    detalle: str
    class Config: from_attributes = True

class ConfiguracionUpdate(BaseModel):
    timeout_desconexion: int = Field(..., ge=1, le=86400)
    silencio_alarmas: int = Field(..., ge=0, le=86400)
    sonido_alarma: bool
    sesion_inactividad: int = Field(..., ge=0, le=1440)
    retencion_conexiones: int = Field(..., ge=1, le=3650)
    retencion_auditoria: int = Field(..., ge=1, le=3650)
    retencion_accesos: int = Field(..., ge=1, le=3650)
    smtp_host: Optional[str] = Field(default=None, max_length=255)
    smtp_port: Optional[int] = Field(default=None, ge=1, le=65535)
    smtp_user: Optional[str] = Field(default=None, max_length=255)
    smtp_pass: Optional[str] = Field(default=None, max_length=255)
    smtp_from: Optional[str] = Field(default=None, max_length=255)
    smtp_tls: bool = False

class ConfiguracionGet(ConfiguracionUpdate):
    sonido_alarma: bool = True
    sesion_inactividad: int = 30

class RecoveryRequest(BaseModel):
    email: EmailStr

class RecoveryReset(BaseModel):
    token: str = Field(..., min_length=1, max_length=2048)
    new_password: str = Field(..., min_length=8, max_length=128)

# --- 5. Funciones Auxiliares ---
def create_recovery_token(email: str):
    # Token válido por 15 minutos solo para recuperación
    expire = datetime.datetime.now(datetime.timezone.utc) + timedelta(minutes=15)
    to_encode = {"sub": email, "scope": "recovery", "exp": expire}
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

def normalize_mac_address(raw: Optional[str], allow_empty: bool = False) -> Optional[str]:
    """Normaliza una MAC a formato AA:BB:CC:DD:EE:FF."""
    if raw is None or not str(raw).strip():
        if allow_empty:
            return None
        raise ValueError("MAC address requerida")
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", str(raw).strip())
    if len(cleaned) != 12:
        raise ValueError("Formato de MAC inválido. Use AA:BB:CC:DD:EE:FF")
    upper = cleaned.upper()
    return ":".join(upper[i:i + 2] for i in range(0, 12, 2))


def hardware_id_from_mac(mac_address: Optional[str]) -> Optional[str]:
    if not mac_address:
        return None
    hex12 = re.sub(r"[^0-9A-Fa-f]", "", mac_address).upper()
    return f"ESP32-{hex12[-6:]}" if len(hex12) >= 6 else None


def _extract_client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _record_node_event(
    db: Session,
    *,
    node_id: str,
    username: str,
    event_type: str,
    detail: str,
    reason: Optional[str] = None,
    old_mac_address: Optional[str] = None,
    new_mac_address: Optional[str] = None,
) -> NodeEvent:
    ev = NodeEvent(
        node_id=node_id,
        username=username,
        event_type=event_type,
        detail=detail,
        reason=reason,
        old_mac_address=old_mac_address,
        new_mac_address=new_mac_address,
    )
    db.add(ev)
    return ev


def _parse_pending_reading(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _pending_device_to_out(item: PendingDevice) -> PendingDeviceOut:
    return PendingDeviceOut(
        id=item.id,
        mac_address=item.mac_address,
        hardware_id=item.hardware_id,
        ip_address=item.ip_address,
        firmware_version=item.firmware_version,
        last_reading=_parse_pending_reading(item.last_reading),
        last_temperature=item.last_temperature,
        rssi=item.rssi,
        last_seen_at=item.last_seen_at,
        created_at=item.created_at,
    )


def _upsert_pending_device(
    db: Session,
    *,
    mac_address: str,
    hardware_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    firmware_version: Optional[str] = None,
    last_reading: Any = None,
    last_temperature: Optional[float] = None,
    rssi: Optional[int] = None,
) -> PendingDevice:
    now = datetime.datetime.now(datetime.timezone.utc)
    pending = db.query(PendingDevice).filter(PendingDevice.mac_address == mac_address).first()
    serialized = json.dumps(last_reading, default=str) if last_reading is not None else None
    if not pending:
        pending = PendingDevice(
            mac_address=mac_address,
            hardware_id=hardware_id or hardware_id_from_mac(mac_address),
            ip_address=ip_address,
            firmware_version=firmware_version,
            last_reading=serialized,
            last_temperature=last_temperature,
            rssi=rssi,
            last_seen_at=now,
            created_at=now,
        )
        db.add(pending)
    else:
        if hardware_id:
            pending.hardware_id = hardware_id
        if ip_address:
            pending.ip_address = ip_address
        if firmware_version:
            pending.firmware_version = firmware_version
        if serialized is not None:
            pending.last_reading = serialized
        if last_temperature is not None:
            pending.last_temperature = last_temperature
        if rssi is not None:
            pending.rssi = rssi
        pending.last_seen_at = now
    db.flush()
    return pending


def get_current_device(
    credentials: HTTPAuthorizationCredentials | None = Depends(device_bearer),
    db: Session = Depends(get_db),
):
    creds_exc = HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")
    if not credentials or credentials.scheme.lower() != "bearer":
        raise creds_exc
    identifier, separator, secret = credentials.credentials.partition(".")
    if not separator or not identifier or not secret:
        raise creds_exc
    filters = [Nodo.id == identifier, Nodo.hardware_id == identifier]
    try:
        norm_mac = normalize_mac_address(identifier, allow_empty=True)
    except ValueError:
        norm_mac = None
    if norm_mac:
        filters.append(Nodo.mac_address == norm_mac)
    # Serializa paquetes del mismo dispositivo y cambios de autorización.
    device = db.query(Nodo).filter(or_(*filters)).with_for_update().first()
    if not device or not device.is_active or device.estado != "ACTIVE" or not device.api_key_hash:
        raise creds_exc
    if not verify_password(secret, device.api_key_hash):
        raise creds_exc
    return device


def verify_password(plain_password, hashed_password):
    try:
        return password_hash.verify(plain_password, hashed_password)
    except (UnknownHashError, ValueError, TypeError):
        return False


def get_password_hash(password):
    return password_hash.hash(password)


def verify_and_upgrade_password(user, plain, db):
    try:
        valid, upgraded_hash = password_hash.verify_and_update(plain, user.hashed_password)
    except (UnknownHashError, ValueError, TypeError):
        return False
    if valid and upgraded_hash:
        user.hashed_password = upgraded_hash
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
    return valid

def validate_password_complexity(password: str):
    if len(password) < 8: raise HTTPException(400, "Mínimo 8 caracteres")
    if not re.search(r"[A-Z]", password): raise HTTPException(400, "Falta mayúscula")
    if not re.search(r"[0-9]", password): raise HTTPException(400, "Falta número")
    return password

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.datetime.now(datetime.timezone.utc) + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_user(db: Session, username: str):
    return db.query(Usuario).filter(Usuario.username == username).first()

async def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: Session = Depends(get_db)):
    creds_exc = HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas", {"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        scope = payload.get("scope")
        if username is None or scope not in (None, "access"): raise creds_exc
    except InvalidTokenError: raise creds_exc
    user = get_user(db, username)
    if user is None: raise creds_exc
    return user

async def get_current_active_user(current_user: Annotated[User, Depends(get_current_user)]):
    if not current_user.activo or current_user.rol == "System": raise HTTPException(400, "Usuario inactivo")
    return current_user

async def get_current_tecnico_user(current_user: Annotated[User, Depends(get_current_active_user)]):
    if current_user.rol not in ["Admin", "Supervisor", "Tecnico"]: raise HTTPException(403, "Permisos insuficientes")
    return current_user

async def get_current_supervisor_user(current_user: Annotated[User, Depends(get_current_active_user)]):
    if current_user.rol not in ["Admin", "Supervisor"]: raise HTTPException(403, "Permisos insuficientes")
    return current_user

async def get_current_admin_user(current_user: Annotated[User, Depends(get_current_active_user)]):
    if current_user.rol != "Admin": raise HTTPException(403, "Permisos insuficientes")
    return current_user

# --- TAREA ASÍNCRONA: Enviar Email ---
SMTP_PLACEHOLDER_MARKERS = (
    "placeholder",
    "changeme",
    "tu-email",
    "tu_email",
    "tu-correo",
    "tu_correo",
    "tu-app-password",
    "tu_app_password",
    "example.com",
)


def _is_missing_or_placeholder(value: Optional[str]) -> bool:
    if value is None:
        return True
    cleaned = str(value).strip()
    if not cleaned:
        return True
    if cleaned.startswith("<") and cleaned.endswith(">"):
        return True
    lowered = cleaned.lower()
    return any(marker in lowered for marker in SMTP_PLACEHOLDER_MARKERS)


def resolve_smtp_config(conf_dict: Optional[dict] = None) -> Optional[dict]:
    """Resuelve configuración SMTP desde DB con fallback a variables de entorno."""
    source = conf_dict or {}

    def pick(db_key: str, env_key: str, default: Optional[str] = None) -> Optional[str]:
        val = source.get(db_key)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
        env_val = os.getenv(env_key)
        if env_val is not None and env_val.strip() != "":
            return env_val.strip()
        return default

    host = pick("smtp_host", "SMTP_HOST")
    user = pick("smtp_user", "SMTP_USER")
    password = pick("smtp_pass", "SMTP_PASS")
    from_addr = pick("smtp_from", "SMTP_FROM") or user
    raw_port = pick("smtp_port", "SMTP_PORT", "587")
    raw_tls = source.get("smtp_tls")
    if raw_tls is None or str(raw_tls).strip() == "":
        raw_tls = os.getenv("SMTP_TLS", "true")

    if (
        _is_missing_or_placeholder(host)
        or _is_missing_or_placeholder(user)
        or _is_missing_or_placeholder(password)
        or _is_missing_or_placeholder(from_addr)
        or "@" not in from_addr
    ):
        return None

    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        logger.warning("Puerto SMTP inválido (%r); se omite envío de email.", raw_port)
        return None

    if not 1 <= port <= 65535:
        logger.warning("Puerto SMTP fuera de rango (%d); se omite envío de email.", port)
        return None

    starttls = str(raw_tls).strip().lower() in ("true", "1", "yes", "on")
    ssl_tls = port == 465 and not starttls

    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "from_addr": from_addr,
        "starttls": starttls,
        "ssl_tls": ssl_tls,
    }


async def enviar_email_alerta(conf_dict: dict, destinatarios: List[str], asunto: str, cuerpo: str):
    smtp = resolve_smtp_config(conf_dict)
    if not smtp or not destinatarios:
        logger.warning("SMTP no configurado o con placeholders; se omite envío de email.")
        return
    try:
        conf = ConnectionConfig(
            MAIL_USERNAME=smtp["user"],
            MAIL_PASSWORD=smtp["password"],
            MAIL_FROM=smtp["from_addr"],
            MAIL_PORT=smtp["port"],
            MAIL_SERVER=smtp["host"],
            MAIL_STARTTLS=smtp["starttls"],
            MAIL_SSL_TLS=smtp["ssl_tls"],
            USE_CREDENTIALS=True,
            VALIDATE_CERTS=True,
        )
        message = MessageSchema(
            subject=asunto,
            recipients=destinatarios,
            body=cuerpo,
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message)
        logger.info("Email enviado a %d destinatarios", len(destinatarios))
    except Exception:
        logger.exception("Error enviando email")

# --- TAREA PROGRAMADA: Limpieza de Datos ---
async def ejecutar_limpieza_diaria():
    logger.info("Ejecutando limpieza automática de datos")
    db = SessionLocal()
    try:
        # 1. Leer configuración
        configs = db.query(Configuracion).all()
        conf = {c.id: int(c.valor) for c in configs if c.valor and c.valor.isdigit()}
        
        # 2. Definir límites (días)
        dias_conex = conf.get("retencion_conexiones", 90)
        dias_audit = conf.get("retencion_auditoria", 365)
        dias_acceso = conf.get("retencion_accesos", 180)
        
        ahora = datetime.datetime.now(datetime.timezone.utc)

        # 3. Limpiar EVENTOS
        # Accesos (Login)
        fecha_acceso = ahora - timedelta(days=dias_acceso)
        db.query(Evento).filter(
            Evento.tipo_evento.in_(["LOGIN_EXITOSO", "LOGIN_FALLIDO"]),
            Evento.ts < fecha_acceso
        ).delete(synchronize_session=False)

        # Conexiones (Sensores)
        fecha_conex = ahora - timedelta(days=dias_conex)
        db.query(Evento).filter(
            Evento.tipo_evento.in_(["DESCONECTADO", "RECONECTADO"]),
            Evento.ts < fecha_conex
        ).delete(synchronize_session=False)

        # Auditoría (Resto)
        fecha_audit = ahora - timedelta(days=dias_audit)
        db.query(Evento).filter(
            Evento.tipo_evento.notin_(["LOGIN_EXITOSO", "LOGIN_FALLIDO", "DESCONECTADO", "RECONECTADO"]),
            Evento.ts < fecha_audit
        ).delete(synchronize_session=False)

        # 4. Limpiar LECTURAS (Crítico: Usamos 90 días por defecto para no saturar)
        # Se asume una retención prudente para las series temporales
        dias_lecturas = 90
        fecha_lecturas = ahora - timedelta(days=dias_lecturas)
        db.query(Lectura).filter(Lectura.ts < fecha_lecturas).delete(synchronize_session=False)

        db.commit()
        logger.info("Limpieza completada")
        
    except (SQLAlchemyError, ValueError):
        logger.exception("Error en limpieza diaria")
        db.rollback()
    finally:
        db.close()


# --- 6. Inicialización App ---
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "false").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title="HI-SENS API",
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response

WEB_PAGE_ROUTES = {
    "/": "login.html",
    "/panel": "index.html",
    "/alarmas": "alarmas.html",
    "/config": "config.html",
    "/forgot-password": "forgot-password.html",
    "/nodos": "nodos.html",
    "/perfil": "perfil.html",
    "/recover-password": "recover-password.html",
    "/registros": "registros.html",
    "/reset-password": "reset-password.html",
    "/usuarios": "usuarios.html",
}


def _register_web_routes(application: FastAPI) -> None:
    """Registra rutas limpias y redirecciones 301 desde URLs .html antes de /web."""
    for clean_path, filename in WEB_PAGE_ROUTES.items():
        file_path = str(WEB_DIR / filename)

        def make_page_handler(target_file: str):
            def serve_page():
                return FileResponse(target_file)
            return serve_page

        def make_redirect_handler(target_url: str):
            def redirect_legacy(request: Request):
                url = f"{target_url}?{request.url.query}" if request.url.query else target_url
                return RedirectResponse(url=url, status_code=301)
            return redirect_legacy

        application.add_api_route(
            clean_path,
            make_page_handler(file_path),
            methods=["GET"],
            include_in_schema=False,
        )
        for legacy_path in (f"/{filename}", f"/web/{filename}"):
            application.add_api_route(
                legacy_path,
                make_redirect_handler(clean_path),
                methods=["GET"],
                include_in_schema=False,
            )


_register_web_routes(app)
app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")

scheduler = AsyncIOScheduler(timezone="UTC")

def seed_database(db: Session):
    """
    Inicializa únicamente los datos mínimos necesarios del sistema.

    No crea nodos ni sensores de demostración.
    Los nodos reales deben registrarse mediante el flujo normal
    de alta/autorización de dispositivos.
    """

    # ---------------------------------------------------------
    # 1. Administrador inicial
    # ---------------------------------------------------------
    admin_exists = (
        db.query(Usuario)
        .filter(Usuario.username == "admin")
        .first()
    )

    if not admin_exists:
        initial_admin_password = os.getenv("INITIAL_ADMIN_PASSWORD")

        if not initial_admin_password:
            logger.warning(
                "INITIAL_ADMIN_PASSWORD no está configurada; "
                "se omite la creación del administrador inicial."
            )
        else:
            admin_user = Usuario(
                username="admin",
                nombre_completo="Administrador",
                email="admin@hospital.com",
                hashed_password=get_password_hash(initial_admin_password),
                rol="Admin",
                activo=True,
                force_password_change=False,
            )

            db.add(admin_user)
            db.flush()

            logger.info("Usuario administrador inicial creado.")

    # ---------------------------------------------------------
    # 2. Usuario interno del sistema
    # ---------------------------------------------------------
    system_user = (
        db.query(Usuario)
        .filter(Usuario.username == "Sistema")
        .first()
    )

    if not system_user:
        system_user = Usuario(
            username="Sistema",
            nombre_completo="Sistema Automático",
            email="sistema@hisens.local",

            # No representa una contraseña válida.
            # Este usuario nunca debe autenticarse.
            hashed_password="!",

            rol="System",
            activo=False,
            force_password_change=False,
        )

        db.add(system_user)
        db.flush()

        logger.info("Usuario interno Sistema creado.")

    # ---------------------------------------------------------
    # 3. Configuración inicial
    # ---------------------------------------------------------
    default_config = {
        "timeout_desconexion": "300",
        "silencio_alarmas": "60",
        "retencion_conexiones": "90",
        "retencion_auditoria": "365",
        "retencion_accesos": "180",
    }

    for config_id, default_value in default_config.items():
        exists = (
            db.query(Configuracion)
            .filter(Configuracion.id == config_id)
            .first()
        )

        if not exists:
            db.add(
                Configuracion(
                    id=config_id,
                    valor=default_value,
                )
            )

    db.commit()

    logger.info("Inicialización de base de datos completada.")

def _ensure_node_lifecycle_schema() -> None:
    """Agrega columnas nuevas de nodos en despliegues existentes si aún no corrió Alembic."""
    schema = inspect(engine)
    if not schema.has_table("nodos"):
        return
    existing_cols = {c["name"] for c in schema.get_columns("nodos")}
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "postgresql":
            statements = [
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS nombre_equipo VARCHAR",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS mac_address VARCHAR",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS hardware_id VARCHAR",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS min_threshold DOUBLE PRECISION",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS max_threshold DOUBLE PRECISION",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
                "ALTER TABLE nodos ADD COLUMN IF NOT EXISTS retired_at TIMESTAMPTZ",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_nodos_mac_address ON nodos (mac_address)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_nodos_hardware_id ON nodos (hardware_id)",
                "UPDATE nodos SET is_active = FALSE WHERE estado IN ('DISABLED', 'RETIRED') AND is_active = TRUE",
                "ALTER TABLE nodos DROP CONSTRAINT IF EXISTS ck_nodo_estado",
                "ALTER TABLE nodos ADD CONSTRAINT ck_nodo_estado CHECK (estado IN ('PENDING', 'ACTIVE', 'DISABLED', 'RETIRED'))",
            ]
            for stmt in statements:
                conn.execute(text(stmt))
        else:
            col_defs = {
                "nombre_equipo": "VARCHAR",
                "mac_address": "VARCHAR",
                "hardware_id": "VARCHAR",
                "min_threshold": "FLOAT",
                "max_threshold": "FLOAT",
                "is_active": "BOOLEAN NOT NULL DEFAULT 1",
                "retired_at": "DATETIME",
            }
            for col_name, col_type in col_defs.items():
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE nodos ADD COLUMN {col_name} {col_type}"))


@app.on_event("startup")
async def on_startup():
    # create_all solo inicializa una DB nueva; no migra esquemas existentes.
    schema = inspect(engine)
    if schema.has_table("lecturas"):
        columns = {c["name"]: c for c in schema.get_columns("lecturas")}
        if (not schema.has_table("telemetry_samples") or "sample_id" not in columns or
                not isinstance(columns.get("sequence", {}).get("type"), BigInteger)):
            raise RuntimeError("Migracion obligatoria: alembic -c backend/alembic.ini upgrade head")
    _ensure_node_lifecycle_schema()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        try:
            seed_database(db)
        except Exception:
            db.rollback()
            logger.exception("Error inicializando la base de datos")
            raise
    if not scheduler.running:
        scheduler.add_job(ejecutar_limpieza_diaria, 'interval', hours=24,
                          id="limpieza_diaria", replace_existing=True)
        scheduler.start()
        logger.info("Planificador de tareas iniciado")

@app.on_event("shutdown")
async def on_shutdown():
    if scheduler.running:
        scheduler.shutdown(wait=False)
    engine.dispose()


# --- ENDPOINTS ---

@app.get("/api/usuarios/me", response_model=User)
def read_users_me(current_user: Annotated[User, Depends(get_current_active_user)]):
    lista_areas = [s.area for s in current_user.suscripciones]
    return User(
        username=current_user.username,
        nombre_completo=current_user.nombre_completo,
        email=current_user.email,
        rol=current_user.rol,
        puesto=current_user.puesto,
        activo=current_user.activo,
        suscripciones=lista_areas
    )

@app.post("/api/token", response_model=TokenResponse)
async def login(request: Request, form_data: Annotated[OAuth2PasswordRequestForm, Depends()], db: Session = Depends(get_db)):
    user = get_user(db, form_data.username)
    if not user or not user.activo or user.rol == "System" or not verify_and_upgrade_password(user, form_data.password, db):
        try:
            ip = request.client.host if request.client else "Desconocida"
            db.add(Evento(tipo_evento="LOGIN_FALLIDO", username=form_data.username if user else None, detalle=f"IP: {ip}"))
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            logger.exception("Error registrando LOGIN_FALLIDO")
        raise HTTPException(401, "Credenciales inválidas")
    
    token = create_access_token({"sub": user.username})
    try:
        ip = request.client.host if request.client else "Desconocida"
        db.add(Evento(tipo_evento="LOGIN_EXITOSO", username=user.username, detalle=f"IP: {ip}"))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Error registrando LOGIN_EXITOSO")
    
    return {"access_token": token, "token_type": "bearer", "must_reset": user.force_password_change, "rol": user.rol}

@app.post("/api/usuarios/crear", response_model=User)
def create_user(d: UserCreateRequest, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    if not d.email or not d.email.strip() or "@" not in d.email:
        raise HTTPException(400, "Email inválido u obligatorio")
        
    validate_password_complexity(d.password)
    try:
        new_u = Usuario(
            username=d.username, 
            nombre_completo=d.nombre_completo, 
            email=d.email.strip(), 
            hashed_password=get_password_hash(d.password), 
            rol=d.rol, 
            puesto=d.puesto, 
            activo=True, 
            force_password_change=True
        )
        db.add(new_u)
        db.flush()
        for area in set(d.suscripciones): db.add(Suscripcion(username=new_u.username, area=area))
        db.add(Evento(tipo_evento="CREAR_USUARIO", username=u.username, detalle=f"Usuario {d.username} creado"))
        db.commit(); db.refresh(new_u)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Usuario o email ya existe")
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Error guardando usuario")
        raise HTTPException(500, "Error guardando usuario")
    
    lista_areas = [s.area for s in new_u.suscripciones]
    return User(
        username=new_u.username, nombre_completo=new_u.nombre_completo, email=new_u.email,
        rol=new_u.rol, puesto=new_u.puesto, activo=new_u.activo, suscripciones=lista_areas
    )

@app.put("/api/usuarios/editar/{username}", response_model=User)
def update_user(username: str, d: UserUpdateRequest, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    db_user = get_user(db, username)
    if not db_user: raise HTTPException(404, "No encontrado")
    
    if not d.email or not d.email.strip() or "@" not in d.email:
        raise HTTPException(400, "Email inválido")

    db_user.nombre_completo = d.nombre_completo
    db_user.email = d.email.strip()
    db_user.rol = d.rol
    db_user.puesto = d.puesto
    
    db_user.suscripciones = []
    for area in set(d.suscripciones):
        db_user.suscripciones.append(Suscripcion(area=area))
        
    db.add(Evento(tipo_evento="EDITAR_USUARIO", username=u.username, detalle=f"Usuario {username} editado"))
    try:
        db.commit(); db.refresh(db_user)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Email duplicado")
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Error guardando usuario")
        raise HTTPException(500, "Error guardando usuario")
    
    lista_areas = [s.area for s in db_user.suscripciones]
    return User(
        username=db_user.username, nombre_completo=db_user.nombre_completo, email=db_user.email,
        rol=db_user.rol, puesto=db_user.puesto, activo=db_user.activo, suscripciones=lista_areas
    )

@app.get("/api/usuarios/all", response_model=List[User])
def get_all_users(u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    users = db.query(Usuario).options(joinedload(Usuario.suscripciones)).all()
    return [
        User(username=usr.username, nombre_completo=usr.nombre_completo, email=usr.email, rol=usr.rol, puesto=usr.puesto, activo=usr.activo, suscripciones=[s.area for s in usr.suscripciones]) 
        for usr in users
    ]

@app.post("/api/usuarios/borrar", status_code=204)
def delete_user_verified(req: UserDeleteRequest, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    if not verify_password(req.admin_password, u.hashed_password): raise HTTPException(401, "Pass incorrecta")
    if u.username == req.username_to_delete: raise HTTPException(400, "No automorición")
    db_user = get_user(db, req.username_to_delete)
    if not db_user: raise HTTPException(404, "No encontrado")
    
    db.delete(db_user)
    db.add(Evento(tipo_evento="BORRAR_USUARIO", username=u.username, detalle=f"Usuario {req.username_to_delete} eliminado"))
    db.commit()

def _filter_nodes_by_status(query, status_filter: Optional[str]):
    if not status_filter or status_filter.lower() == "all":
        return query
    normalized = status_filter.strip().lower()
    if normalized == "active":
        return query.filter(Nodo.is_active == True, Nodo.estado == "ACTIVE")
    if normalized == "retired":
        return query.filter(or_(Nodo.is_active == False, Nodo.estado.in_(["RETIRED", "DISABLED"])))
    if normalized == "pending":
        return query.filter(Nodo.estado == "PENDING")
    raise HTTPException(400, "Filtro de estado inválido. Use active, retired, pending o all.")


def _validate_thresholds(min_val: Optional[float], max_val: Optional[float]) -> None:
    if min_val is not None and not math.isfinite(min_val):
        raise HTTPException(400, "Umbral mínimo inválido")
    if max_val is not None and not math.isfinite(max_val):
        raise HTTPException(400, "Umbral máximo inválido")
    if min_val is not None and max_val is not None and min_val >= max_val:
        raise HTTPException(400, "El umbral mínimo debe ser menor que el umbral máximo")


def _generate_unique_node_id(db: Session, nombre_equipo: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", nombre_equipo.strip()).strip("-").upper()[:16] or "NODO"
    for _ in range(10):
        candidate = f"{slug}-{secrets.token_hex(2).upper()}"
        if not db.query(Nodo.id).filter(Nodo.id == candidate).first():
            return candidate
    return f"NODO-{secrets.token_hex(4).upper()}"


def _sensor_defaults_from_pending(pending: Optional[PendingDevice], node_id: str, nombre_equipo: str,
                                  min_t: Optional[float], max_t: Optional[float]) -> list[NodeSensorInput]:
    if not pending or not pending.last_reading:
        return []
    parsed = _parse_pending_reading(pending.last_reading)
    raw_readings = []
    if isinstance(parsed, dict):
        if isinstance(parsed.get("readings"), list):
            raw_readings = parsed["readings"]
        elif parsed.get("temperature") is not None or parsed.get("value") is not None:
            raw_readings = [{"sensor_id": "temp_1", "type": "TEMPERATURE"}]
    elif isinstance(parsed, list):
        raw_readings = parsed
    sensors_out: list[NodeSensorInput] = []
    seen_ids: set[str] = set()
    for idx, r in enumerate(raw_readings, start=1):
        if not isinstance(r, dict):
            continue
        raw_sid = r.get("sensor_id") or r.get("rom") or f"sensor_{idx}"
        raw_type = r.get("type")
        if re.fullmatch(r"[0-9a-fA-F]{16}", str(raw_sid)):
            tipo, unidad = "Temperatura", "°C"
            sid = str(raw_sid).upper()
        else:
            tipo, unidad = SENSOR_TYPE_INFO.get(raw_type, ("Temperatura", "°C"))
            sid = str(raw_sid)
        if sid in seen_ids:
            continue
        seen_ids.add(sid)
        sensors_out.append(NodeSensorInput(
            sensor_id=sid,
            nombre_tarjeta=f"{nombre_equipo} - {tipo}" if len(raw_readings) > 1 else nombre_equipo,
            tipo=tipo,
            unidad=unidad,
            limite_bajo=min_t,
            limite_alto=max_t,
            visible=True,
        ))
    return sensors_out


@app.get("/api/nodos/all", response_model=List[NodoInfo])
def get_all_nodos(
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
    status: Optional[str] = None,
):
    query = db.query(Nodo).options(joinedload(Nodo.sensores))
    if u.rol != "Admin":
        areas_permitidas = [s.area for s in u.suscripciones]
        if not areas_permitidas:
            return []
        query = query.filter(Nodo.area.in_(areas_permitidas))
    query = _filter_nodes_by_status(query, status)
    return query.order_by(Nodo.id.asc()).all()


@app.get("/api/nodes", response_model=List[NodoInfo])
def list_nodes(
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
    status: Optional[str] = Query(default=None),
):
    query = db.query(Nodo).options(joinedload(Nodo.sensores))
    if u.rol != "Admin":
        areas_permitidas = [s.area for s in u.suscripciones]
        if not areas_permitidas:
            return []
        query = query.filter(Nodo.area.in_(areas_permitidas))
    query = _filter_nodes_by_status(query, status)
    return query.order_by(Nodo.id.asc()).all()


@app.get("/api/nodes/pending", response_model=List[PendingDeviceOut])
def list_pending_devices(
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
):
    rows = db.query(PendingDevice).order_by(PendingDevice.last_seen_at.desc()).all()
    return [_pending_device_to_out(r) for r in rows]


@app.delete("/api/nodes/pending/{pending_id}", status_code=204)
def dismiss_pending_device(
    pending_id: int,
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
):
    pending = db.query(PendingDevice).filter(PendingDevice.id == pending_id).first()
    if not pending:
        raise HTTPException(404, "Dispositivo pendiente no encontrado")
    db.delete(pending)
    db.commit()


@app.post("/api/nodes", response_model=NodeCreateResponse, status_code=201)
def create_or_approve_node(
    req: NodeCreateRequest,
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
):
    area_clean = req.area.strip()
    if not area_clean or area_clean in ("Pendiente", "Sin asignar"):
        raise HTTPException(400, "Asigne un sector/área válido.")
    nombre_clean = req.nombre_equipo.strip()
    if not nombre_clean:
        raise HTTPException(400, "El nombre del equipo es obligatorio.")
    _validate_thresholds(req.min_threshold, req.max_threshold)

    pending: Optional[PendingDevice] = None
    norm_mac: Optional[str] = None
    hw_id: Optional[str] = None
    fw_version: Optional[str] = None
    rssi_val: Optional[int] = None

    if req.pending_device_id is not None:
        pending = db.query(PendingDevice).filter(PendingDevice.id == req.pending_device_id).first()
        if not pending:
            raise HTTPException(404, "Dispositivo pendiente no encontrado")
        norm_mac = pending.mac_address
        hw_id = pending.hardware_id or hardware_id_from_mac(norm_mac)
        fw_version = pending.firmware_version
        rssi_val = pending.rssi
    elif req.mac_address and req.mac_address.strip():
        try:
            norm_mac = normalize_mac_address(req.mac_address)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        pending = db.query(PendingDevice).filter(PendingDevice.mac_address == norm_mac).first()
        hw_id = (pending.hardware_id if pending else None) or hardware_id_from_mac(norm_mac)
        if pending:
            fw_version = pending.firmware_version
            rssi_val = pending.rssi

    node_id = req.node_id.strip() if req.node_id and req.node_id.strip() else _generate_unique_node_id(db, nombre_clean)
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", node_id):
        raise HTTPException(400, "ID de nodo inválido (use 2-64 caracteres alfanuméricos, guion o guion bajo).")
    if db.query(Nodo).filter(Nodo.id == node_id).first():
        raise HTTPException(409, f"Ya existe un nodo con ID '{node_id}'")

    if norm_mac:
        conflict = db.query(Nodo).filter(
            or_(Nodo.mac_address == norm_mac, Nodo.hardware_id == hw_id)
        ).first()
        if conflict:
            raise HTTPException(409, f"La placa {norm_mac} ya está asociada al nodo {conflict.id}")

    secret = secrets.token_urlsafe(32)
    api_key = f"{node_id}.{secret}"
    now = datetime.datetime.now(datetime.timezone.utc)

    nodo = Nodo(
        id=node_id,
        nombre_equipo=nombre_clean,
        area=area_clean,
        direccion=req.direccion.strip() if req.direccion else None,
        piso=req.piso.strip() if req.piso else None,
        mac_address=norm_mac,
        hardware_id=hw_id,
        min_threshold=req.min_threshold,
        max_threshold=req.max_threshold,
        estado="ACTIVE",
        is_active=True,
        api_key_hash=password_hash.hash(secret),
        firmware_version=fw_version,
        rssi=rssi_val,
        last_seen=pending.last_seen_at if pending else None,
        registrado_en=now,
        autorizado_en=now,
    )
    db.add(nodo)
    db.flush()

    sensor_inputs = list(req.sensors)
    if not sensor_inputs and pending is not None:
        sensor_inputs = _sensor_defaults_from_pending(
            pending, node_id, nombre_clean, req.min_threshold, req.max_threshold
        )

    for idx, s_in in enumerate(sensor_inputs, start=1):
        raw_sid = (s_in.sensor_id or f"sensor_{idx}").strip()
        if re.fullmatch(r"[0-9a-fA-F]{16}", raw_sid):
            db_sid = raw_sid.upper()
        elif ":" in raw_sid:
            db_sid = raw_sid
        else:
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", raw_sid):
                raise HTTPException(400, f"ID de sensor inválido: {raw_sid}")
            db_sid = f"{node_id}:{raw_sid}"
        if db.query(Sensor).filter(Sensor.id == db_sid).first():
            raise HTTPException(409, f"El sensor '{db_sid}' ya existe en el sistema")
        low = s_in.limite_bajo if s_in.limite_bajo is not None else req.min_threshold
        high = s_in.limite_alto if s_in.limite_alto is not None else req.max_threshold
        _validate_thresholds(low, high)
        db.add(Sensor(
            id=db_sid,
            id_nodo=node_id,
            nombre_tarjeta=(s_in.nombre_tarjeta or f"{nombre_clean}").strip(),
            tipo=s_in.tipo or "Temperatura",
            unidad=s_in.unidad if s_in.unidad is not None else "°C",
            limite_bajo=low,
            limite_alto=high,
            visible=s_in.visible,
        ))

    if pending is not None:
        db.delete(pending)

    detail_mac = f" con placa MAC {norm_mac}" if norm_mac else " sin hardware asignado aún"
    _record_node_event(
        db,
        node_id=node_id,
        username=u.username,
        event_type="created",
        detail=f"Alta de nodo '{nombre_clean}' en sector '{area_clean}'{detail_mac}",
        new_mac_address=norm_mac,
    )
    db.add(Evento(tipo_evento="CREAR_NODO", username=u.username, detalle=f"Nodo {node_id} ({nombre_clean}) creado"))
    db.commit()
    db.refresh(nodo)
    return NodeCreateResponse(node=NodoInfo.model_validate(nodo), api_key=api_key)


@app.put("/api/nodes/{node_id}", response_model=NodoInfo)
def update_node_lifecycle(
    node_id: str,
    d: NodeUpdateRequest,
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
):
    nodo = db.query(Nodo).options(joinedload(Nodo.sensores)).filter(Nodo.id == node_id).first()
    if not nodo:
        raise HTTPException(404, "Nodo no encontrado")
    if not nodo.is_active or nodo.estado in ("RETIRED", "DISABLED"):
        raise HTTPException(409, "No se puede editar un nodo dado de baja")
    area_clean = d.area.strip()
    if not area_clean or area_clean in ("Pendiente", "Sin asignar"):
        raise HTTPException(400, "Asigne un sector/área válido.")
    _validate_thresholds(d.min_threshold, d.max_threshold)

    changes: list[str] = []
    if d.nombre_equipo is not None and d.nombre_equipo.strip() != (nodo.nombre_equipo or ""):
        nodo.nombre_equipo = d.nombre_equipo.strip() or None
        changes.append(f"equipo='{nodo.nombre_equipo}'")
    if area_clean != nodo.area:
        nodo.area = area_clean
        changes.append(f"sector='{area_clean}'")
    new_dir = d.direccion.strip() if d.direccion else None
    if new_dir != nodo.direccion:
        nodo.direccion = new_dir
        changes.append(f"ubicación='{new_dir or ''}'")
    new_piso = d.piso.strip() if d.piso else None
    if new_piso != nodo.piso:
        nodo.piso = new_piso
        changes.append(f"piso='{new_piso or ''}'")
    if d.min_threshold != nodo.min_threshold or d.max_threshold != nodo.max_threshold:
        nodo.min_threshold = d.min_threshold
        nodo.max_threshold = d.max_threshold
        changes.append(f"umbrales=[{d.min_threshold}, {d.max_threshold}]")
        if d.apply_thresholds_to_sensors:
            for s in nodo.sensores:
                if d.min_threshold is not None:
                    s.limite_bajo = d.min_threshold
                if d.max_threshold is not None:
                    s.limite_alto = d.max_threshold

    _record_node_event(
        db,
        node_id=nodo.id,
        username=u.username,
        event_type="updated",
        detail="Actualización de nodo" + (": " + ", ".join(changes) if changes else " (sin cambios)"),
    )
    db.add(Evento(tipo_evento="EDITAR_NODO", username=u.username, detalle=f"Nodo {node_id} editado"))
    db.commit()
    db.refresh(nodo)
    return NodoInfo.model_validate(nodo)


@app.post("/api/nodes/{node_id}/replace", response_model=NodeReplaceResponse)
def replace_node_hardware(
    node_id: str,
    req: NodeHardwareReplaceRequest,
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
):
    reason_clean = req.reason.strip()
    if len(reason_clean) < 3:
        raise HTTPException(400, "Debe indicar el motivo del reemplazo (mínimo 3 caracteres).")
    nodo = db.query(Nodo).filter(Nodo.id == node_id).with_for_update().first()
    if not nodo:
        raise HTTPException(404, "Nodo no encontrado")
    if not nodo.is_active or nodo.estado != "ACTIVE":
        raise HTTPException(409, "Solo se puede reemplazar el hardware de un nodo activo")

    pending: Optional[PendingDevice] = None
    if req.pending_device_id is not None:
        pending = db.query(PendingDevice).filter(PendingDevice.id == req.pending_device_id).first()
        if not pending:
            raise HTTPException(404, "Dispositivo pendiente no encontrado")
        new_mac = pending.mac_address
        new_hw_id = pending.hardware_id or hardware_id_from_mac(new_mac)
    else:
        try:
            new_mac = normalize_mac_address(req.new_mac_address)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        pending = db.query(PendingDevice).filter(PendingDevice.mac_address == new_mac).first()
        new_hw_id = (pending.hardware_id if pending else None) or hardware_id_from_mac(new_mac)

    if new_mac == nodo.mac_address:
        raise HTTPException(400, "La nueva MAC debe ser distinta a la placa actual")

    conflict = db.query(Nodo).filter(
        Nodo.id != nodo.id,
        or_(Nodo.mac_address == new_mac, Nodo.hardware_id == new_hw_id),
    ).first()
    if conflict:
        raise HTTPException(409, f"La placa {new_mac} ya está asignada al nodo {conflict.id}")

    old_mac = nodo.mac_address or nodo.hardware_id or "Sin hardware previo"
    secret = secrets.token_urlsafe(32)
    api_key = f"{nodo.id}.{secret}"
    now = datetime.datetime.now(datetime.timezone.utc)

    nodo.mac_address = new_mac
    nodo.hardware_id = new_hw_id
    nodo.api_key_hash = password_hash.hash(secret)
    nodo.autorizado_en = now
    if pending:
        if pending.firmware_version:
            nodo.firmware_version = pending.firmware_version
        if pending.rssi is not None:
            nodo.rssi = pending.rssi
        nodo.last_seen = pending.last_seen_at
        db.delete(pending)

    event = _record_node_event(
        db,
        node_id=nodo.id,
        username=u.username,
        event_type="hardware_replaced",
        detail=f"Reemplazo de placa MAC {old_mac} por {new_mac} - Motivo: {reason_clean}",
        reason=reason_clean,
        old_mac_address=old_mac,
        new_mac_address=new_mac,
    )
    db.add(Evento(
        tipo_evento="REEMPLAZO_NODO",
        username=u.username,
        detalle=f"Nodo {nodo.id}: placa {old_mac} reemplazada por {new_mac} ({reason_clean})",
    ))
    db.commit()
    db.refresh(event)
    return NodeReplaceResponse(
        status="ok",
        node_id=nodo.id,
        old_mac_address=old_mac,
        new_mac_address=new_mac,
        api_key=api_key,
        event=NodeEventOut.model_validate(event),
    )


@app.delete("/api/nodes/{node_id}")
def retire_node(
    node_id: str,
    u: Annotated[User, Depends(get_current_admin_user)],
    db: Session = Depends(get_db),
    payload: Optional[NodeRetireRequest] = Body(default=None),
    reason: Optional[str] = Query(default=None, max_length=500),
):
    try:
        # PostgreSQL no permite FOR UPDATE sobre el lado nullable de un LEFT JOIN.
        # Bloquear el nodo por su código string, sin joinedload de la colección.
        nodo = db.query(Nodo).filter(Nodo.id == node_id).with_for_update(of=Nodo).first()
        if not nodo:
            raise HTTPException(404, "Nodo no encontrado")
        if not nodo.is_active or nodo.estado in ("RETIRED", "DISABLED"):
            raise HTTPException(409, "El nodo ya fue dado de baja")

        effective_reason = ((payload.reason if payload else None) or reason or "").strip() or None
        old_mac = nodo.mac_address or nodo.hardware_id
        now = datetime.datetime.now(datetime.timezone.utc)

        nodo.is_active = False
        nodo.estado = "RETIRED"
        nodo.retired_at = now
        nodo.api_key_hash = None
        nodo.mac_address = None
        nodo.hardware_id = None

        for sensor in db.query(Sensor).filter(Sensor.id_nodo == node_id).with_for_update().all():
            sensor.alarm_state = "NORMAL"
            sensor.alarm_pending_since = None

        detail = f"Baja lógica del nodo (hardware revocado: {old_mac or 'N/A'})"
        if effective_reason:
            detail += f" - Motivo: {effective_reason}"

        _record_node_event(
            db,
            node_id=nodo.id,
            username=u.username,
            event_type="retired",
            detail=detail,
            reason=effective_reason,
            old_mac_address=old_mac,
        )
        db.add(Evento(
            tipo_evento="BAJA_NODO",
            username=u.username,
            detalle=f"Nodo {nodo.id} dado de baja lógica (historial conservado)",
        ))
        result = {
            "status": "retired",
            "node_id": node_id,
            "is_active": False,
            "retired_at": now.isoformat(),
        }
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Error dando de baja el nodo %s", node_id)
        raise HTTPException(500, "No se pudo dar de baja el nodo") from exc
    return result


@app.get("/api/nodes/{node_id}/events", response_model=List[NodeEventOut])
def get_node_events(
    node_id: str,
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
):
    nodo = db.query(Nodo).filter(Nodo.id == node_id).first()
    if not nodo:
        raise HTTPException(404, "Nodo no encontrado")
    if u.rol != "Admin" and nodo.area not in [s.area for s in u.suscripciones]:
        raise HTTPException(403, "Permisos insuficientes")
    events = (
        db.query(NodeEvent)
        .filter(NodeEvent.node_id == node_id)
        .order_by(NodeEvent.created_at.desc(), NodeEvent.id.desc())
        .all()
    )
    return [NodeEventOut.model_validate(e) for e in events]


@app.post("/api/nodos/crear")
def create_node(d: NodoCreate, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    if db.query(Nodo).filter(Nodo.id == d.id).first():
        raise HTTPException(400, "Existe")
    db.add(Nodo(id=d.id, nombre_equipo=d.id, area=d.area, direccion=d.direccion, piso=d.piso))
    _record_node_event(db, node_id=d.id, username=u.username, event_type="created", detail=f"Nodo {d.id} creado en {d.area}")
    db.add(Evento(tipo_evento="CREAR_NODO", username=u.username, detalle=f"Nodo {d.id} creado"))
    db.commit()
    return {"status": "ok"}


@app.put("/api/nodos/editar/{nid}")
def update_node(nid: str, d: NodoUpdate, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    n = db.query(Nodo).filter(Nodo.id == nid).first()
    if not n:
        raise HTTPException(404)
    if d.nombre_equipo is not None:
        n.nombre_equipo = d.nombre_equipo.strip() or n.nombre_equipo
    n.area, n.direccion, n.piso = d.area, d.direccion, d.piso
    if d.min_threshold is not None or d.max_threshold is not None:
        _validate_thresholds(d.min_threshold, d.max_threshold)
        n.min_threshold, n.max_threshold = d.min_threshold, d.max_threshold
    _record_node_event(db, node_id=nid, username=u.username, event_type="updated", detail=f"Nodo {nid} actualizado (sector: {d.area})")
    db.add(Evento(tipo_evento="EDITAR_NODO", username=u.username, detalle=f"Nodo {nid} editado"))
    db.commit()
    return {"id": n.id, "nombre_equipo": n.nombre_equipo, "area": n.area, "direccion": n.direccion,
            "piso": n.piso, "bateria": n.bateria}

@app.post("/api/sensores/crear")
def create_sensor(d: SensorCreate, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    if db.query(Sensor).filter(Sensor.id==d.id).first(): raise HTTPException(400, "Existe")
    # [NUEVO] Guardamos la Unidad
    db.add(Sensor(id=d.id, id_nodo=d.id_nodo, nombre_tarjeta=d.nombre_tarjeta, tipo=d.tipo, unidad=d.unidad, limite_alto=30, limite_bajo=0))
    db.add(Evento(tipo_evento="CREAR_SENSOR", username=u.username, detalle=f"Sensor {d.id} creado"))
    db.commit()
    return {"status":"ok"}

@app.post("/api/sensor/config/{sid}")
def update_sensor(sid: str, c: SensorConfig, u: Annotated[User, Depends(get_current_supervisor_user)], db: Session = Depends(get_db)):
    s = db.query(Sensor).options(joinedload(Sensor.nodo)).filter(Sensor.id == sid).first()
    if not s:
        raise HTTPException(404, "Sensor no encontrado")
    if not s.nodo or not s.nodo.is_active or s.nodo.estado in ("RETIRED", "DISABLED"):
        raise HTTPException(409, "No se puede configurar un sensor de un nodo dado de baja")
    if u.rol != "Admin" and s.nodo.area not in [sub.area for sub in u.suscripciones]:
        raise HTTPException(403, "Permisos insuficientes")
    _validate_thresholds(c.limite_bajo, c.limite_alto)
    if not math.isfinite(c.hysteresis):
        raise HTTPException(400, "Histéresis inválida")
    s.limite_alto, s.limite_bajo, s.visible = c.limite_alto, c.limite_bajo, c.visible
    s.alarm_delay_seconds, s.hysteresis = c.alarm_delay_seconds, c.hysteresis
    db.add(Evento(tipo_evento="CAMBIO_LIMITE", username=u.username, detalle=f"Sensor {sid} configurado"))
    db.commit()
    return {"status":"ok"}

@app.get("/api/sensores/estado-actual", response_model=List[SensorEstado])
def get_status(u: Annotated[User, Depends(get_current_active_user)], db: Session = Depends(get_db)):
    config_timeout = db.query(Configuracion).filter(Configuracion.id == "timeout_desconexion").first()
    timeout_limite = int(config_timeout.valor) if config_timeout and config_timeout.valor.isdigit() else 300
    
    query = text("SELECT DISTINCT ON (id_sensor) id_sensor, valor, ts, status FROM lecturas ORDER BY id_sensor, ts DESC, id DESC")
    raw = db.execute(query).fetchall()
    ultimos_datos = {row[0]: {"valor": row[1], "ts": row[2], "status": row[3]} for row in raw}
    
    sensores_query = db.query(Sensor).options(joinedload(Sensor.nodo)).join(Sensor.nodo).filter(
        Nodo.is_active == True,
        Nodo.estado == "ACTIVE",
    )
    if u.rol != "Admin":
        areas_permitidas = [sub.area for sub in u.suscripciones]
        if not areas_permitidas:
            return []
        sensores_query = sensores_query.filter(Nodo.area.in_(areas_permitidas))
    sensores = sensores_query.all()
    estado_final = []
    ahora = datetime.datetime.now(datetime.timezone.utc)
    
    for s in sensores:
        dato = ultimos_datos.get(s.id)
        esta_conectado = False
        valor_actual = None
        if dato:
            valor_actual = dato["valor"]
            fecha_dato = dato["ts"]
            if fecha_dato.tzinfo is None: fecha_dato = fecha_dato.replace(tzinfo=datetime.timezone.utc)
            if (ahora - fecha_dato).total_seconds() < timeout_limite:
                esta_conectado = True
        
        estado_final.append(SensorEstado(id=s.id, valor=valor_actual, bateria=s.nodo.bateria, conectado=esta_conectado,
                                         status=dato["status"] if dato else None,
                                         alarm_state=s.alarm_state, last_seen=s.nodo.last_seen))
    return estado_final

@app.get("/api/sensor/{sid}/historial", response_model=List[LecturaHistorial])
def get_hist(sid: str, u: Annotated[User, Depends(get_current_active_user)], db: Session = Depends(get_db)):
    sensor = db.query(Sensor).options(joinedload(Sensor.nodo)).filter(Sensor.id == sid).first()
    if not sensor:
        raise HTTPException(404, "Sensor no encontrado")
    if u.rol != "Admin" and (not sensor.nodo or sensor.nodo.area not in [sub.area for sub in u.suscripciones]):
        raise HTTPException(403, "Permisos insuficientes")
    t = datetime.datetime.now(datetime.timezone.utc) - timedelta(hours=1)
    return db.query(Lectura).filter(Lectura.id_sensor==sid, Lectura.ts >= t).order_by(Lectura.ts.asc()).all()

def _csv_safe(value: Any) -> str:
    text_val = "" if value is None else str(value)
    if text_val and text_val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text_val}"
    return text_val


def _apply_evento_date_filters(q, desde: Optional[str], hasta: Optional[str]):
    start_dt, _ = _parse_history_date(desde, is_end=False)
    end_dt, end_is_date_only = _parse_history_date(hasta, is_end=True)
    if start_dt is not None:
        q = q.filter(Evento.ts >= start_dt)
    if end_dt is not None:
        if end_is_date_only:
            q = q.filter(Evento.ts < end_dt)
        else:
            q = q.filter(Evento.ts <= end_dt)
    return q


def _filter_evento_by_user_areas(db: Session, q, u: User):
    if u.rol == "Admin":
        return q, True
    areas_permitidas = [sub.area for sub in u.suscripciones]
    if not areas_permitidas:
        return q, False
    allowed_sensor_ids = db.query(Sensor.id).join(Sensor.nodo).filter(Nodo.area.in_(areas_permitidas))
    return q.filter(Evento.id_sensor.in_(allowed_sensor_ids)), True


@app.get("/api/logs/accesos", response_model=List[EventoLog])
def logs_acc(u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db), desde: Optional[str]=None, hasta: Optional[str]=None, username: Optional[str]=None):
    q = _apply_evento_date_filters(
        db.query(Evento).filter(Evento.tipo_evento.in_(["LOGIN_EXITOSO", "LOGIN_FALLIDO"])),
        desde,
        hasta,
    )
    if username and username != "todos": q = q.filter(Evento.username == username)
    return q.order_by(Evento.ts.desc()).limit(200).all()

@app.get("/api/logs/auditoria", response_model=List[EventoLog])
def logs_audit(u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db), desde: Optional[str]=None, hasta: Optional[str]=None, username: Optional[str]=None, sensor_id: Optional[str]=None):
    q = _apply_evento_date_filters(
        db.query(Evento).filter(Evento.tipo_evento.notin_(["LOGIN_EXITOSO", "LOGIN_FALLIDO", "ALARMA_ALTA", "ALARMA_BAJA", "ALARMA_RECUPERADA", "DESCONECTADO", "RECONECTADO"])),
        desde,
        hasta,
    )
    if username and username != "todos": q = q.filter(Evento.username == username)
    if sensor_id and sensor_id != "todos": q = q.filter(Evento.id_sensor == sensor_id)
    return q.order_by(Evento.ts.desc()).limit(200).all()

@app.get("/api/logs/alarmas", response_model=List[EventoLog])
def logs_alarm(u: Annotated[User, Depends(get_current_tecnico_user)], db: Session = Depends(get_db), desde: Optional[str]=None, hasta: Optional[str]=None, sensor_id: Optional[str]=None):
    q = _apply_evento_date_filters(
        db.query(Evento).filter(Evento.tipo_evento.in_(["ALARMA_ALTA", "ALARMA_BAJA", "ALARMA_RECUPERADA"])),
        desde,
        hasta,
    )
    q, has_access = _filter_evento_by_user_areas(db, q, u)
    if not has_access:
        return []
    if sensor_id and sensor_id != "todos": q = q.filter(Evento.id_sensor == sensor_id)
    return q.order_by(Evento.ts.desc()).limit(200).all()

@app.get("/api/logs/conexiones", response_model=List[EventoLog])
def logs_conn(u: Annotated[User, Depends(get_current_tecnico_user)], db: Session = Depends(get_db), desde: Optional[str]=None, hasta: Optional[str]=None, sensor_id: Optional[str]=None):
    q = _apply_evento_date_filters(
        db.query(Evento).filter(Evento.tipo_evento.in_(["DESCONECTADO", "RECONECTADO"])),
        desde,
        hasta,
    )
    q, has_access = _filter_evento_by_user_areas(db, q, u)
    if not has_access:
        return []
    if sensor_id and sensor_id != "todos": q = q.filter(Evento.id_sensor == sensor_id)
    return q.order_by(Evento.ts.desc()).limit(200).all()

@app.get("/api/configuracion", response_model=ConfiguracionGet)
def get_conf(u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    items = db.query(Configuracion).all()
    d = {i.id: i.valor for i in items}
    if d.get("smtp_port") == "":
        d["smtp_port"] = None
    if d.get("smtp_pass"):
        d["smtp_pass"] = "********"
    return ConfiguracionGet(**d)

@app.put("/api/configuracion", response_model=ConfiguracionGet)
def upd_conf(c: ConfiguracionUpdate, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    d = c.model_dump()
    for k, v in d.items():
        if k == "smtp_pass" and (v is None or str(v).strip() == "" or re.fullmatch(r"[*•]+", str(v).strip())):
            continue
        val = "" if v is None else str(v)
        item = db.query(Configuracion).filter(Configuracion.id==k).first()
        if item: item.valor = val
        else: db.add(Configuracion(id=k, valor=val))
    db.commit()
    return get_conf(u, db)

@app.get("/api/exportar/{tipo_log}")
def exportar_csv(tipo_log: str, u: Annotated[User, Depends(get_current_active_user)], db: Session = Depends(get_db), desde: Optional[str] = None, hasta: Optional[str] = None, sensor_id: Optional[str] = None, username: Optional[str] = None):
    if tipo_log in ["auditoria", "accesos"] and u.rol != "Admin": raise HTTPException(403)
    if tipo_log in ["alarmas", "conexiones"] and u.rol not in ["Admin", "Supervisor", "Tecnico"]: raise HTTPException(403)

    q = db.query(Evento)
    if tipo_log == "alarmas": q = q.filter(Evento.tipo_evento.in_(["ALARMA_ALTA", "ALARMA_BAJA", "ALARMA_RECUPERADA"]))
    elif tipo_log == "conexiones": q = q.filter(Evento.tipo_evento.in_(["DESCONECTADO", "RECONECTADO"]))
    elif tipo_log == "auditoria": q = q.filter(Evento.tipo_evento.notin_(["LOGIN_EXITOSO", "LOGIN_FALLIDO", "ALARMA_ALTA", "ALARMA_BAJA", "ALARMA_RECUPERADA", "DESCONECTADO", "RECONECTADO"]))
    elif tipo_log == "accesos": q = q.filter(Evento.tipo_evento.in_(["LOGIN_EXITOSO", "LOGIN_FALLIDO"]))
    else: raise HTTPException(400)

    q = _apply_evento_date_filters(q, desde, hasta)
    has_access = True
    if tipo_log in ("alarmas", "conexiones"):
        q, has_access = _filter_evento_by_user_areas(db, q, u)
    if sensor_id and sensor_id != "todos": q = q.filter(Evento.id_sensor == sensor_id)
    if username and username != "todos": q = q.filter(Evento.username == username)
    
    resultados = q.order_by(Evento.ts.desc()).all() if has_access else []
    output = io.StringIO(); writer = csv.writer(output)
    writer.writerow(["Fecha", "Tipo", "Origen", "Detalle"])
    for r in resultados:
        writer.writerow([
            r.ts.strftime("%Y-%m-%d %H:%M:%S"),
            _csv_safe(r.tipo_evento),
            _csv_safe(r.id_sensor or r.username or "Sistema"),
            _csv_safe(r.detalle),
        ])
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=reporte_{tipo_log}.csv"})

@app.post("/api/usuarios/cambiar-password-propio")
def cambiar_password_propio(r: PasswordChangeRequest, u: Annotated[User, Depends(get_current_active_user)], db: Session = Depends(get_db)):
    validate_password_complexity(r.new_password)
    db_user = get_user(db, u.username)
    db_user.hashed_password = get_password_hash(r.new_password)
    db_user.force_password_change = False
    db.add(Evento(tipo_evento="CAMBIO_PASSWORD", username=u.username, detalle="Usuario cambió su propia contraseña"))
    db.commit()
    return {"status": "ok", "message": "Contraseña actualizada exitosamente."}


class NodeReplaceRequest(BaseModel):
    id_viejo: str
    id_nuevo: str

@app.post("/api/nodos/reemplazar")
def replace_node(req: NodeReplaceRequest, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    if req.id_viejo == req.id_nuevo:
        raise HTTPException(400, "Los nodos deben ser distintos")
    nodos = db.query(Nodo).filter(Nodo.id.in_([req.id_viejo, req.id_nuevo])).order_by(Nodo.id).with_for_update().all()
    por_id = {n.id: n for n in nodos}
    nodo_viejo, nodo_nuevo = por_id.get(req.id_viejo), por_id.get(req.id_nuevo)
    if not nodo_viejo or not nodo_nuevo:
        raise HTTPException(404, "Uno de los nodos no existe")
    if nodo_nuevo.estado != "PENDING":
        raise HTTPException(400, "El nodo nuevo debe estar en estado PENDING")
    for sensor in db.query(Sensor).filter(Sensor.id_nodo == req.id_viejo).all():
        sensor.id_nodo = req.id_nuevo
    nodo_nuevo.area = nodo_viejo.area
    nodo_nuevo.direccion = nodo_viejo.direccion
    nodo_nuevo.piso = nodo_viejo.piso
    # Conservamos el origen histórico de las lecturas y la credencial de cada nodo.
    # El nuevo sigue PENDING hasta autorizarlo mediante su endpoint.
    nodo_viejo.estado = "DISABLED"
    db.add(Evento(tipo_evento="REEMPLAZO_NODO", username=u.username, detalle=f"Nodo {req.id_viejo} reemplazado por {req.id_nuevo}"))
    db.commit()
    return {"status": "ok", "message": "Reemplazo exitoso. El historial se ha conservado."}

@app.post("/api/v1/devices/discover")
def discover_device(
    data: DeviceDiscoverRequest,
    x_bootstrap_key: str | None = Header(None),
    db: Session = Depends(get_db),
):
    if not DEVICE_BOOTSTRAP_KEY:
        raise HTTPException(503, "Discovery no configurado")
    if not x_bootstrap_key or not secrets.compare_digest(
        x_bootstrap_key.encode(), DEVICE_BOOTSTRAP_KEY.encode()
    ):
        raise HTTPException(401, "Credenciales inválidas")
    for attempt in range(2):
        created = False
        try:
            device = db.query(Nodo).filter(Nodo.id == data.id_nodo).with_for_update().first()
            if not device:
                created = True
                device = Nodo(id=data.id_nodo, estado="PENDING", area="Sin asignar",
                              direccion="Sin asignar", piso="Sin asignar")
                db.add(device)
                db.add(Evento(tipo_evento="NODO_DETECTADO", detalle=f"Nuevo hardware detectado: {data.id_nodo}"))
            device.last_seen = datetime.datetime.now(datetime.timezone.utc)
            for source, target in (("firmware", "firmware_version"), ("rssi", "rssi"),
                                   ("reset_reason", "reset_reason"), ("free_heap", "free_heap")):
                value = getattr(data, source)
                if value is not None:
                    setattr(device, target, value)
            response = {"device_id": device.id, "estado": device.estado}
            db.commit()
            return response
        except IntegrityError:
            db.rollback()
            # Reintenta una sola vez si otro discovery creó el mismo hardware.
            if not created or attempt or db.query(Nodo.id).filter(Nodo.id == data.id_nodo).first() is None:
                raise
        except Exception:
            db.rollback()
            raise


@app.post("/api/v1/devices/{nid}/authorize", response_model=NodeAuthorizeResponse)
def authorize_device(nid: str, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    try:
        device = db.query(Nodo).filter(Nodo.id == nid).with_for_update().first()
        if not device:
            raise HTTPException(404, "Nodo no encontrado")
        if device.estado != "PENDING":
            raise HTTPException(409, "El nodo debe estar en estado PENDING")
        if "." in nid:
            raise HTTPException(409, "El identificador de dispositivo no puede contener puntos")
        secret = secrets.token_urlsafe(32)
        api_key = f"{nid}.{secret}"
        # Las credenciales anteriores requieren reprovisionamiento en este prototipo.
        device.api_key_hash = password_hash.hash(secret)
        device.estado = "ACTIVE"
        device.is_active = True
        device.retired_at = None
        device.autorizado_en = datetime.datetime.now(datetime.timezone.utc)
        _record_node_event(
            db,
            node_id=nid,
            username=u.username,
            event_type="created",
            detail=f"Nodo {nid} autorizado/activado",
            new_mac_address=device.mac_address,
        )
        db.add(Evento(tipo_evento="NODO_AUTORIZADO", username=u.username, detalle=f"Nodo {nid} autorizado"))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return NodeAuthorizeResponse(device_id=nid, api_key=api_key)


@app.post("/api/v1/devices/{nid}/disable")
def disable_device(nid: str, u: Annotated[User, Depends(get_current_admin_user)], db: Session = Depends(get_db)):
    try:
        device = db.query(Nodo).options(joinedload(Nodo.sensores)).filter(Nodo.id == nid).with_for_update().first()
        if not device:
            raise HTTPException(404, "Nodo no encontrado")
        old_mac = device.mac_address or device.hardware_id
        now = datetime.datetime.now(datetime.timezone.utc)
        device.estado = "RETIRED"
        device.is_active = False
        device.retired_at = now
        device.api_key_hash = None
        device.mac_address = None
        device.hardware_id = None
        for sensor in device.sensores:
            sensor.alarm_state = "NORMAL"
            sensor.alarm_pending_since = None
        _record_node_event(
            db,
            node_id=nid,
            username=u.username,
            event_type="retired",
            detail=f"Baja lógica del nodo (hardware revocado: {old_mac or 'N/A'})",
            old_mac_address=old_mac,
        )
        db.add(Evento(tipo_evento="BAJA_NODO", username=u.username, detalle=f"Nodo {nid} dado de baja lógica"))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"status": "ok"}


def evaluate_alarm(sensor, valor, now):
    """Devuelve eventos solo en transiciones; pending distingue la dirección."""
    if not sensor.visible:
        return []
    events = []
    state = sensor.alarm_state or "NORMAL"
    high, low = sensor.limite_alto, sensor.limite_bajo
    hysteresis = sensor.hysteresis if sensor.hysteresis is not None else 0.5
    if state in ("ALTA", "BAJA"):
        recovered = (
            state == "ALTA" and high is not None and valor < high - hysteresis
        ) or (
            state == "BAJA" and low is not None and valor > low + hysteresis
        )
        if not recovered:
            return events
        sensor.alarm_state = state = "NORMAL"
        sensor.alarm_pending_since = None
        events.append(("ALARMA_RECUPERADA", f"Valor recuperado: {valor}{sensor.unidad or ''}"))

    direction = "ALTA" if high is not None and valor > high else (
        "BAJA" if low is not None and valor < low else None)
    if direction is None:
        sensor.alarm_state = "NORMAL"
        sensor.alarm_pending_since = None
        return events
    pending_state = f"PENDING_{direction}"
    if state != pending_state or sensor.alarm_pending_since is None:
        sensor.alarm_state = pending_state
        sensor.alarm_pending_since = now
    since = sensor.alarm_pending_since
    if since.tzinfo is None:
        since = since.replace(tzinfo=datetime.timezone.utc)
    delay = sensor.alarm_delay_seconds if sensor.alarm_delay_seconds is not None else 300
    if (now - since).total_seconds() >= delay:
        sensor.alarm_state = direction
        sensor.alarm_pending_since = None
        limit = high if direction == "ALTA" else low
        operator = ">" if direction == "ALTA" else "<"
        events.append((f"ALARMA_{direction}", f"Valor {valor}{sensor.unidad or ''} {operator} {limit}"))
    return events


def utc_time(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def sample_rejection(sample, sensors, device_id):
    if any(not isinstance(reading, ReadingIn) for reading in sample.readings):
        return "INVALID_READING"
    sensor_ids = [resolve_sensor_db_id(device_id, reading.sensor_id, reading.type) for reading in sample.readings]
    if len(set(sensor_ids)) != len(sensor_ids):
        return "DUPLICATE_ROM" if all(":" not in sid for sid in sensor_ids) else "DUPLICATE_SENSOR_ID"
    for reading, sensor_id in zip(sample.readings, sensor_ids):
        if reading.status == "OK":
            if reading.value is None or not math.isfinite(reading.value):
                return "INVALID_VALUE"
        elif reading.value is not None:
            return "ERROR_STATUS_REQUIRES_NULL"
        sensor = sensors.get(sensor_id)
        if sensor is not None and sensor.id_nodo != device_id:
            return "SENSOR_OWNERSHIP_CONFLICT"
    return None


async def get_telemetry_device_or_pending(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(device_bearer),
    db: Session = Depends(get_db),
) -> Optional[Nodo]:
    if credentials is not None:
        return get_current_device(credentials, db)
    try:
        body = await request.json()
    except Exception:
        body = None
    if isinstance(body, dict) and isinstance(body.get("mac_address"), str) and body.get("mac_address").strip():
        try:
            norm_mac = normalize_mac_address(body.get("mac_address"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        existing_active = db.query(Nodo).filter(
            Nodo.mac_address == norm_mac,
            Nodo.is_active == True,
            Nodo.estado == "ACTIVE",
        ).first()
        if existing_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")
        return None
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")


def _extract_last_reading_from_batch(data: TelemetryBatchRequest) -> tuple[Any, Optional[float]]:
    if not data.samples:
        return None, None
    last_sample = data.samples[-1]
    serialized_readings = []
    last_temp: Optional[float] = None
    for r in last_sample.readings:
        if isinstance(r, ReadingIn):
            item = {
                "sensor_id": r.sensor_id,
                "type": r.type,
                "value": r.value,
                "status": r.status,
            }
            serialized_readings.append(item)
            if last_temp is None and r.status == "OK" and r.value is not None and math.isfinite(r.value):
                last_temp = r.value
        elif isinstance(r, dict):
            serialized_readings.append(r)
            val = r.get("value")
            if last_temp is None and isinstance(val, (int, float)) and math.isfinite(val):
                last_temp = float(val)
    payload = {
        "sequence": last_sample.sequence,
        "measured_at": last_sample.measured_at.isoformat() if last_sample.measured_at else None,
        "readings": serialized_readings,
    }
    return payload, last_temp


@app.post("/api/v1/telemetry", response_model=TelemetryAck | PendingTelemetryResponse)
async def ingest(
    data: TelemetryBatchRequest,
    bg: BackgroundTasks,
    request: Request,
    device: Nodo | None = Depends(get_telemetry_device_or_pending),
    db: Session = Depends(get_db),
):
    if device is None:
        try:
            norm_mac = normalize_mac_address(data.mac_address)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        last_reading, last_temp = _extract_last_reading_from_batch(data)
        _upsert_pending_device(
            db,
            mac_address=norm_mac,
            hardware_id=data.hardware_id,
            ip_address=_extract_client_ip(request),
            firmware_version=data.firmware,
            last_reading=last_reading,
            last_temperature=last_temp,
            rssi=data.rssi,
        )
        db.commit()
        return JSONResponse(
            status_code=202,
            content={
                "status": "pending",
                "mac_address": norm_mac,
                "message": "Dispositivo registrado en lista de pendientes",
            },
        )
    device_id = device.id
    # Un conflicto concurrente uq_device_sequence revierte y reprocesa TODO el batch.
    # Los ACK y emails de la transaccion revertida nunca se publican.
    for attempt in range(2):
        ack = TelemetryAck()
        notifications = []
        try:
            if attempt:
                device = db.query(Nodo).filter(Nodo.id == device_id).with_for_update().one()
                if device.estado != "ACTIVE" or not device.api_key_hash:
                    raise HTTPException(401, "Credenciales inválidas")
            received_at = datetime.datetime.now(datetime.timezone.utc)
            device.last_seen = received_at
            device.firmware_version = data.firmware
            device.uptime = data.uptime
            device.reset_reason = data.reset_reason
            seen = set()
            for sample in data.samples:
                if sample.sequence in seen:
                    continue
                seen.add(sample.sequence)
                if db.query(TelemetrySample.id).filter_by(
                    device_id=device_id, sequence=sample.sequence).first():
                    ack.duplicate_sequences.append(sample.sequence)
                    continue
                # Valida toda la adquisicion antes de crear sensores, eventos o sample.
                sensor_ids = [resolve_sensor_db_id(device_id, reading.sensor_id, reading.type)
                              for reading in sample.readings if isinstance(reading, ReadingIn)]
                sensors = {sensor.id: sensor for sensor in db.query(Sensor).filter(
                    Sensor.id.in_(sensor_ids)).order_by(Sensor.id).with_for_update().all()}
                reason = sample_rejection(sample, sensors, device_id)
                if reason:
                    ack.rejected_sequences.append(RejectedSequence(sequence=sample.sequence, reason=reason))
                    continue
                measured_at = utc_time(sample.measured_at)
                event_time = measured_at or received_at
                acquisition = TelemetrySample(device_id=device_id, sequence=sample.sequence,
                                              measured_at=measured_at, received_at=received_at)
                db.add(acquisition)
                db.flush()
                for reading in sample.readings:
                    sensor_id = resolve_sensor_db_id(device_id, reading.sensor_id, reading.type)
                    sensor = sensors.get(sensor_id)
                    if sensor is None:
                        tipo, unidad = SENSOR_TYPE_INFO[reading.type]
                        sensor = Sensor(id=sensor_id, id_nodo=device_id, nombre_tarjeta=f"Nuevo {reading.sensor_id}",
                                        tipo=tipo, unidad=unidad, visible=False)
                        db.add(sensor)
                        db.flush()
                        db.add(Evento(tipo_evento="SENSOR_DETECTADO", id_sensor=sensor_id,
                                      detalle=f"Nuevo sensor {reading.sensor_id} en {device_id}"))
                    previous = db.query(Lectura.status).filter(Lectura.id_sensor == sensor_id).order_by(
                        Lectura.ts.desc(), Lectura.id.desc()).first()
                    previous_status = previous[0] if previous else None
                    transition = None
                    if previous_status == "OK" and reading.status == "SENSOR_DISCONNECTED":
                        transition = "DESCONECTADO"
                    elif previous_status == "SENSOR_DISCONNECTED" and reading.status == "OK":
                        transition = "RECONECTADO"
                    if transition:
                        db.add(Evento(tipo_evento=transition, id_sensor=sensor_id, ts=event_time,
                                      detalle=f"Estado de sonda: {reading.status}"))
                    value = None
                    if reading.status == "OK":
                        value = reading.value + (sensor.calibration_offset or 0)
                        if sensor.limite_alto is not None and value > sensor.limite_alto:
                            hist_status = "Alerta Alta"
                        elif sensor.limite_bajo is not None and value < sensor.limite_bajo:
                            hist_status = "Alerta Baja"
                        else:
                            hist_status = "Normal"
                        for event_type, message in evaluate_alarm(sensor, value, event_time):
                            db.add(Evento(tipo_evento=event_type, id_sensor=sensor_id, ts=event_time, detalle=message))
                            notifications.append((sensor.nombre_tarjeta, event_type, message))
                    else:
                        hist_status = "Error Sensor"
                        if (sensor.alarm_state or "NORMAL").startswith("PENDING_"):
                            sensor.alarm_state = "NORMAL"
                            sensor.alarm_pending_since = None
                    db.add(Lectura(id_nodo=device_id, sequence=sample.sequence, sample_id=acquisition.id,
                                   id_sensor=sensor_id, valor=value, measured_at=measured_at, status=reading.status))
                    db.add(HistoricalMeasurement(
                        node_id=device_id,
                        sensor_id=sensor_id,
                        temperature=value,
                        status=hist_status,
                        min_threshold=sensor.limite_bajo,
                        max_threshold=sensor.limite_alto,
                        recorded_at=event_time,
                    ))
                # Hace visibles las lecturas anteriores del mismo batch (autoflush=False).
                db.flush()
                ack.accepted_sequences.append(sample.sequence)
            conf_dict, emails = {}, []
            if notifications:
                conf_dict = {c.id: c.valor for c in db.query(Configuracion).all()}
                if resolve_smtp_config(conf_dict):
                    users = db.query(Usuario).filter(
                        Usuario.rol.in_(["Admin", "Supervisor"]), Usuario.activo == True).all()
                    emails = [user.email for user in users if user.email and "@" in user.email]
            db.commit()
            break
        except IntegrityError as exc:
            db.rollback()
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_device_sequence" and not attempt:
                # Reconsulta en la nueva transaccion y clasifica los ya persistidos como duplicates.
                continue
            logger.exception("Error de integridad procesando batch de telemetria")
            raise HTTPException(500, "Error procesando telemetria") from exc
        except HTTPException:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            logger.exception("Error procesando batch de telemetria")
            raise HTTPException(500, "Error procesando telemetria") from exc
    if emails:
        for name, event_type, message in notifications:
            html = f"<h2>{escape(event_type)}</h2><p>Sensor: {escape(name)}</p><p>{escape(message)}</p>"
            bg.add_task(enviar_email_alerta, conf_dict, emails, f"Alerta: {name}", html)
    return ack


@app.post("/api/telemetry")
async def ingest_flexible_telemetry(
    request: Request,
    bg: BackgroundTasks,
    credentials: HTTPAuthorizationCredentials | None = Depends(device_bearer),
    db: Session = Depends(get_db),
):
    """Endpoint de telemetría con auto-descubrimiento automático en pending_devices para MACs no registradas."""
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "JSON inválido") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "Se esperaba un objeto JSON")

    if credentials is not None:
        device = get_current_device(credentials, db)
        if isinstance(body.get("samples"), list) and body.get("samples"):
            try:
                batch = TelemetryBatchRequest.model_validate(body)
            except ValidationError as exc:
                raise HTTPException(422, detail=json.loads(exc.json())) from exc
            return await ingest(data=batch, bg=bg, request=request, device=device, db=db)
        # Payload simple autenticado {temperature, sensor_id, ...}
        temp_val = body.get("temperature") if body.get("temperature") is not None else body.get("value")
        if temp_val is None or isinstance(temp_val, bool) or not isinstance(temp_val, (int, float)) or not math.isfinite(temp_val):
            raise HTTPException(422, "Lectura inválida")
        now = datetime.datetime.now(datetime.timezone.utc)
        raw_sid_val = body.get("sensor_id") or body.get("rom") or "temp_1"
        if not isinstance(raw_sid_val, str):
            raise HTTPException(422, "ID de sensor inválido")
        raw_sid = raw_sid_val.strip()
        try:
            sensor_id = resolve_sensor_db_id(device.id, raw_sid, "TEMPERATURE")
        except ValueError as exc:
            raise HTTPException(422, "ID de sensor inválido") from exc
        raw_seq = body.get("sequence")
        if raw_seq is None:
            seq = int(now.timestamp() * 1000)
        elif isinstance(raw_seq, bool) or not isinstance(raw_seq, int) or raw_seq < 0 or raw_seq > 9223372036854775807:
            raise HTTPException(422, "Sequence inválido")
        else:
            seq = raw_seq
        sensor = db.query(Sensor).filter(Sensor.id == sensor_id).first()
        if sensor is None:
            sensor = Sensor(
                id=sensor_id,
                id_nodo=device.id,
                nombre_tarjeta=device.nombre_equipo or f"Sensor {raw_sid}",
                tipo="Temperatura",
                unidad="°C",
                limite_bajo=device.min_threshold,
                limite_alto=device.max_threshold,
                visible=True,
            )
            db.add(sensor)
            db.flush()
        elif sensor.id_nodo != device.id:
            raise HTTPException(409, "Conflicto de propiedad de sensor")
        value = float(temp_val) + (sensor.calibration_offset or 0)
        if sensor.limite_alto is not None and value > sensor.limite_alto:
            hist_status = "Alerta Alta"
        elif sensor.limite_bajo is not None and value < sensor.limite_bajo:
            hist_status = "Alerta Baja"
        else:
            hist_status = "Normal"
        acq = TelemetrySample(device_id=device.id, sequence=seq, measured_at=now, received_at=now)
        db.add(acq)
        db.flush()
        db.add(Lectura(id_nodo=device.id, sequence=seq, sample_id=acq.id, id_sensor=sensor_id,
                       valor=value, measured_at=now, status="OK"))
        db.add(HistoricalMeasurement(
            node_id=device.id, sensor_id=sensor_id, temperature=value, status=hist_status,
            min_threshold=sensor.limite_bajo, max_threshold=sensor.limite_alto, recorded_at=now,
        ))
        device.last_seen = now
        if body.get("firmware"):
            device.firmware_version = str(body["firmware"])
        if isinstance(body.get("rssi"), int):
            device.rssi = body["rssi"]
        for event_type, message in evaluate_alarm(sensor, value, now):
            db.add(Evento(tipo_evento=event_type, id_sensor=sensor_id, ts=now, detalle=message))
        db.commit()
        return {"status": "ok", "node_id": device.id, "sequence": seq}

    raw_mac = body.get("mac_address")
    if not isinstance(raw_mac, str) or not raw_mac.strip():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")
    try:
        norm_mac = normalize_mac_address(raw_mac)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    existing_active = db.query(Nodo).filter(
        Nodo.mac_address == norm_mac,
        Nodo.is_active == True,
        Nodo.estado == "ACTIVE",
    ).first()
    if existing_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")

    last_temp: Optional[float] = None
    for key in ("temperature", "temp", "value"):
        if isinstance(body.get(key), (int, float)) and math.isfinite(body[key]):
            last_temp = float(body[key])
            break
    if last_temp is None and isinstance(body.get("samples"), list) and body["samples"]:
        last_s = body["samples"][-1]
        if isinstance(last_s, dict) and isinstance(last_s.get("readings"), list):
            for r in last_s["readings"]:
                if isinstance(r, dict) and isinstance(r.get("value"), (int, float)) and math.isfinite(r["value"]):
                    last_temp = float(r["value"])
                    break
    elif last_temp is None and isinstance(body.get("readings"), list):
        for r in body["readings"]:
            if isinstance(r, dict) and isinstance(r.get("value"), (int, float)) and math.isfinite(r["value"]):
                last_temp = float(r["value"])
                break

    ip_addr = str(body.get("ip")).strip() if body.get("ip") else _extract_client_ip(request)
    _upsert_pending_device(
        db,
        mac_address=norm_mac,
        hardware_id=str(body["hardware_id"]) if body.get("hardware_id") else None,
        ip_address=ip_addr,
        firmware_version=str(body["firmware"]) if body.get("firmware") else None,
        last_reading=body.get("samples")[-1] if isinstance(body.get("samples"), list) and body["samples"] else body,
        last_temperature=last_temp,
        rssi=body["rssi"] if isinstance(body.get("rssi"), int) else None,
    )
    db.commit()
    return JSONResponse(
        status_code=202,
        content={
            "status": "pending",
            "mac_address": norm_mac,
            "message": "Dispositivo guardado en lista de pendientes sin activar alarmas.",
        },
    )

@app.post("/api/password-recovery/request")
async def request_password_recovery(
    r: RecoveryRequest, 
    background_tasks: BackgroundTasks, 
    request: Request,
    db: Session = Depends(get_db)
):
    # 1. Buscar usuario por email
    user = db.query(Usuario).filter(Usuario.email == r.email).first()
    
    # Por seguridad, si no existe no damos error 404, pero tampoco enviamos nada.
    # (Opcional: puedes lanzar 404 si prefieres usabilidad sobre seguridad estricta)
    if not user or not user.activo:
        # Simulamos éxito para no revelar usuarios
        return {"message": "Si el email existe, se enviaron las instrucciones."}

    # 2. Generar Token
    token = create_recovery_token(user.email)
    
    # 3. Construir Link (Prioriza PUBLIC_BASE_URL para evitar Host Header Injection)
    configured_base_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured_base_url:
        base_url = configured_base_url
    else:
        base_url = str(request.base_url).rstrip("/")
        if base_url.startswith("http://") and request.headers.get("x-forwarded-proto", "").lower() == "https":
            base_url = "https://" + base_url[len("http://"):]
    link = f"{base_url}/recover-password?token={token}"
    
    # 4. Enviar Email
    configs = db.query(Configuracion).all()
    conf_dict = {c.id: c.valor for c in configs}
    
    if resolve_smtp_config(conf_dict):
        html = f"""
        <div style="font-family: Arial; padding: 20px; border: 1px solid #ccc; border-radius: 8px;">
            <h2 style="color: #0056b3;">Recuperación de Contraseña</h2>
            <p>Hola <strong>{escape(user.nombre_completo or user.username)}</strong>,</p>
            <p>Recibimos una solicitud para restablecer tu contraseña en HI-SENS.</p>
            <p>Haz clic en el siguiente botón para crear una nueva clave:</p>
            <a href="{link}" style="background: #007bff; color: white; padding: 12px 24px; text-decoration: none; border-radius: 5px; display: inline-block;">Restablecer Contraseña</a>
            <p><small>Este enlace expirará en 15 minutos.</small></p>
            <p><small>Si no solicitaste esto, ignora este correo.</small></p>
        </div>
        """
        background_tasks.add_task(enviar_email_alerta, conf_dict, [user.email], "Restablecer Contraseña - HI SENS", html)
    
    return {"message": "Si el email existe, se enviaron las instrucciones."}

@app.post("/api/password-recovery/reset")
def reset_password_with_token(r: RecoveryReset, db: Session = Depends(get_db)):
    # 1. Validar nueva contraseña
    validate_password_complexity(r.new_password)
    
    # 2. Decodificar y validar token
    try:
        payload = jwt.decode(r.token, SECRET_KEY, algorithms=[ALGORITHM])
        email = payload.get("sub")
        scope = payload.get("scope")
        if not email or scope != "recovery":
            raise HTTPException(400, "Token inválido")
    except InvalidTokenError:
        raise HTTPException(400, "El enlace ha expirado o es inválido.")
    
    # 3. Actualizar usuario
    user = db.query(Usuario).filter(Usuario.email == email).first()
    if not user or not user.activo or user.rol == "System":
        raise HTTPException(400, "Usuario inválido o inactivo")
        
    user.hashed_password = get_password_hash(r.new_password)
    # Ya no necesita cambiarla obligatoriamente
    user.force_password_change = False 
    
    db.add(Evento(tipo_evento="RESET_PASSWORD", username=user.username, detalle="Recuperación por email exitosa"))
    db.commit()
    
    return {"message": "Contraseña actualizada correctamente."}


def _sanitize_filename_part(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_") or "datos"


def _verify_node_sensor_access(db: Session, u: User, node_id: str, sensor_id: str) -> tuple[Nodo, Sensor]:
    nodo = db.query(Nodo).filter(Nodo.id == node_id).first()
    if not nodo:
        raise HTTPException(404, "Nodo no encontrado")
    if u.rol != "Admin" and nodo.area not in [s.area for s in u.suscripciones]:
        raise HTTPException(403, "Permisos insuficientes")
    sensor = db.query(Sensor).filter(Sensor.id == sensor_id, Sensor.id_nodo == node_id).first()
    if not sensor:
        raise HTTPException(404, "Sensor no encontrado para el nodo especificado")
    return nodo, sensor


def _parse_history_date(raw: Optional[str], is_end: bool) -> tuple[Optional[datetime.datetime], bool]:
    """Devuelve (datetime_utc, es_solo_fecha) para filtrar rangos inclusivos."""
    if not raw or not raw.strip():
        return None, False
    cleaned = raw.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
            parsed_date = datetime.date.fromisoformat(cleaned)
            dt = datetime.datetime.combine(parsed_date, datetime.time.min, tzinfo=datetime.timezone.utc)
            if is_end:
                dt += timedelta(days=1)
            return dt, True
        return utc_time(datetime.datetime.fromisoformat(cleaned)), False
    except ValueError as exc:
        raise HTTPException(400, "Formato de fecha inválido. Use YYYY-MM-DD o ISO-8601.") from exc


def _build_history_query(
    db: Session,
    node_id: str,
    sensor_id: str,
    start_date: Optional[str],
    end_date: Optional[str],
    status_filter: Optional[str],
):
    query = db.query(HistoricalMeasurement).filter(
        HistoricalMeasurement.node_id == node_id,
        HistoricalMeasurement.sensor_id == sensor_id,
    )
    start_dt, _ = _parse_history_date(start_date, is_end=False)
    end_dt, end_is_date_only = _parse_history_date(end_date, is_end=True)
    if start_dt is not None:
        query = query.filter(HistoricalMeasurement.recorded_at >= start_dt)
    if end_dt is not None:
        if end_is_date_only:
            query = query.filter(HistoricalMeasurement.recorded_at < end_dt)
        else:
            query = query.filter(HistoricalMeasurement.recorded_at <= end_dt)
    normalized_status = (status_filter or "").strip()
    if normalized_status and normalized_status.lower() != "todos":
        if normalized_status.lower() == "alerta":
            query = query.filter(HistoricalMeasurement.status.in_(["Alerta Alta", "Alerta Baja"]))
        else:
            query = query.filter(HistoricalMeasurement.status == normalized_status)
    return query


def _compute_history_summary(query) -> HistoricalSummaryOut:
    min_t, max_t, avg_t, total = query.with_entities(
        func.min(HistoricalMeasurement.temperature),
        func.max(HistoricalMeasurement.temperature),
        func.avg(HistoricalMeasurement.temperature),
        func.count(HistoricalMeasurement.id),
    ).one()
    return HistoricalSummaryOut(
        min_temp=round(float(min_t), 2) if min_t is not None else None,
        max_temp=round(float(max_t), 2) if max_t is not None else None,
        avg_temp=round(float(avg_t), 2) if avg_t is not None else None,
        total_records=int(total or 0),
    )


def _format_recorded_at(dt: Optional[datetime.datetime]) -> str:
    if dt is None:
        return ""
    dt_utc = utc_time(dt)
    return dt_utc.strftime("%Y-%m-%d %H:%M:%S UTC")


def _format_num(value: Optional[float]) -> str:
    return f"{value:.2f}" if value is not None else "--"


@app.get("/api/records/history", response_model=HistoricalRecordsResponse)
def get_records_history(
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
    node_id: str = Query(..., min_length=1),
    sensor_id: str = Query(..., min_length=1),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=500),
):
    _verify_node_sensor_access(db, u, node_id, sensor_id)
    base_query = _build_history_query(db, node_id, sensor_id, start_date, end_date, status)
    summary = _compute_history_summary(base_query)
    total_pages = math.ceil(summary.total_records / page_size) if summary.total_records > 0 else 0
    items = (
        base_query.order_by(HistoricalMeasurement.recorded_at.desc(), HistoricalMeasurement.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    chart_points: list[HistoricalChartPointOut] = []
    if summary.total_records > 0:
        max_chart_points = 1000
        step = max(1, math.ceil(summary.total_records / max_chart_points))
        chrono_query = base_query.with_entities(
            HistoricalMeasurement.recorded_at,
            HistoricalMeasurement.temperature,
            HistoricalMeasurement.min_threshold,
            HistoricalMeasurement.max_threshold,
            HistoricalMeasurement.status,
        ).order_by(HistoricalMeasurement.recorded_at.asc(), HistoricalMeasurement.id.asc())
        last_row = None
        last_included_idx = -1
        for idx, row in enumerate(chrono_query.yield_per(2000)):
            last_row = row
            if idx % step == 0:
                last_included_idx = idx
                chart_points.append(HistoricalChartPointOut(
                    recorded_at=row[0],
                    temperature=row[1],
                    min_threshold=row[2],
                    max_threshold=row[3],
                    status=row[4],
                ))
        if last_row is not None and last_included_idx != summary.total_records - 1:
            chart_points.append(HistoricalChartPointOut(
                recorded_at=last_row[0],
                temperature=last_row[1],
                min_threshold=last_row[2],
                max_threshold=last_row[3],
                status=last_row[4],
            ))

    return HistoricalRecordsResponse(
        items=items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        summary=summary,
        chart_points=chart_points,
    )


@app.get("/api/records/export/csv")
def export_records_csv(
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
    node_id: str = Query(..., min_length=1),
    sensor_id: str = Query(..., min_length=1),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    status: Optional[str] = None,
):
    _, sensor = _verify_node_sensor_access(db, u, node_id, sensor_id)
    base_query = _build_history_query(db, node_id, sensor_id, start_date, end_date, status)
    sensor_label = f"{sensor.nombre_tarjeta} ({sensor.id})" if sensor.nombre_tarjeta else sensor.id

    def csv_stream():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        buffer.write("\ufeff")
        writer.writerow([
            "Fecha y Hora",
            "Nodo",
            "Sensor",
            "Temperatura (°C)",
            "Estado",
            "Umbral Min (°C)",
            "Umbral Max (°C)",
        ])
        yield buffer.getvalue().encode("utf-8")
        buffer.seek(0)
        buffer.truncate(0)

        ordered = base_query.order_by(HistoricalMeasurement.recorded_at.desc(), HistoricalMeasurement.id.desc())
        for idx, rec in enumerate(ordered.yield_per(1000), start=1):
            writer.writerow([
                _format_recorded_at(rec.recorded_at),
                _csv_safe(rec.node_id),
                _csv_safe(sensor_label),
                f"{rec.temperature:.2f}" if rec.temperature is not None else "",
                _csv_safe(rec.status),
                f"{rec.min_threshold:.2f}" if rec.min_threshold is not None else "",
                f"{rec.max_threshold:.2f}" if rec.max_threshold is not None else "",
            ])
            if idx % 500 == 0:
                yield buffer.getvalue().encode("utf-8")
                buffer.seek(0)
                buffer.truncate(0)
        leftover = buffer.getvalue()
        if leftover:
            yield leftover.encode("utf-8")

    filename = f"historial_{_sanitize_filename_part(node_id)}_{_sanitize_filename_part(sensor_id)}.csv"
    return StreamingResponse(
        csv_stream(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/records/export/pdf")
def export_records_pdf(
    u: Annotated[User, Depends(get_current_active_user)],
    db: Session = Depends(get_db),
    node_id: str = Query(..., min_length=1),
    sensor_id: str = Query(..., min_length=1),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    status: Optional[str] = None,
):
    nodo, sensor = _verify_node_sensor_access(db, u, node_id, sensor_id)
    base_query = _build_history_query(db, node_id, sensor_id, start_date, end_date, status)
    summary = _compute_history_summary(base_query)

    pdf_buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        pdf_buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"HI-SENS Reporte {node_id} - {sensor_id}",
    )
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph("<b>HI-SENS — Reporte Técnico de Mediciones Históricas</b>", styles["Title"]))
    elements.append(Spacer(1, 4 * mm))

    ubicacion = " - ".join(part for part in (nodo.area, nodo.direccion, nodo.piso) if part) or "Sin ubicación"
    rango_texto = f"{start_date or 'Inicio'} hasta {end_date or 'Actualidad'}"
    estado_texto = status if status and status.lower() != "todos" else "Todos"
    generado_texto = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    meta_rows = [
        ["Nodo:", f"{nodo.id} ({ubicacion})", "Sensor:", f"{sensor.nombre_tarjeta or sensor.id} [{sensor.id}]"],
        ["Tipo / Unidad:", f"{sensor.tipo} ({sensor.unidad or '°C'})", "Estado filtro:", estado_texto],
        ["Rango de fechas:", rango_texto, "Generado:", generado_texto],
    ]
    meta_table = Table(meta_rows, colWidths=[30 * mm, 64 * mm, 26 * mm, 62 * mm])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef4fb")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#eef4fb")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cfd8e3")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(meta_table)
    elements.append(Spacer(1, 5 * mm))

    summary_rows = [
        ["Mínima (°C)", "Máxima (°C)", "Promedio (°C)", "Total de lecturas"],
        [
            _format_num(summary.min_temp),
            _format_num(summary.max_temp),
            _format_num(summary.avg_temp),
            str(summary.total_records),
        ],
    ]
    summary_table = Table(summary_rows, colWidths=[45.5 * mm] * 4)
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0056b3")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cfd8e3")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 6 * mm))

    data_rows = [["Fecha y Hora", "Temperatura (°C)", "Estado", "Umbral Mín (°C)", "Umbral Máx (°C)"]]
    ordered = base_query.order_by(HistoricalMeasurement.recorded_at.desc(), HistoricalMeasurement.id.desc())
    for rec in ordered.yield_per(1000):
        data_rows.append([
            _format_recorded_at(rec.recorded_at),
            _format_num(rec.temperature),
            rec.status,
            _format_num(rec.min_threshold),
            _format_num(rec.max_threshold),
        ])

    if len(data_rows) == 1:
        data_rows.append(["Sin mediciones registradas para los filtros seleccionados.", "", "", "", ""])

    readings_table = Table(data_rows, colWidths=[48 * mm, 32 * mm, 38 * mm, 32 * mm, 32 * mm], repeatRows=1)
    readings_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#007bff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("ALIGN", (3, 1), (4, -1), "RIGHT"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f9fa")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dee2e6")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(readings_table)

    doc.build(elements)
    pdf_buffer.seek(0)
    filename = f"reporte_{_sanitize_filename_part(node_id)}_{_sanitize_filename_part(sensor_id)}.pdf"
    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

