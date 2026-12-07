import asyncio
import itertools
import os
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-secret")
os.environ["DATABASE_URL"] = "sqlite://"
os.environ.pop("DEVICE_BOOTSTRAP_KEY", None)

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import Integer, MetaData, create_engine, event, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import main as api

ROM = "28FF641D921604A3"
OTHER_ROM = "28FF641D921604B4"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    # SQLite no genera IDs BIGSERIAL ni autoincrementa PK compuestas.
    # Solo el fixture adapta esos generadores; conserva FKs y constraints.
    metadata = MetaData()
    for table in api.Base.metadata.sorted_tables:
        table.to_metadata(metadata)
    metadata.tables["telemetry_samples"].c.id.type = Integer()
    metadata.tables["lecturas"].c.id.autoincrement = False
    metadata.create_all(engine)
    ids = itertools.count(1)
    def lectura_id(mapper, connection, target):
        target.id = next(ids)
    event.listen(api.Lectura, "before_insert", lectura_id)
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add_all([
        api.Nodo(id="device", area="Lab", estado="ACTIVE", api_key_hash=api.password_hash.hash("secret")),
        api.Nodo(id="other", area="Other", estado="DISABLED"),
    ])
    session.commit()
    try:
        yield session
    finally:
        session.close()
        event.remove(api.Lectura, "before_insert", lectura_id)
        engine.dispose()


@pytest.fixture
def client(db):
    def override_db():
        yield db
    api.app.dependency_overrides[api.get_db] = override_db
    # Sin lifespan: no seed, scheduler ni acceso a DB externa.
    with patch.object(api, "DEVICE_BOOTSTRAP_KEY", None):
        client = TestClient(api.app, raise_server_exceptions=False)
        yield client
        client.close()
    api.app.dependency_overrides.clear()


def sample(sequence, value=5.0, status="OK", rom=ROM, **kwargs):
    return {"sequence": sequence, "measured_at": None,
            "readings": [{"rom": rom, "value": value, "status": status}], **kwargs}


def post(client, samples):
    response = client.post("/api/v1/telemetry", headers={"Authorization": "Bearer device.secret"},
                           json={"firmware": "0.2.0", "uptime": 42, "reset_reason": "POWERON", "samples": samples})
    assert response.status_code == 200, response.text
    ack = response.json()
    assert set(ack) == {"accepted_sequences", "duplicate_sequences", "rejected_sequences"}
    resolved = ack["accepted_sequences"] + ack["duplicate_sequences"] + [r["sequence"] for r in ack["rejected_sequences"]]
    assert len(resolved) == len(set(resolved))
    assert set(resolved) == {s["sequence"] for s in samples}
    return ack


def test_batch_and_replay(client, db):
    samples = [sample(1), sample(2)]
    assert post(client, samples)["accepted_sequences"] == [1, 2]
    event_count = db.query(api.Evento).count()
    assert post(client, samples)["duplicate_sequences"] == [1, 2]
    assert db.query(api.TelemetrySample).count() == 2
    assert db.query(api.Lectura).count() == 2
    assert db.query(api.Evento).count() == event_count


def test_null_disconnected_and_85_valid(client, db):
    assert post(client, [sample(1, None, "SENSOR_DISCONNECTED"), sample(2, 85)])["accepted_sequences"] == [1, 2]
    readings = db.query(api.Lectura).order_by(api.Lectura.id).all()
    assert [(r.valor, r.status) for r in readings] == [(None, "SENSOR_DISCONNECTED"), (85, "OK")]
    sensor = db.get(api.Sensor, ROM)
    assert sensor.tipo == "Temperatura" and sensor.unidad == "°C" and not sensor.visible


def test_mixed_ownership_rejection_does_not_block(client, db):
    db.add(api.Sensor(id=OTHER_ROM, id_nodo="other", nombre_tarjeta="Other", tipo="Temperatura"))
    db.commit()
    post(client, [sample(1)])
    ack = post(client, [sample(1), sample(2, rom=OTHER_ROM), sample(3)])
    assert ack == {"accepted_sequences": [3], "duplicate_sequences": [1],
                   "rejected_sequences": [{"sequence": 2, "reason": "SENSOR_OWNERSHIP_CONFLICT"}]}
    assert not db.query(api.TelemetrySample).filter_by(sequence=2).first()


def test_empty_readings_large_sequence_and_repeated_sequence(client, db):
    large = 2**40
    samples = [sample(large, readings=[]), sample(large, 85), sample(2**63-1)]
    assert post(client, samples)["accepted_sequences"] == [large, 2**63-1]
    assert post(client, samples)["duplicate_sequences"] == [large, 2**63-1]
    assert db.query(api.TelemetrySample).filter_by(sequence=large).one()
    assert db.query(api.Lectura).count() == 1


@pytest.mark.parametrize("invalid,reason", [
    (sample(1, None), "INVALID_VALUE"),
    (sample(1, 12, "INVALID_READING"), "ERROR_STATUS_REQUIRES_NULL"),
    (sample(1, readings=[sample(1)["readings"][0], sample(1, rom=ROM.lower())["readings"][0]]), "DUPLICATE_ROM"),
])
def test_semantic_errors(client, db, invalid, reason):
    ack = post(client, [invalid, sample(2)])
    assert ack["rejected_sequences"] == [{"sequence": 1, "reason": reason}]
    assert ack["accepted_sequences"] == [2]
    assert db.query(api.TelemetrySample).count() == 1


def test_nonfinite_rejected_per_sample(db):
    request = api.TelemetryBatchRequest(firmware="0.2.0", samples=[sample(1, float("inf")), sample(2)])
    ack = asyncio.run(api.ingest(request, BackgroundTasks(), SimpleNamespace(headers={}, client=None), db.get(api.Nodo, "device"), db))
    assert ack.rejected_sequences[0].reason == "INVALID_VALUE"
    assert ack.accepted_sequences == [2]


def test_status_transitions_once_and_offline_alarm_time(client, db):
    db.add(api.Sensor(id=ROM, id_nodo="device", nombre_tarjeta="Probe", tipo="Temperatura", visible=True,
                      limite_alto=10, limite_bajo=0, alarm_delay_seconds=300, hysteresis=0.5))
    db.commit()
    samples = [sample(1, 20, measured_at="2026-09-14T10:00:00-03:00"),
               sample(2, 20, measured_at="2026-09-14T13:05:00Z"),
               sample(3, None, "SENSOR_DISCONNECTED"), sample(4, None, "SENSOR_DISCONNECTED"),
               sample(5, 5), sample(6, 5)]
    post(client, samples)
    types = [e.tipo_evento for e in db.query(api.Evento).all()]
    for expected in ["ALARMA_ALTA", "ALARMA_RECUPERADA", "DESCONECTADO", "RECONECTADO"]:
        assert types.count(expected) == 1
    assert db.query(api.Lectura).filter_by(sequence=1).one().measured_at.hour == 13
    before = len(types)
    post(client, samples)
    assert db.query(api.Evento).count() == before


def test_server_failure_rolls_back_without_ack_or_email(client, db):
    with patch.object(db, "commit", side_effect=SQLAlchemyError("transient")):
        response = client.post("/api/v1/telemetry", headers={"Authorization": "Bearer device.secret"},
                               json={"firmware": "0.2.0", "samples": [sample(1), sample(2)]})
    assert response.status_code == 500
    assert db.query(api.TelemetrySample).count() == db.query(api.Lectura).count() == db.query(api.Evento).count() == 0
    assert post(client, [sample(1), sample(2)])["accepted_sequences"] == [1, 2]


def test_concurrent_unique_constraint_requeries_entire_batch(client, db):
    original_flush, original_rollback = db.flush, db.rollback
    raced = False
    class ConcurrentConflict(Exception):
        diag = SimpleNamespace(constraint_name="uq_device_sequence")
    def flush(*args, **kwargs):
        nonlocal raced
        if not raced:
            raced = True
            raise IntegrityError("INSERT", {}, ConcurrentConflict())
        return original_flush(*args, **kwargs)
    def rollback():
        original_rollback()
        # Simula el sample que gano la carrera en otra transaccion.
        db.add(api.TelemetrySample(device_id="device", sequence=1))
        original_flush()
        db.commit()
    with patch.object(db, "flush", side_effect=flush), patch.object(db, "rollback", side_effect=rollback):
        ack = post(client, [sample(1, readings=[]), sample(2)])
    assert ack["duplicate_sequences"] == [1] and ack["accepted_sequences"] == [2]
    assert db.query(api.TelemetrySample).count() == 2


def test_auth_and_optional_discovery(client, db):
    for headers in [{}, {"X-Device-ID": "device", "X-API-Key": "secret"},
                    {"Authorization": "Bearer secret"}, {"Authorization": "Bearer device.wrong"}]:
        response = client.post("/api/v1/telemetry", headers=headers,
                               json={"firmware": "0.2.0", "samples": [sample(1)]})
        assert response.status_code == 401
    assert client.post("/api/v1/devices/discover", json={"id_nodo": "new"}).status_code == 503
    assert post(client, [sample(1)])["accepted_sequences"] == [1]
    db.get(api.Nodo, "device").estado = "DISABLED"
    db.commit()
    assert client.post("/api/v1/telemetry", headers={"Authorization": "Bearer device.secret"},
                       json={"firmware": "0.2.0", "samples": [sample(2)]}).status_code == 401


def test_global_payload_validation(client):
    for samples in [[], [sample(2**63)], [sample(1, rom="not-a-rom")], [sample(n) for n in range(61)]]:
        response = client.post("/api/v1/telemetry", headers={"Authorization": "Bearer device.secret"},
                               json={"firmware": "0.2.0", "samples": samples})
        assert response.status_code == 422
