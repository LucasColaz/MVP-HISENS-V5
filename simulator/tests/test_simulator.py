import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sim_server as server


class SimulatorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls = []

        async def receive(request):
            body = json.loads(request.content)
            self.calls.append((request, body))
            return httpx.Response(200, json={"accepted_sequences": [body["samples"][0]["sequence"]],
                                             "duplicate_sequences": [], "rejected_sequences": []})

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(receive))
        self.sim = server.Simulator(Path(self.tmp.name) / "sim_state.json", self.client)
        server.app.state.sim = self.sim
        self.ui = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://simulator")

    async def asyncTearDown(self):
        await self.sim.close()
        await self.client.aclose()
        await self.ui.aclose()
        self.tmp.cleanup()

    async def create(self, **kwargs):
        response = await self.ui.post("/api/nodes", json=kwargs)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def test_payload_headers_fault_and_persistence(self):
        node = await self.create(api_key="device.secret", sensors=[server.Sensor(value=4.21).model_dump(), server.Sensor(mode="fault").model_dump()])
        self.assertFalse(node['running'])
        result = await self.ui.post(f"/api/nodes/{node['id']}/pulse")
        self.assertEqual(result.status_code, 200, result.text)
        request, body = self.calls[0]
        self.assertEqual(str(request.url), server.DEFAULT_URL + '/api/v1/telemetry')
        self.assertEqual(request.headers['Authorization'], 'Bearer device.secret')
        self.assertNotIn('X-API-Key', request.headers)
        self.assertEqual(body['mac_address'], node['mac_address'])
        self.assertEqual(len(body['samples']), 1)
        readings = body['samples'][0]['readings']
        self.assertEqual(readings[0]['value'], 4.21)
        self.assertEqual(readings[1]['value'], None)
        self.assertEqual(readings[1]['status'], 'SENSOR_DISCONNECTED')
        self.assertEqual(set(readings[0]), {'sensor_id', 'type', 'value', 'status'})
        reloaded = server.Simulator(self.sim.path)
        self.assertEqual(reloaded.state.nodes[0].next_sequence, node['next_sequence'] + 1)
        self.assertEqual(reloaded.state.nodes[0].api_key, 'device.secret')
        self.assertEqual(len(reloaded.logs), 0)

    async def test_concurrent_pulses_unique_sequences_and_log_bound(self):
        node = await self.create()
        await asyncio.gather(*(self.sim.pulse(node['id']) for _ in range(35)))
        seqs = [body['samples'][0]['sequence'] for _, body in self.calls]
        self.assertEqual(len(set(seqs)), 35)
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(self.sim.logs), 30)
        self.assertEqual(self.sim.logs[0]['id'], 6)
        self.assertNotIn('Authorization', self.calls[0][0].headers)

    async def test_crud_global_control_and_target(self):
        a, b = await self.create(), await self.create()
        response = await self.ui.put('/api/settings', json={'target_url':'http://localhost:8000/'})
        self.assertEqual(response.json()['endpoint'], 'http://localhost:8000/api/v1/telemetry')
        self.assertEqual((await self.ui.put('/api/settings', json={'target_url':'file:///tmp'})).status_code, 422)
        await self.ui.post('/api/running', json={'running':True})
        await asyncio.sleep(.03)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.sim.tasks), 2)
        await self.ui.post('/api/running', json={'running':False})
        await asyncio.sleep(.03)
        self.assertEqual(len(self.sim.tasks), 0)
        await self.ui.delete('/api/nodes/' + a['id'])
        self.assertEqual(len((await self.ui.get('/api/state')).json()['nodes']), 1)
        self.assertEqual((await self.ui.post('/api/nodes/'+a['id']+'/pulse')).status_code, 404)

    async def test_edit_sensors_and_identity_conflicts(self):
        node = await self.create()
        data = {k:v for k,v in node.items() if k not in ('id','next_sequence')}
        data['sensors'].append(server.Sensor(mode='ramp_up').model_dump())
        result = await self.ui.put('/api/nodes/'+node['id'], json=data)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(result.json()['sensors']), 2)
        self.assertEqual((await self.ui.post('/api/nodes', json={'mac_address':node['mac_address']})).status_code, 409)
        self.assertEqual((await self.ui.post('/api/nodes', json={'sensors':data['sensors']})).status_code, 409)
        self.assertEqual((await self.ui.post('/api/nodes', json={'interval_sec':0})).status_code, 422)
        self.assertEqual((await self.ui.post('/api/nodes', json={'api_key':'key\r\ninjection'})).status_code, 422)

    async def test_worker_survives_network_errors(self):
        async def fail(request):
            raise httpx.ConnectError('offline', request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
            self.sim.client = client
            node = await self.create(interval_sec=.5, running=True)
            await asyncio.sleep(.6)
            await self.ui.post('/api/nodes/'+node['id']+'/running', json={'running':False})
            await asyncio.sleep(.02)
            self.assertGreaterEqual(len(self.sim.logs), 2)
            self.assertIsNone(self.sim.logs[0]['status_code'])
            self.assertIn('ConnectError', self.sim.logs[0]['response'])

    async def test_pending_and_rejected_response_visible(self):
        async def receive(request):
            return httpx.Response(202, json={'status':'pending'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            self.sim.client = client
            node = await self.create()
            result = await self.sim.pulse(node['id'])
            self.assertEqual(result['status_code'],202)
            self.assertIn('pending',result['response'])

    async def test_static_page_and_generators(self):
        result = await self.ui.get('/')
        self.assertEqual(result.status_code, 200)
        self.assertIn('Start All', result.text)
        rom = (await self.ui.post('/api/sensors/new')).json()['sensor_id']
        self.assertTrue(rom.startswith('28'))
        self.assertEqual(len(rom), 16)
        crc=0
        for value in bytes.fromhex(rom):
            for _ in range(8):
                mix=(crc ^ value)&1
                crc >>= 1
                if mix: crc ^= 0x8C
                value >>= 1
        self.assertEqual(crc,0)
        mac=(await self.ui.post('/api/mac/new')).json()['mac_address']
        self.assertEqual(int(mac[:2],16)&3,2)


class ValueTests(unittest.TestCase):
    def test_modes(self):
        s=server.Sensor(value=20, started_at=100, amplitude=2, period_sec=120)
        self.assertEqual(server.sensor_value(s,130),20)
        s.mode='realistic'
        self.assertEqual(server.sensor_value(s,130),22)
        self.assertEqual(server.sensor_value(s,190),18)
        s.mode='ramp_up'; s.ramp_per_min=3
        self.assertEqual(server.sensor_value(s,160),23)
        self.assertEqual(server.sensor_value(s,10000),125)
        s.mode='fault'
        self.assertEqual(server.sensor_value(s,100),-127)

    def test_corrupt_state_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            path.write_text('{broken',encoding='utf-8')
            with self.assertRaises(ValueError): server.Simulator(path)
            self.assertEqual(path.read_text(),'{broken')

    def test_urls(self):
        for base in ['http://localhost:8000','https://example.org/api/v1/telemetry/']:
            self.assertTrue(server.telemetry_url(base).endswith('/api/v1/telemetry'))
        for bad in ['ftp://example.org','https://user:pass@example.org','https://example.org/other','https://example.org?a=b']:
            with self.assertRaises(ValueError):server.telemetry_url(bad)


if __name__ == '__main__':
    unittest.main()
