"""Opt-in real HTTP/worker regressions: MESHMELT_RUN_INTERFACE_E2E=1 python -m unittest tests.test_interface_end_to_end -v.

Uses existing local OCCT runtime and source assets; no external services. Plane Radar
comes from MESHMELT_PLANE_RADAR_ZIP or the user's existing Downloads archive.
"""
from email.message import Message
import json
import os
from pathlib import Path
import socket
import threading
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import zipfile


@unittest.skipUnless(os.environ.get('MESHMELT_RUN_INTERFACE_E2E')=='1','opt-in actual geometry/HTTP regression')
class InterfaceEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn
        from fastapi import FastAPI
        import converter_app.mesh_routes as routes
        from converter_app.services.mesh_jobs import MeshJobs
        cls.routes=routes;cls.previous_jobs=routes.jobs
        cls.root=Path(__file__).resolve().parents[1]/'data/interface-validation'/time.strftime('api-%Y%m%d-%H%M%S')
        cls.jobs=routes.jobs=MeshJobs(root=cls.root/'jobs')
        app=FastAPI();app.include_router(routes.router,prefix='/api')
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128)
        cls.base=f'http://127.0.0.1:{sock.getsockname()[1]}/api/mesh'
        cls.server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False))
        cls.thread=threading.Thread(target=cls.server.run,kwargs={'sockets':[sock]},daemon=True);cls.thread.start()
        for _ in range(100):
            if cls.server.started:break
            time.sleep(.05)
        assert cls.server.started
        cls.evidence=[]

    @classmethod
    def tearDownClass(cls):
        (cls.root/'results.json').write_text(json.dumps(cls.evidence,indent=2))
        cls.server.should_exit=True;cls.thread.join(10);cls.jobs.close();cls.routes.jobs=cls.previous_jobs
        print('Interface evidence:',cls.root,flush=True)

    def request(self,path,body=None,content_type='application/json'):
        data=None if body is None else (json.dumps(body).encode() if isinstance(body,dict) else body)
        headers={'Content-Type':content_type} if data is not None else {}
        with urlopen(Request(self.base+path,data=data,headers=headers),timeout=15) as response:
            self.last_headers=response.headers
            raw=response.read()
            return json.loads(raw) if 'application/json' in response.headers.get('content-type','') else raw

    def upload(self,data,name):
        boundary='meshmelt-interface-test'
        body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+data+f'\r\n--{boundary}--\r\n'.encode())
        return self.request('/jobs',body,f'multipart/form-data; boundary={boundary}')

    def wait(self,job):
        started=time.monotonic()
        while True:
            current=self.request('/jobs/'+job['id'])
            if current['status'] not in ('preparing','running'):return current
            if time.monotonic()-started>900:self.fail('Test observation budget exceeded; last progress: '+str(current.get('progress')))
            time.sleep(.2)

    def box(self):
        import trimesh
        data=trimesh.creation.box(extents=[10,12,14]).export(file_type='stl')
        job=self.wait(self.upload(data,'box.stl'))
        self.assertEqual(job['status'],'ready',job.get('error'))
        return job

    def convert(self,source,mode,strategy='generic'):
        submitted=self.request('/jobs/'+source['id']+'/convert',{'policy':mode,'strategy':strategy,'tolerance_mm':.01})
        # Preprocessing metadata must survive the immediate conversion response.
        self.assertEqual(submitted['source_info']['health']['triangles'],source['source_info']['health']['triangles'])
        job=self.wait(submitted)
        self.evidence.append({'name':job['name'],'policy':mode,'strategy':strategy,'status':job['status'],'id':job['id'],
                              'download_ready':job['step_download_ready'],'error':job.get('error'),
                              'faces':(job.get('quality') or {}).get('step_quality',{}).get('surface_type_counts')})
        return job

    def assert_step(self,job):
        self.assertTrue(job['step_download_ready'],job.get('error'))
        step=self.request('/jobs/'+job['id']+'/download/step')
        disposition=Message();disposition['Content-Disposition']=self.last_headers.get('Content-Disposition','')
        self.assertEqual(disposition.get_filename(),Path(job['name']).stem+'_meshmelt.step')
        self.assertTrue(step.startswith(b'ISO-10303-21;'))
        self.assertIn(b'END-ISO-10303-21;',step)
        self.assertEqual(len(step),job['step_size_bytes'])
        self.assertTrue(job['candidate_analysis_ready'])
        analysis=self.request('/jobs/'+job['id']+'/analysis')
        counts=job['quality']['step_quality']['surface_type_counts']
        self.assertEqual(analysis['face_count'],sum(counts.values()))
        self.assertIn('exact_curve_on_surface_valid',self.request('/jobs/'+job['id']+'/download/log').decode(errors='replace'))

    def test_01_success_and_step_download_in_all_modes(self):
        for mode in ('analytic','mesh','faceted'):
            job=self.convert(self.box(),mode)
            self.assert_step(job)
            q=job['quality']
            self.assertEqual('exact_curve_on_surface_valid' in q['required_acceptance_checks'],mode=='mesh')

    def test_02_failed_conversion_explains_specific_failure_and_blocks_download(self):
        job=self.convert(self.box(),'analytic','smooth_dome')
        self.assertEqual(job['status'],'failed')
        self.assertIn('No STEP is approved',job['error'])
        self.assertIn('source is preserved',job['error'])
        self.assertIn('Choose Auto or another recovery method',job['error'])
        self.assertNotIn('Traceback',job['error'])
        with self.assertRaises(HTTPError) as error:self.request('/jobs/'+job['id']+'/download/step')
        self.assertEqual(error.exception.code,409)
        self.assertIn('Traceback',self.request('/jobs/'+job['id']+'/download/log').decode(errors='replace'))
        self.assertTrue(self.request('/jobs/'+job['id']+'/download/original'))

    def test_03_user_cancellation_stops_geometry_worker_and_preserves_source(self):
        source=self.box()
        job=self.request('/jobs/'+source['id']+'/convert',{'policy':'analytic','strategy':'general_smooth','tolerance_mm':.01})
        for _ in range(100):
            if self.jobs.process_job==job['id'] and self.jobs.process:break
            time.sleep(.01)
        process=self.jobs.process;self.assertIsNotNone(process)
        started=time.monotonic();self.request('/jobs/'+job['id']+'/cancel',{})
        cancelled=self.wait(job)
        self.assertLess(time.monotonic()-started,6)
        self.assertEqual(cancelled['status'],'cancelled')
        self.assertIsNotNone(process.poll())
        self.assertFalse(cancelled['step_download_ready'])
        self.assertTrue(self.request('/jobs/'+job['id']+'/download/original'))
        self.evidence.append({'case':'cancel','status':cancelled['status'],'seconds':time.monotonic()-started})
        self.assert_step(self.convert(cancelled,'faceted'))

    def test_04_plane_radar_auto_regression(self):
        archive=Path(os.environ.get('MESHMELT_PLANE_RADAR_ZIP',str(Path.home()/'Downloads/Plane Radar v3_stls.zip')))
        if not archive.is_file():self.skipTest('Existing Plane Radar archive not found')
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                if not name.lower().endswith('.stl'):continue
                source=self.wait(self.upload(z.read(name),Path(name).name))
                self.assertEqual(source['status'],'ready',source.get('error'))
                job=self.convert(source,'analytic','auto')
                self.assert_step(job)
                self.assertTrue(job['quality']['acceptance']['valid_complete_solid'])
                self.assertTrue(job['quality']['acceptance']['manifold_step_topology'])

    def test_05_open_geometry_blocks_conversion_and_step_download(self):
        import trimesh
        mesh=trimesh.creation.box(extents=[10,12,14])
        mesh.update_faces(mesh.face_normals[:,2]<.9)
        data=mesh.export(file_type='stl')
        source=self.wait(self.upload(data,'open-box.stl'))
        self.assertEqual(source['status'],'ready')
        self.assertNotEqual(source['repair']['status'],'ready')
        with self.assertRaises(HTTPError) as failure:
            self.request('/jobs/'+source['id']+'/convert',{'policy':'faceted','strategy':'generic','tolerance_mm':.01})
        self.assertEqual(failure.exception.code,400)
        message=json.loads(failure.exception.read())['detail']
        self.assertIn('repair is incomplete',message)
        self.assertFalse(source['step_download_ready'])
        with self.assertRaises(HTTPError) as blocked:self.request('/jobs/'+source['id']+'/download/step')
        self.assertEqual(blocked.exception.code,409)
        self.assertEqual(self.request('/jobs/'+source['id']+'/download/original'),data)
        self.evidence.append({'case':'open-geometry','status':source['repair']['status'],'error':message,'download_status':409})

    def test_06_bundled_samples_import_and_presets(self):
        assets=Path(__file__).resolve().parents[1]/'frontend/public/assets/samples'
        for name,faces in [('Lotus-Petal.stl',52254),('Twisted-Flower-Vase.stl',58080)]:
            data=(assets/name).read_bytes()
            source=self.wait(self.upload(data,name))
            self.assertEqual(source['status'],'ready',source.get('error'))
            self.assertTrue(source['source_preview_ready'])
            self.assertEqual(source['source_info']['original_health']['triangles'],faces)
            self.assertIsNone(source.get('intent'))
            self.assertIsNone(source.get('policy'))
            self.assertEqual(self.request('/jobs/'+source['id']+'/download/original'),data)
            self.evidence.append({'case':'bundled-sample-import','name':name,'source_faces':faces,'working_faces':source['source_info']['health']['triangles'],'repair_status':source['repair']['status'],'preview_ready':True,'original_sha256':source['source_info']['original_upload_sha256']})
        bolt=self.wait(self.request('/samples/bolt',{}))
        self.assertEqual(bolt['status'],'ready',bolt.get('error'))
        self.assertTrue(bolt['source_preview_ready'])
        self.assertEqual(bolt['source_info']['original_health']['triangles'],26062)
        self.assertEqual(bolt['intent'],{'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8})
        self.evidence.append({'case':'bundled-sample-import','name':'Bolt_Test.stl','source_faces':26062,'repair_status':bolt['repair']['status'],'preview_ready':True,'intent':bolt['intent']})

    def test_07_step_download_uses_unicode_original_filename(self):
        import trimesh
        data=trimesh.creation.box(extents=[10,12,14]).export(file_type='stl')
        source=self.wait(self.upload(data,'radar.body v3 花.stl'))
        self.assertEqual(source['status'],'ready',source.get('error'))
        job=self.convert(source,'faceted')
        self.assert_step(job)
        self.evidence.append({'case':'source-derived-download-filename','source_name':job['name'],'download_filename':'radar.body v3 花_meshmelt.step'})


if __name__=='__main__':unittest.main()
