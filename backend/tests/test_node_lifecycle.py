import itertools
import os

os.environ.setdefault("SECRET_KEY", "test-only-secret")
os.environ["DATABASE_URL"] = "sqlite://"
os.environ.pop("DEVICE_BOOTSTRAP_KEY", None)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Integer, MetaData, create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import main as api


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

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
    admin = api.Usuario(
        username="admin",
        nombre_completo="Admin Test",
        email="admin@test.local",
        hashed_password=api.get_password_hash("Admin1234"),
        rol="Admin",
        activo=True,
        force_password_change=False,
    )
    session.add(admin)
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
    c = TestClient(api.app, raise_server_exceptions=False)
    try:
        yield c
    finally:
        c.close()
        api.app.dependency_overrides.clear()


def admin_headers():
    token = api.create_access_token({"sub": "admin"})
    return {"Authorization": f"Bearer {token}"}


def test_full_node_lifecycle_and_audit(client, db):
    # 1. Auto-descubrimiento en pending_devices sin mezclar con nodos activos ni disparar alarmas
    resp = client.post(
        "/api/telemetry",
        json={
            "mac_address": "aa:bb:cc:dd:ee:01",
            "firmware": "0.3.0",
            "rssi": -58,
            "readings": [{"sensor_id": "temp_1", "type": "TEMPERATURE", "value": 95.0, "status": "OK"}],
        },
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["mac_address"] == "AA:BB:CC:DD:EE:01"
    assert db.query(api.Nodo).count() == 0
    assert db.query(api.Evento).count() == 0
    assert db.query(api.HistoricalMeasurement).count() == 0

    pending = client.get("/api/nodes/pending", headers=admin_headers())
    assert pending.status_code == 200
    pending_list = pending.json()
    assert len(pending_list) == 1
    assert pending_list[0]["last_temperature"] == 95.0
    pending_id = pending_list[0]["id"]

    # 2. Aprobación desde Pendientes creando el nodo lógico y generando API key
    create_resp = client.post(
        "/api/nodes",
        headers=admin_headers(),
        json={
            "node_id": "HEL-VAC-01",
            "nombre_equipo": "Heladera Vacunas 1",
            "area": "Vacunatorio",
            "direccion": "Ala Norte",
            "piso": "PB",
            "pending_device_id": pending_id,
            "min_threshold": 2.0,
            "max_threshold": 8.0,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    api_key_1 = create_resp.json()["api_key"]
    assert create_resp.json()["node"]["mac_address"] == "AA:BB:CC:DD:EE:01"
    assert client.get("/api/nodes/pending", headers=admin_headers()).json() == []

    # Ingesta con la api_key original y guardado histórico
    tel_1 = client.post(
        "/api/telemetry",
        headers={"Authorization": f"Bearer {api_key_1}"},
        json={"sensor_id": "temp_1", "temperature": 4.5, "sequence": 1},
    )
    assert tel_1.status_code == 200, tel_1.text
    assert db.query(api.HistoricalMeasurement).filter_by(node_id="HEL-VAC-01").count() == 1

    # 3. Edición del nodo y auditoría
    upd_resp = client.put(
        "/api/nodes/HEL-VAC-01",
        headers=admin_headers(),
        json={
            "nombre_equipo": "Heladera Vacunas Principal",
            "area": "Vacunatorio",
            "direccion": "Ala Sur",
            "piso": "P1",
            "min_threshold": 2.0,
            "max_threshold": 7.5,
            "apply_thresholds_to_sensors": True,
        },
    )
    assert upd_resp.status_code == 200

    # 4. Reemplazo de hardware conservando node_id, umbrales e historial
    replace_resp = client.post(
        "/api/nodes/HEL-VAC-01/replace",
        headers=admin_headers(),
        json={"new_mac_address": "cc:dd:ee:ff:00:22", "reason": "Falla de sensor"},
    )
    assert replace_resp.status_code == 200, replace_resp.text
    api_key_2 = replace_resp.json()["api_key"]
    assert replace_resp.json()["old_mac_address"] == "AA:BB:CC:DD:EE:01"
    assert replace_resp.json()["new_mac_address"] == "CC:DD:EE:FF:00:22"

    # Clave vieja revocada; clave nueva funciona sobre el mismo node_id
    assert client.post(
        "/api/telemetry",
        headers={"Authorization": f"Bearer {api_key_1}"},
        json={"sensor_id": "temp_1", "temperature": 4.8, "sequence": 2},
    ).status_code == 401
    assert client.post(
        "/api/telemetry",
        headers={"Authorization": f"Bearer {api_key_2}"},
        json={"sensor_id": "temp_1", "temperature": 4.9, "sequence": 3},
    ).status_code == 200
    assert db.query(api.HistoricalMeasurement).filter_by(node_id="HEL-VAC-01").count() == 2

    # 5. Baja lógica (retired): revoca hardware, oculta del filtro active, conserva historial y exportaciones
    del_resp = client.request(
        "DELETE",
        "/api/nodes/HEL-VAC-01",
        headers=admin_headers(),
        json={"reason": "Equipo fuera de servicio"},
    )
    assert del_resp.status_code == 200, del_resp.text
    assert del_resp.json()["status"] == "retired"

    # Futuros POSTs con credencial revocada son ignorados (401)
    assert client.post(
        "/api/telemetry",
        headers={"Authorization": f"Bearer {api_key_2}"},
        json={"sensor_id": "temp_1", "temperature": 5.1, "sequence": 4},
    ).status_code == 401

    # Dashboard (status=active) excluye nodos retired
    active_nodes = client.get("/api/nodes?status=active", headers=admin_headers()).json()
    assert active_nodes == []

    # Registros Históricos y exportaciones CSV/PDF siguen consultando al nodo dado de baja
    all_nodes = client.get("/api/nodes", headers=admin_headers()).json()
    assert len(all_nodes) == 1 and all_nodes[0]["status"] == "retired"
    hist_resp = client.get(
        "/api/records/history",
        headers=admin_headers(),
        params={"node_id": "HEL-VAC-01", "sensor_id": "HEL-VAC-01:temp_1"},
    )
    assert hist_resp.status_code == 200
    assert hist_resp.json()["summary"]["total_records"] == 2
    assert client.get(
        "/api/records/export/csv",
        headers=admin_headers(),
        params={"node_id": "HEL-VAC-01", "sensor_id": "HEL-VAC-01:temp_1"},
    ).status_code == 200
    assert client.get(
        "/api/records/export/pdf",
        headers=admin_headers(),
        params={"node_id": "HEL-VAC-01", "sensor_id": "HEL-VAC-01:temp_1"},
    ).status_code == 200

    # Auditoría completa en node_events
    events_resp = client.get("/api/nodes/HEL-VAC-01/events", headers=admin_headers())
    assert events_resp.status_code == 200
    event_types = [e["event_type"] for e in events_resp.json()]
    assert set(event_types) == {"created", "updated", "hardware_replaced", "retired"}
