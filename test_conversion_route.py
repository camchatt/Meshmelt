import unittest,asyncio,json
from unittest.mock import patch,MagicMock
from fastapi import FastAPI
from converter_app import mesh_routes


class ConversionRouteTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI();app.include_router(mesh_routes.router,prefix='/api')
        self.app=app

    def post(self,body):
        payload=json.dumps(body).encode();messages=[]
        async def receive():return {'type':'http.request','body':payload,'more_body':False}
        async def send(message):messages.append(message)
        scope={'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':'POST',
               'scheme':'http','path':'/api/mesh/jobs/source/convert','raw_path':b'/api/mesh/jobs/source/convert',
               'root_path':'','query_string':b'','headers':[(b'host',b'test'),(b'content-type',b'application/json')],
               'server':('test',80),'client':('test',1234),'state':{}}
        asyncio.run(self.app(scope,receive,send))
        status=next(m['status'] for m in messages if m['type']=='http.response.start')
        content=b''.join(m.get('body',b'') for m in messages if m['type']=='http.response.body')
        return status,json.loads(content)

    def test_normal_defaults_and_parameters_reach_job_service(self):
        for body,policy,tolerance in [({},'analytic',.01),({'policy':'mesh','tolerance_mm':.02},'mesh',.02),({'policy':'faceted'},'faceted',.01)]:
            service=MagicMock();service.convert.return_value={'id':'candidate','policy':policy}
            with patch.object(mesh_routes,'jobs',service):status,response=self.post(body)
            self.assertEqual(status,202,response)
            service.convert.assert_called_once_with('source',policy,tolerance,intent=None,strategy='auto',strategy_options=None)

    def test_confirmed_intent_reaches_service_and_conflicting_policy_is_rejected(self):
        intent={'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8}
        service=MagicMock();service.convert.return_value={'id':'candidate','intent':intent}
        with patch.object(mesh_routes,'jobs',service):status,response=self.post({'intent':intent})
        self.assertEqual(status,202,response)
        service.convert.assert_called_once_with('source','analytic',.01,intent=intent,strategy='auto',strategy_options=None)
        service.reset_mock()
        with patch.object(mesh_routes,'jobs',service):status,response=self.post({'policy':'mesh','intent':intent})
        self.assertEqual(status,422,response);service.convert.assert_not_called()

    def test_incomplete_nonpositive_boolean_and_extra_intent_rejected(self):
        good={'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8}
        bad=[{}, {**good,'thread_pitch_mm':0}, {**good,'thread_pitch_mm':True},
             {**good,'head_diameter_mm':None},
             {**good,'standard':'M10'}, {**good,'thread_pitch_mm':'1.5'}]
        for intent in bad:
            service=MagicMock()
            with patch.object(mesh_routes,'jobs',service):status,response=self.post({'intent':intent})
            self.assertEqual(status,422,response);service.convert.assert_not_called()

    def test_removed_mode_and_unknown_parameters_are_rejected(self):
        for body in ({'fast_mode':True},{'fast_mode':False},{'unknown_option':True}):
            service=MagicMock()
            with patch.object(mesh_routes,'jobs',service):status,response=self.post(body)
            self.assertEqual(status,422,response)
            service.convert.assert_not_called()

    def test_invalid_policy_and_tolerance_are_rejected(self):
        for body in ({'policy':'unknown'},{'tolerance_mm':0},{'tolerance_mm':-1}):
            service=MagicMock()
            with patch.object(mesh_routes,'jobs',service):status,response=self.post(body)
            self.assertEqual(status,422,response)
            service.convert.assert_not_called()


    def test_dense_modes_reach_worker_and_enforce_full_mesh_limit(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from converter_app.services.mesh_jobs import MeshJobs, MAX_CAD_TRIANGLES

        for body in ({'strategy': 'general_smooth'}, {'policy': 'faceted'}):
            with self.subTest(body=body), TemporaryDirectory() as root:
                service = MeshJobs(root)
                self.addCleanup(service.close)
                service.current_project = 'source'
                source = Path(root) / 'source'
                source.mkdir()
                health = {'triangles': MAX_CAD_TRIANGLES + 1}
                mesh = {'status': 'ready', 'name': 'dense.stl', 'created_at': 0, 'source_info': {'health': health}}
                with patch.object(mesh_routes, 'jobs', service), patch.object(service, 'get', return_value=mesh), patch.object(service, 'folder', return_value=source), patch.object(service.pool, 'submit') as submit:
                    status, response = self.post(body)
                    self.assertEqual(status, 400, response)
                    submit.assert_not_called()
                    health['triangles'] = 60_000
                    status, response = self.post(body)
                    self.assertEqual(status, 202, response)
                    submit.assert_called_once()

if __name__=='__main__':unittest.main()
