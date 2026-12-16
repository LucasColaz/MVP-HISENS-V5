import itertools
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Configuración aislada: nunca usa la base productiva ni secretos reales.
os.environ.setdefault("SECRET_KEY", "test-only-security-audit-secret-key-32bytes!")
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ENABLE_DOCS"] = "false"
os.environ.pop("DEVICE_BOOTSTRAP_KEY", None)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Integer, MetaData, create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import main as api

# Precalculado una sola vez para acelerar la suite sin debilitar Argon2 en producción.
_ADMIN_HASH = api.get_password_hash("AdminAudit123")
_SUP_HASH = api.get_password_hash("SupAudit123")
_TEC_HASH = api.get_password_hash("TecAudit123")
_VAC_KEY_HASH = api.get_password_hash("secret-vac-01")
_LAB_KEY_HASH = api.get_password_hash("secret-lab-01")
_DIS_KEY_HASH = api.get_password_hash("secret-dis-01")


@pytest.fixture
def sec_db():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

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
        nombre_completo="Admin Audit",
        email="admin@audit.local",
        hashed_password=_ADMIN_HASH,
        rol="Admin",
        activo=True,
        force_password_change=False,
    )
    supervisor = api.Usuario(
        username="sup_vac",
        nombre_completo="Supervisor Vacunatorio",
        email="sup@audit.local",
        hashed_password=_SUP_HASH,
        rol="Supervisor",
        activo=True,
        force_password_change=False,
    )
    tecnico = api.Usuario(
        username="tec_vac",
        nombre_completo="Tecnico Vacunatorio",
        email="tec@audit.local",
        hashed_password=_TEC_HASH,
        rol="Tecnico",
        activo=True,
        force_password_change=False,
    )
    system_user = api.Usuario(
        username="Sistema",
        nombre_completo="Sistema Automático",
        email="sistema@hisens.local",
        hashed_password="!",
        rol="System",
        activo=False,
        force_password_change=False,
    )
    session.add_all([admin, supervisor, tecnico, system_user])
    session.flush()

    session.add_all([
        api.Suscripcion(username="sup_vac", area="Vacunatorio"),
        api.Suscripcion(username="tec_vac", area="Vacunatorio"),
    ])

    node_vac = api.Nodo(
        id="NODE-VAC-01",
        nombre_equipo="Heladera Vacunas",
        area="Vacunatorio",
        estado="ACTIVE",
        is_active=True,
        mac_address="AA:BB:CC:DD:EE:10",
        hardware_id="ESP32-DDEE10",
        api_key_hash=_VAC_KEY_HASH,
    )
    node_lab = api.Nodo(
        id="NODE-LAB-01",
        nombre_equipo="Freezer Lab",
        area="Laboratorio",
        estado="ACTIVE",
        is_active=True,
        mac_address="AA:BB:CC:DD:EE:20",
        hardware_id="ESP32-DDEE20",
        api_key_hash=_LAB_KEY_HASH,
    )
    node_disabled = api.Nodo(
        id="NODE-DIS-01",
        nombre_equipo="Nodo Deshabilitado",
        area="Vacunatorio",
        estado="DISABLED",
        is_active=False,
        api_key_hash=_DIS_KEY_HASH,
    )
    node_pending = api.Nodo(
        id="NODE-PEN-01",
        nombre_equipo="Nodo Pendiente",
        area="Vacunatorio",
        estado="PENDING",
        is_active=True,
    )
    session.add_all([node_vac, node_lab, node_disabled, node_pending])
    session.flush()

    session.add_all([
        api.Sensor(
            id="NODE-VAC-01:temp_1",
            id_nodo="NODE-VAC-01",
            nombre_tarjeta="Sonda Vac",
            tipo="Temperatura",
            unidad="°C",
            limite_bajo=2.0,
            limite_alto=8.0,
            visible=True,
        ),
        api.Sensor(
            id="NODE-LAB-01:temp_1",
            id_nodo="NODE-LAB-01",
            nombre_tarjeta="Sonda Lab",
            tipo="Temperatura",
            unidad="°C",
            limite_bajo=-25.0,
            limite_alto=-15.0,
            visible=True,
        ),
        api.PendingDevice(
            mac_address="AA:BB:CC:DD:EE:99",
            hardware_id="ESP32-DDEE99",
            firmware_version="0.3.0",
        ),
        api.Configuracion(id="timeout_desconexion", valor="300"),
        api.Configuracion(id="silencio_alarmas", valor="60"),
        api.Configuracion(id="retencion_conexiones", valor="90"),
        api.Configuracion(id="retencion_auditoria", valor="365"),
        api.Configuracion(id="retencion_accesos", valor="180"),
        api.Configuracion(id="smtp_pass", valor="super-secret-smtp-password"),
    ])
    session.commit()

    try:
        yield session
    finally:
        session.close()
        event.remove(api.Lectura, "before_insert", lectura_id)
        engine.dispose()


@pytest.fixture
def sec_client(sec_db):
    def override_db():
        yield sec_db

    api.app.dependency_overrides[api.get_db] = override_db
    client = TestClient(api.app, raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()
        api.app.dependency_overrides.clear()


def _auth_headers(username: str) -> dict[str, str]:
    token = api.create_access_token({"sub": username})
    return {"Authorization": f"Bearer {token}"}


def test_docs_disabled_and_security_headers_present(sec_client):
    for docs_path in ("/docs", "/redoc", "/openapi.json"):
        resp = sec_client.get(docs_path)
        assert resp.status_code == 404, f"{docs_path} debe estar deshabilitado en producción"

    for path, expected_status in [
        ("/", 200),
        ("/panel", 200),
        ("/api/usuarios/me", 401),
    ]:
        resp = sec_client.get(path)
        assert resp.status_code == expected_status
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("x-frame-options") == "DENY"
        assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        if path.startswith("/api/"):
            assert resp.headers.get("cache-control") == "no-store"

    authed = sec_client.get("/api/usuarios/me", headers=_auth_headers("admin"))
    assert authed.status_code == 200
    assert authed.headers.get("x-content-type-options") == "nosniff"
    assert authed.headers.get("x-frame-options") == "DENY"
    assert authed.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert authed.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/api/usuarios/me", None),
        ("GET", "/api/usuarios/all", None),
        ("POST", "/api/usuarios/crear", {"username": "x", "nombre_completo": "X", "email": "x@x.com", "rol": "Tecnico", "password": "Password1"}),
        ("PUT", "/api/usuarios/editar/admin", {"nombre_completo": "X", "email": "x@x.com", "rol": "Admin"}),
        ("POST", "/api/usuarios/borrar", {"username_to_delete": "sup_vac", "admin_password": "x"}),
        ("POST", "/api/usuarios/cambiar-password-propio", {"new_password": "Password1"}),
        ("GET", "/api/nodes", None),
        ("GET", "/api/nodos/all", None),
        ("GET", "/api/nodes/pending", None),
        ("DELETE", "/api/nodes/pending/1", None),
        ("POST", "/api/nodes", {"nombre_equipo": "X", "area": "Vacunatorio"}),
        ("PUT", "/api/nodes/NODE-VAC-01", {"area": "Vacunatorio"}),
        ("POST", "/api/nodes/NODE-VAC-01/replace", {"new_mac_address": "11:22:33:44:55:66", "reason": "Falla"}),
        ("DELETE", "/api/nodes/NODE-VAC-01", None),
        ("GET", "/api/nodes/NODE-VAC-01/events", None),
        ("POST", "/api/nodos/crear", {"id": "NEW-1", "area": "Vacunatorio"}),
        ("PUT", "/api/nodos/editar/NODE-VAC-01", {"area": "Vacunatorio"}),
        ("POST", "/api/sensores/crear", {"id": "S-1", "nombre_tarjeta": "S", "tipo": "Temperatura", "id_nodo": "NODE-VAC-01"}),
        ("POST", "/api/sensor/config/NODE-VAC-01:temp_1", {"limite_alto": 8, "limite_bajo": 2, "visible": True}),
        ("GET", "/api/sensores/estado-actual", None),
        ("GET", "/api/sensor/NODE-VAC-01:temp_1/historial", None),
        ("GET", "/api/logs/accesos", None),
        ("GET", "/api/logs/auditoria", None),
        ("GET", "/api/logs/alarmas", None),
        ("GET", "/api/logs/conexiones", None),
        ("GET", "/api/exportar/auditoria", None),
        ("GET", "/api/configuracion", None),
        ("PUT", "/api/configuracion", {"timeout_desconexion": 300, "silencio_alarmas": 60, "sonido_alarma": True, "sesion_inactividad": 30, "retencion_conexiones": 90, "retencion_auditoria": 365, "retencion_accesos": 180}),
        ("POST", "/api/nodos/reemplazar", {"id_viejo": "NODE-VAC-01", "id_nuevo": "NODE-PEN-01"}),
        ("POST", "/api/v1/devices/NODE-PEN-01/authorize", None),
        ("POST", "/api/v1/devices/NODE-VAC-01/disable", None),
        ("GET", "/api/records/history?node_id=NODE-VAC-01&sensor_id=NODE-VAC-01:temp_1", None),
        ("GET", "/api/records/export/csv?node_id=NODE-VAC-01&sensor_id=NODE-VAC-01:temp_1", None),
        ("GET", "/api/records/export/pdf?node_id=NODE-VAC-01&sensor_id=NODE-VAC-01:temp_1", None),
    ],
)
def test_unauthenticated_access_returns_401(sec_client, method, path, payload):
    kwargs = {"json": payload} if payload is not None else {}
    resp = sec_client.request(method, path, **kwargs)
    assert resp.status_code == 401, f"{method} {path} sin token devolvió {resp.status_code}"


def test_recovery_token_and_system_user_rejected(sec_client):
    recovery_token = api.create_recovery_token("admin")
    resp = sec_client.get("/api/usuarios/me", headers={"Authorization": f"Bearer {recovery_token}"})
    assert resp.status_code == 401

    sys_login = sec_client.post("/api/token", data={"username": "Sistema", "password": "!"})
    assert sys_login.status_code == 401

    sys_resp = sec_client.get("/api/usuarios/me", headers=_auth_headers("Sistema"))
    assert sys_resp.status_code in (400, 401, 403)


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/api/usuarios/all", None),
        ("POST", "/api/usuarios/crear", {"username": "escalated", "nombre_completo": "Esc", "email": "esc@audit.local", "rol": "Admin", "password": "Password1"}),
        ("PUT", "/api/usuarios/editar/sup_vac", {"nombre_completo": "Sup", "email": "sup@audit.local", "rol": "Admin"}),
        ("POST", "/api/usuarios/borrar", {"username_to_delete": "tec_vac", "admin_password": "SupAudit123"}),
        ("GET", "/api/nodes/pending", None),
        ("DELETE", "/api/nodes/pending/1", None),
        ("POST", "/api/nodes", {"nombre_equipo": "Rogue", "area": "Vacunatorio"}),
        ("PUT", "/api/nodes/NODE-VAC-01", {"area": "Vacunatorio"}),
        ("POST", "/api/nodes/NODE-VAC-01/replace", {"new_mac_address": "11:22:33:44:55:66", "reason": "Test"}),
        ("DELETE", "/api/nodes/NODE-VAC-01", {"reason": "Baja no autorizada"}),
        ("POST", "/api/nodos/crear", {"id": "ROGUE-1", "area": "Vacunatorio"}),
        ("PUT", "/api/nodos/editar/NODE-VAC-01", {"area": "Vacunatorio"}),
        ("POST", "/api/sensores/crear", {"id": "ROGUE-S1", "nombre_tarjeta": "S", "tipo": "Temperatura", "id_nodo": "NODE-VAC-01"}),
        ("POST", "/api/nodos/reemplazar", {"id_viejo": "NODE-VAC-01", "id_nuevo": "NODE-PEN-01"}),
        ("POST", "/api/v1/devices/NODE-PEN-01/authorize", None),
        ("POST", "/api/v1/devices/NODE-VAC-01/disable", None),
        ("GET", "/api/configuracion", None),
        ("PUT", "/api/configuracion", {"timeout_desconexion": 120, "silencio_alarmas": 30, "sonido_alarma": True, "sesion_inactividad": 15, "retencion_conexiones": 90, "retencion_auditoria": 365, "retencion_accesos": 180}),
        ("GET", "/api/logs/accesos", None),
        ("GET", "/api/logs/auditoria", None),
        ("GET", "/api/exportar/auditoria", None),
        ("GET", "/api/exportar/accesos", None),
    ],
)
def test_supervisor_to_admin_privilege_escalation_returns_403(sec_client, method, path, payload):
    kwargs = {"headers": _auth_headers("sup_vac")}
    if payload is not None:
        kwargs["json"] = payload
    resp = sec_client.request(method, path, **kwargs)
    assert resp.status_code == 403, f"SUPERVISOR pudo acceder a {method} {path} ({resp.status_code})"


def test_cross_area_isolation_for_supervisor(sec_client, sec_db):
    sup_headers = _auth_headers("sup_vac")

    # Supervisor de Vacunatorio NO puede configurar sensor de Laboratorio
    resp = sec_client.post(
        "/api/sensor/config/NODE-LAB-01:temp_1",
        headers=sup_headers,
        json={"limite_alto": 10, "limite_bajo": 0, "visible": True},
    )
    assert resp.status_code == 403

    # Sí puede configurar sensor de su propia área
    ok_resp = sec_client.post(
        "/api/sensor/config/NODE-VAC-01:temp_1",
        headers=sup_headers,
        json={"limite_alto": 8, "limite_bajo": 2, "visible": True},
    )
    assert ok_resp.status_code == 200

    # No puede ver historial ni eventos de Laboratorio
    assert sec_client.get("/api/nodes/NODE-LAB-01/events", headers=sup_headers).status_code == 403
    assert sec_client.get("/api/sensor/NODE-LAB-01:temp_1/historial", headers=sup_headers).status_code == 403
    assert sec_client.get(
        "/api/records/history",
        headers=sup_headers,
        params={"node_id": "NODE-LAB-01", "sensor_id": "NODE-LAB-01:temp_1"},
    ).status_code == 403

    # Logs de alarmas solo muestran eventos de áreas suscriptas
    sec_db.add_all([
        api.Evento(tipo_evento="ALARMA_ALTA", id_sensor="NODE-VAC-01:temp_1", detalle="Alerta Vac"),
        api.Evento(tipo_evento="ALARMA_ALTA", id_sensor="NODE-LAB-01:temp_1", detalle="Alerta Lab"),
    ])
    sec_db.commit()

    alarm_logs = sec_client.get("/api/logs/alarmas", headers=sup_headers)
    assert alarm_logs.status_code == 200
    sensors_returned = {item["id_sensor"] for item in alarm_logs.json()}
    assert sensors_returned == {"NODE-VAC-01:temp_1"}


def test_fake_or_revoked_node_token_on_telemetry_returns_401(sec_client):
    sample_payload = {
        "firmware": "0.3.0",
        "samples": [{"sequence": 1, "readings": [{"sensor_id": "temp_1", "type": "TEMPERATURE", "value": 4.2, "status": "OK"}]}],
    }

    bad_headers = [
        {},
        {"X-API-Key": "NODE-VAC-01.secret-vac-01"},
        {"Authorization": "Basic bm9kZTpzZWNyZXQ="},
        {"Authorization": "Bearer malformed-no-dot"},
        {"Authorization": "Bearer .secret-vac-01"},
        {"Authorization": "Bearer NODE-VAC-01."},
        {"Authorization": "Bearer NO-EXISTE.secret-vac-01"},
        {"Authorization": "Bearer NODE-VAC-01.clave-falsa"},
        {"Authorization": "Bearer NODE-DIS-01.secret-dis-01"},
    ]
    for headers in bad_headers:
        resp = sec_client.post("/api/v1/telemetry", headers=headers, json=sample_payload)
        assert resp.status_code == 401, f"Headers {headers} devolvieron {resp.status_code}"

    # MAC de nodo activo sin credencial válida -> 401 (no entra a pending)
    spoof_mac = sec_client.post(
        "/api/v1/telemetry",
        json={**sample_payload, "mac_address": "AA:BB:CC:DD:EE:10"},
    )
    assert spoof_mac.status_code == 401

    # Reemplazo de hardware revoca clave vieja
    rep = sec_client.post(
        "/api/nodes/NODE-VAC-01/replace",
        headers=_auth_headers("admin"),
        json={"new_mac_address": "11:22:33:44:55:AA", "reason": "Cambio de placa"},
    )
    assert rep.status_code == 200
    new_key = rep.json()["api_key"]

    assert sec_client.post(
        "/api/v1/telemetry",
        headers={"Authorization": "Bearer NODE-VAC-01.secret-vac-01"},
        json=sample_payload,
    ).status_code == 401

    assert sec_client.post(
        "/api/v1/telemetry",
        headers={"Authorization": f"Bearer {new_key}"},
        json=sample_payload,
    ).status_code == 200

    # Baja lógica revoca la clave recién emitida
    ret = sec_client.request(
        "DELETE",
        "/api/nodes/NODE-VAC-01",
        headers=_auth_headers("admin"),
        json={"reason": "Fuera de servicio"},
    )
    assert ret.status_code == 200

    assert sec_client.post(
        "/api/v1/telemetry",
        headers={"Authorization": f"Bearer {new_key}"},
        json={
            "firmware": "0.3.0",
            "samples": [{"sequence": 2, "readings": [{"sensor_id": "temp_1", "type": "TEMPERATURE", "value": 5.0, "status": "OK"}]}],
        },
    ).status_code == 401


@pytest.mark.parametrize(
    "bad_body",
    [
        "{not-valid-json",
        [],
        {},
        {"firmware": "", "samples": [{"sequence": 1, "readings": []}]},
        {"firmware": "A" * 200, "samples": [{"sequence": 1, "readings": []}]},
        {"firmware": "0.3.0", "uptime": -1, "samples": [{"sequence": 1, "readings": []}]},
        {"firmware": "0.3.0", "rssi": -999, "samples": [{"sequence": 1, "readings": []}]},
        {"firmware": "0.3.0", "samples": []},
        {"firmware": "0.3.0", "samples": [{"sequence": i, "readings": []} for i in range(61)]},
        {"firmware": "0.3.0", "samples": [{"sequence": -1, "readings": []}]},
        {"firmware": "0.3.0", "samples": [{"sequence": 2**63, "readings": []}]},
        {"firmware": "0.3.0", "samples": [{"sequence": "not-an-int", "readings": []}]},
        {"firmware": "0.3.0", "samples": [{"sequence": 1, "measured_at": "invalid-date", "readings": []}]},
        {"firmware": "0.3.0", "samples": [{"sequence": 1, "readings": [{"rom": "not-a-rom", "value": 5.0, "status": "OK"}]}]},
    ],
)
def test_malformed_and_extreme_telemetry_payloads_return_422_never_500(sec_client, bad_body):
    headers = {"Authorization": "Bearer NODE-VAC-01.secret-vac-01"}
    if isinstance(bad_body, str):
        resp = sec_client.post(
            "/api/v1/telemetry",
            headers={**headers, "Content-Type": "application/json"},
            content=bad_body,
        )
    else:
        resp = sec_client.post("/api/v1/telemetry", headers=headers, json=bad_body)
    assert resp.status_code == 422, f"Payload {bad_body!r} devolvió {resp.status_code}: {resp.text}"


@pytest.mark.parametrize(
    "bad_reading",
    [
        {"sensor_id": "temp_1", "type": "TEMPERATURE", "value": True, "status": "OK"},
        {"sensor_id": "temp_1", "type": "TEMPERATURE", "value": 5.0, "status": "UNKNOWN_STATUS"},
    ],
)
def test_invalid_per_reading_rejected_without_persisting_or_500(sec_client, sec_db, bad_reading):
    resp = sec_client.post(
        "/api/v1/telemetry",
        headers={"Authorization": "Bearer NODE-VAC-01.secret-vac-01"},
        json={"firmware": "0.3.0", "samples": [{"sequence": 99, "readings": [bad_reading]}]},
    )
    assert resp.status_code == 200
    assert resp.json()["rejected_sequences"] == [{"sequence": 99, "reason": "INVALID_READING"}]
    assert sec_db.query(api.TelemetrySample).count() == 0


def test_other_endpoints_reject_malformed_and_extreme_inputs_without_500(sec_client):
    dev_headers = {"Authorization": "Bearer NODE-VAC-01.secret-vac-01"}
    admin_headers = _auth_headers("admin")

    # /api/telemetry flexible con payloads malformados
    for bad_flex in [
        {"firmware": "0.3.0", "samples": [{"sequence": -5, "readings": []}]},
        {"temperature": True, "sensor_id": "temp_1"},
        {"temperature": 4.5, "sensor_id": "../etc/passwd"},
        {"temperature": 4.5, "sensor_id": "temp_1", "sequence": "abc"},
        {"temperature": 4.5, "sensor_id": "temp_1", "sequence": 2**64},
    ]:
        r = sec_client.post("/api/telemetry", headers=dev_headers, json=bad_flex)
        assert r.status_code == 422, f"/api/telemetry devolvió {r.status_code} para {bad_flex!r}"

    # /api/usuarios/crear: rol inválido, password extrema, email inválido
    r_user = sec_client.post(
        "/api/usuarios/crear",
        headers=admin_headers,
        json={
            "username": "bad user!",
            "nombre_completo": "Bad",
            "email": "not-an-email",
            "rol": "SuperAdmin",
            "password": "A1" + ("x" * 200),
        },
    )
    assert r_user.status_code == 422

    # /api/configuracion GET enmascara smtp_pass y PUT rechaza valores extremos
    cfg_get = sec_client.get("/api/configuracion", headers=admin_headers)
    assert cfg_get.status_code == 200
    assert cfg_get.json()["smtp_pass"] == "********"

    r_cfg = sec_client.put(
        "/api/configuracion",
        headers=admin_headers,
        json={
            "timeout_desconexion": -10,
            "silencio_alarmas": -1,
            "sonido_alarma": True,
            "sesion_inactividad": 99999,
            "retencion_conexiones": 99999999,
            "retencion_auditoria": 0,
            "retencion_accesos": 0,
            "smtp_port": 70000,
        },
    )
    assert r_cfg.status_code == 422

    # Fechas malformadas en logs no devuelven 500
    r_log = sec_client.get("/api/logs/auditoria?hasta=fecha-invalida", headers=admin_headers)
    assert r_log.status_code in (400, 422)


def test_csv_formula_injection_mitigated(sec_client, sec_db):
    sec_db.add(api.Evento(tipo_evento="CREAR_NODO", username="admin", detalle="=CMD('calc')"))
    sec_db.commit()
    resp = sec_client.get("/api/exportar/auditoria", headers=_auth_headers("admin"))
    assert resp.status_code == 200
    assert "'=CMD('calc')" in resp.text


def test_static_hardening_esp32_and_web():
    esp32_code = (ROOT_DIR / "esp32" / "main.cpp").read_text(encoding="utf-8")
    assert ".setInsecure(" not in esp32_code
    assert "setCACert(ROOT_CA)" in esp32_code
    assert "https://hisens.nex-biomedicina.com.ar" in esp32_code
    assert "ISRG Root X1" in esp32_code
    assert "MIIFazCCA1OgAwIBAgIRAIIQz7DSQONZRGPgu2OCiwAw" in esp32_code

    for js_name in ("app.js", "registros.js", "nodos.js", "usuarios.js", "alarmas.js"):
        js_code = (ROOT_DIR / "web" / js_name).read_text(encoding="utf-8")
        assert ".innerHTML" not in js_code, f"Uso residual de innerHTML en web/{js_name}"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
