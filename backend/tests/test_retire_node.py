import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from backend.tests.test_node_lifecycle import api, db, client, admin_headers

NODE_ID = "HELADERA-LABORAT-CA55"
ROM = "2830C3330000005F"


def seed(db):
    node = api.Nodo(id=NODE_ID, nombre_equipo="Heladera", area="Laboratorio",
                    estado="ACTIVE", is_active=True, mac_address="AA:BB:CC:DD:CA:55",
                    hardware_id="ESP32-DDCA55", api_key_hash=api.get_password_hash("secret"))
    db.add(node)
    db.flush()
    db.add(api.Sensor(id=ROM, id_nodo=NODE_ID, tipo="Temperatura", alarm_state="PENDING_ALTA"))
    db.flush()
    db.add(api.TelemetrySample(device_id=NODE_ID, sequence=1))
    db.flush()
    sample = db.query(api.TelemetrySample).one()
    db.add(api.Lectura(id_nodo=NODE_ID, id_sensor=ROM, sequence=1, sample_id=sample.id, valor=4.21, status="OK"))
    db.add(api.HistoricalMeasurement(node_id=NODE_ID, sensor_id=ROM, temperature=4.21, status="Normal"))
    db.commit()


def test_retire_string_id_keeps_history_and_revokes_key(client, db):
    seed(db)
    queries = []

    def capture(execute_state):
        if execute_state.is_select:
            queries.append(str(execute_state.statement.compile(dialect=postgresql.dialect())))

    event.listen(db, "do_orm_execute", capture)
    try:
        response = client.request("DELETE", f"/api/nodes/{NODE_ID}", headers=admin_headers(), json={"reason": "Fin de servicio"})
    finally:
        event.remove(db, "do_orm_execute", capture)
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/json'
    result = response.json()
    assert set(result) == {"status", "node_id", "is_active", "retired_at"}
    assert result["node_id"] == NODE_ID and result["status"] == "retired" and result["is_active"] is False
    assert datetime.datetime.fromisoformat(result['retired_at']).utcoffset() == datetime.timedelta(0)
    locked = [q for q in queries if "FOR UPDATE" in q]
    assert any("FOR UPDATE OF nodos" in q for q in locked)
    assert all("JOIN" not in q for q in locked)
    node = db.get(api.Nodo, NODE_ID)
    assert node.estado == "RETIRED" and not node.is_active
    assert node.api_key_hash is node.mac_address is node.hardware_id is None
    assert node.retired_at is not None
    assert db.get(api.Sensor, ROM).alarm_state == "NORMAL"
    for model in (api.Sensor, api.TelemetrySample, api.Lectura, api.HistoricalMeasurement):
        assert db.query(model).count() == 1
    assert db.query(api.Lectura).one().valor == 4.21
    audit = db.query(api.NodeEvent).filter_by(event_type="retired").one()
    assert audit.node_id == NODE_ID and audit.username == 'admin'
    assert audit.old_mac_address == 'AA:BB:CC:DD:CA:55' and audit.reason == 'Fin de servicio'
    assert db.query(api.Evento).filter_by(tipo_evento="BAJA_NODO").count() == 1
    telemetry = client.post('/api/v1/telemetry', headers={'Authorization': f'Bearer {NODE_ID}.secret'},
                            json={'firmware': 'test', 'samples': [{'sequence': 2, 'readings': []}]})
    assert telemetry.status_code == 401
    assert client.delete(f'/api/nodes/{NODE_ID}', headers=admin_headers()).status_code == 409
    assert db.query(api.NodeEvent).count() == 1
    print('Verified DELETE response:', response.status_code, result)


@pytest.mark.parametrize('body, expected_reason', [
    (None, None),
    ('null', None),
    ('{}', None),
    ('{"reason": null}', None),
    ('{"reason": "asd"}', 'asd'),
])
def test_optional_retirement_body(client, db, body, expected_reason):
    seed(db)
    response = client.request(
        'DELETE', f'/api/nodes/{NODE_ID}', content=body,
        headers={**admin_headers(), 'Content-Type': 'application/json'},
    )
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'retired'
    assert db.query(api.NodeEvent).one().reason == expected_reason


@pytest.mark.parametrize('body', ['{"reason": 123}', '{', '{"reason": "' + 'x' * 501 + '"}'])
def test_invalid_retirement_body_does_not_mutate_node(client, db, body):
    seed(db)
    response = client.request(
        'DELETE', f'/api/nodes/{NODE_ID}', content=body,
        headers={**admin_headers(), 'Content-Type': 'application/json'},
    )
    assert response.status_code == 422, response.text
    assert db.get(api.Nodo, NODE_ID).is_active
    assert db.query(api.NodeEvent).count() == 0


def test_missing_node_is_404(client, db):
    with patch.object(db, 'rollback', wraps=db.rollback) as rollback:
        response = client.delete('/api/nodes/NO-EXISTE', headers=admin_headers())
        assert response.status_code == 404
        assert response.json() == {'detail': 'Nodo no encontrado'}
        rollback.assert_called_once()


@pytest.mark.parametrize('stage', ['query', 'audit', 'commit'])
def test_failure_rolls_back_entire_retirement(client, db, stage):
    seed(db)
    original_query = db.query

    def failing_query(*entities, **kwargs):
        if entities == (api.Nodo,):
            raise SQLAlchemyError('database failure')
        return original_query(*entities, **kwargs)

    fault = (patch.object(db, 'query', side_effect=failing_query) if stage == 'query' else
             patch.object(api, '_record_node_event', side_effect=SQLAlchemyError('audit failure')) if stage == 'audit' else
             patch.object(db, 'commit', side_effect=SQLAlchemyError('commit failure')))
    with fault, patch.object(db, 'rollback', wraps=db.rollback) as rollback:
        response = client.delete(f'/api/nodes/{NODE_ID}', headers=admin_headers())
        assert response.status_code == 500
        assert response.json() == {'detail': 'No se pudo dar de baja el nodo'}
        rollback.assert_called_once()
    node = db.get(api.Nodo, NODE_ID)
    assert node.is_active and node.estado == 'ACTIVE' and node.retired_at is None
    assert node.api_key_hash and node.mac_address and node.hardware_id
    assert db.get(api.Sensor, ROM).alarm_state == 'PENDING_ALTA'
    assert db.query(api.NodeEvent).count() == db.query(api.Evento).count() == 0
    assert db.query(api.Lectura).count() == db.query(api.HistoricalMeasurement).count() == 1
