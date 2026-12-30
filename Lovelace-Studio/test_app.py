import base64, io, json, tempfile, threading, unittest, zipfile, http.client
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import app, capture, yaml
from unittest.mock import patch
from test_dashboard_manager import FakeCore, TARGET

class StudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old_root,self.old_share,self.old_ip=app.ROOT,app.SHARE,app.INGRESS_IP
        app.ROOT=Path(self.tmp.name)/"ha"
        app.SHARE=Path(self.tmp.name)/"share"
        app.SHARE.mkdir()
        store=app.ROOT/".storage"
        store.mkdir(parents=True)
        (app.ROOT/".HA_VERSION").write_text("2026.12.3")
        (store/"lovelace.lovelace").write_text(json.dumps({"data":{"config":{"views":[{"title":"Home","path":"default_view"},{"title":"Cameras","path":"cameras"}],"access_token":"test"}}}))
        (store/"core.entity_registry").write_text(json.dumps({"data":{"entities":[{"entity_id":"sensor.battery","unique_id":"private","original_device_class":"battery"}]}}))
        (store/"auth").write_text('{"private":"do not export"}')
        (app.ROOT/"themes").mkdir()
        (app.ROOT/"themes"/"dark.yaml").write_text("Dark:\n  primary-color: '#123456'\n  custom-secret: !secret test\n")
        (app.ROOT/"themes"/"secrets.yaml").write_text("password: should-not-be-read")
        self.server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.url=f"http://127.0.0.1:{self.server.server_port}"
    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        app.ROOT,app.SHARE,app.INGRESS_IP=self.old_root,self.old_share,self.old_ip
        self.tmp.cleanup()
    def test_collect(self):
        data=app.collect()
        self.assertEqual(data["lovelace.lovelace.json"]["data"]["config"]["access_token"],"[REDACTED]")
        self.assertNotIn("unique_id",data["core.entity_registry.json"]["entities"][0])
        self.assertNotIn("auth.json",data)
        self.assertNotIn("themes/secrets.yaml.json",data)
        self.assertEqual(data["themes/dark.yaml.json"]["Dark"]["custom-secret"],"[REDACTED]")
        self.assertEqual(len(app.capture_plan(data)["pages"]),2)
        self.assertEqual(len(capture.plan_pages(app.capture_plan(data))),1)
    def test_zip(self):
        fake_jpeg=b"\xff\xd8image\xff\xd9"
        body=app.make_zip(app.collect(),{"images":[{"name":"../image.jpg","data":base64.b64encode(fake_jpeg).decode()}],"metadata":[{"entity_id":"sensor.battery","state":"22","password":"secret"}]})
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("screenshots/01-image.jpg", z.namelist())
            self.assertNotIn("password",json.loads(z.read("live_metadata.json"))[0])
        path=app.save_local(body)
        self.assertTrue((app.SHARE/"lovelace-studio"/Path(path).name).is_file())
        with self.assertRaises(ValueError):
            app.make_zip({},{"images":[{"data":base64.b64encode(b"html").decode()}]})
    def test_http(self):
        with self.assertRaises(HTTPError) as ctx:
            urlopen(self.url+"/")
        self.assertEqual(ctx.exception.code,403)
        app.INGRESS_IP="127.0.0.1"
        self.assertIn(b"Update a dashboard",urlopen(self.url+"/").read())
        page=urlopen(self.url+"/").read()
        self.assertIn(b"Configuration discovery",page)
        self.assertIn(b"Choose updated YAML file",page)
        self.assertIn(b'id="dm-ack"',page)
        self.assertNotIn(b'id="dm-confirm"',page)
        self.assertIn(b'id="dm-diff-panel"',page)
        self.assertEqual(json.loads(urlopen(self.url+"/api/status").read())["entities"],1)
        data=json.dumps({"images":[],"metadata":None}).encode()
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(self.url+"/api/export",data=data,headers={"Content-Type":"application/json"}))
        self.assertEqual(ctx.exception.code,403)
        req=Request(self.url+"/api/export",data=data,headers={"Content-Type":"application/json","X-Studio-CSRF":app.CSRF})
        with urlopen(req) as r:
            self.assertEqual(r.headers.get_content_type(),"application/zip")
            self.assertIn("attachment",r.headers["Content-Disposition"])
            with zipfile.ZipFile(io.BytesIO(r.read())) as z:self.assertIsNone(z.testzip())
        req=Request(self.url+"/api/save",data=data,headers={"Content-Type":"application/json","X-Studio-CSRF":app.CSRF})
        self.assertTrue(json.loads(urlopen(req).read())["path"].startswith("/share/lovelace-studio/"))
    def test_streamed_ingress(self):
        app.INGRESS_IP="127.0.0.1"
        body=json.dumps({"images":[],"metadata":None}).encode()
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=5)
        conn.request("POST","/api/export",body=iter([body[:10],body[10:]]),
                     headers={"Content-Type":"application/json","X-Studio-CSRF":app.CSRF},
                     encode_chunked=True)
        with conn.getresponse() as response:
            self.assertEqual(response.status,200)
            with zipfile.ZipFile(io.BytesIO(response.read())) as z:self.assertIsNone(z.testzip())
        conn.close()
        with urlopen(self.url+"/api/configuration-export") as response:
            self.assertEqual(response.headers.get_content_type(),"application/zip")
            with zipfile.ZipFile(io.BytesIO(response.read())) as z:self.assertIsNone(z.testzip())
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=5)
        conn.request("POST","/api/export",body=b"not-a-chunk\r\n",
                     headers={"Content-Type":"application/json","X-Studio-CSRF":app.CSRF,"Transfer-Encoding":"chunked"})
        with conn.getresponse() as response:self.assertEqual(response.status,400)
        conn.close()
    def test_dashboard_http_guard(self):
        app.INGRESS_IP="127.0.0.1"
        import dashboard_manager as dm
        core=FakeCore()
        manager=dm.DashboardManager(Path(self.tmp.name)/"backups",app.SHARE,lambda:core)
        def post(action, data, csrf=True):
            headers={"Content-Type":"application/json"}
            if csrf:headers["X-Studio-CSRF"]=app.CSRF
            with urlopen(Request(self.url+"/api/dashboard/"+action,data=json.dumps(data).encode(),headers=headers)) as resp:
                return json.loads(resp.read())
        with patch.object(app,"MANAGER",manager):
            with self.assertRaises(HTTPError) as err:post("list",{},False)
            self.assertEqual(err.exception.code,403)
            self.assertEqual(len(post("list",{})["dashboards"]),2)
            target={"path":TARGET["path"],"dashboard_id":TARGET["id"]}
            loaded=post("load",target)
            draft=loaded["yaml"].replace("Original","Edited")
            preview=post("preview",{**target,"baseline":loaded["baseline"],"yaml":draft})
            self.assertEqual(core.saves,[])
            with self.assertRaises(HTTPError) as err:post("apply",{"preview_id":preview["preview_id"],"confirm":TARGET["path"],"confirmed":False})
            self.assertEqual(err.exception.code,400)
            result=post("apply",{"preview_id":preview["preview_id"],"confirm":TARGET["path"],"confirmed":True})
            self.assertIn("backup_id",result)
            self.assertEqual(len(core.saves),1)
    def test_large_dashboard_preview_through_small_request_gateway(self):
        app.INGRESS_IP="127.0.0.1"
        import dashboard_manager as dm
        core=FakeCore()
        # Realistic 26-view payload, including emoji and multiline card text.
        config={"views":[{"path":f"view-{i}","title":f"Room {i}","cards":[{"type":"markdown","content":("🎮 Café \n"*2400)+"Original"}]} for i in range(26)]}
        core.data[TARGET["path"]]=config
        manager=dm.DashboardManager(Path(self.tmp.name)/"backups",app.SHARE,lambda:core)
        gateway_limit=96*1024
        request_sizes=[]
        def post(action,data):
            body=json.dumps(data).encode()
            request_sizes.append(len(body))
            if len(body)>gateway_limit:raise HTTPError(self.url,413,"Request Too Large",None,None)
            with urlopen(Request(self.url+"/api/dashboard/"+action,data=body,headers={"Content-Type":"application/json","X-Studio-CSRF":app.CSRF})) as resp:
                return json.loads(resp.read())
        with patch.object(app,"MANAGER",manager):
            target={"path":TARGET["path"],"dashboard_id":TARGET["id"]}
            loaded=post("load",target)
            target["baseline"]=loaded["baseline"]
            draft=loaded["yaml"].replace("Original","Edited",1)
            raw=draft.encode()
            self.assertGreater(len(raw),809*1024)
            with self.assertRaises(HTTPError) as err:post("preview",{**target,"yaml":draft})
            self.assertEqual(err.exception.code,413)
            request_sizes.clear()
            start=post("upload-start",{**target,"size":len(raw)})
            for offset in range(0,len(raw),start["chunk_size"]):
                part=raw[offset:offset+start["chunk_size"]]
                self.assertEqual(post("upload-part",{"upload_id":start["upload_id"],"offset":offset,"data":base64.b64encode(part).decode()})["received"],offset+len(part))
            preview=post("upload-finish",{"upload_id":start["upload_id"]})
            self.assertIn("Edited",preview["diff"])
            self.assertEqual(len(preview["proposed_views"]),26)
            self.assertEqual(core.saves,[])
            self.assertLessEqual(max(request_sizes),gateway_limit)
            self.assertEqual(dm.digest(manager.previews[preview["preview_id"]]["config"]),dm.digest(dm.parse_yaml(draft)))
            result=post("apply",{"preview_id":preview["preview_id"],"confirm":TARGET["path"],"confirmed":True})
            self.assertEqual(manager._read_backup(result["backup_id"])["config"],config)
            self.assertEqual(core.data[TARGET["path"]],dm.parse_yaml(draft))
            self.assertEqual(len(core.saves),1)
    def test_config(self):
        d=yaml.safe_load(Path("config.yaml").read_text())
        self.assertTrue(d["map"][0]["read_only"])
        self.assertTrue(d.get("homeassistant_api",False))
        self.assertTrue(d["panel_admin"])
        self.assertFalse(d.get("hassio_api",False))
        self.assertEqual(set(d["arch"]),{"amd64","aarch64"})

if __name__=="__main__": unittest.main(verbosity=2)
