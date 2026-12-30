import base64
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dashboard_manager as dm

OLD={"title":"Test","views":[{"title":"Home","path":"home","cards":[{"type":"markdown","content":"Original"}]}]}
NEW={"title":"Test","views":[{"title":"Home","path":"home","cards":[{"type":"markdown","content":"Updated"}]}]}
OTHER={"title":"Other","views":[{"title":"Other","path":"other"}]}
TARGET={"path":"premium-dark-test","id":"dashboard-test-id","title":"Test"}
TARGET2={"path":"other-test","id":"dashboard-other-id","title":"Other"}

class FakeCore:
    def __init__(self):
        self.data={TARGET["path"]:copy.deepcopy(OLD),TARGET2["path"]:copy.deepcopy(OTHER)}
        self.targets=[TARGET.copy(),TARGET2.copy()]
        self.saves=[]
        self.on_save=None
        self.load_count=0
        self.on_load=None
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def dashboards(self): return copy.deepcopy(self.targets)
    def load(self,path):
        self.load_count+=1
        if self.on_load: self.on_load(self,path)
        return copy.deepcopy(self.data[path])
    def save(self,path,config):
        self.saves.append(path)
        self.data[path]=copy.deepcopy(config)
        if self.on_save: self.on_save()

class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.dir=Path(self.temp.name)
        self.core=FakeCore()
        self.m=dm.DashboardManager(self.dir/"backups",self.dir/"share",lambda:self.core)
        self.select={"path":TARGET["path"],"dashboard_id":TARGET["id"]}
        self.load=self.m.dispatch("load",self.select)
        self.req={**self.select,"baseline":self.load["baseline"]}
    def tearDown(self): self.temp.cleanup()
    def preview(self,new=NEW):
        return self.m.dispatch("preview",{**self.req,"yaml":dm.as_yaml(new)})
    def apply(self,p,**kwargs):
        return self.m.dispatch("apply",{"preview_id":p["preview_id"],"confirm":TARGET["path"],"confirmed":True,**kwargs})
    def test_load_preview_apply_rollback(self):
        self.assertEqual(len(self.m.dispatch("list",{})["dashboards"]),2)
        self.assertEqual(dm.digest(dm.parse_yaml(self.load["yaml"])),dm.digest(OLD))
        p=self.preview()
        self.assertIn("Updated",p["diff"])
        self.assertEqual(self.core.saves,[])
        with self.assertRaises(dm.StudioError): self.apply(p,confirmed=False)
        with self.assertRaises(dm.StudioError): self.apply(p,confirm=TARGET2["path"])
        r=self.apply(p)
        ident=r["backup_id"]
        self.assertEqual(self.core.data[TARGET["path"]],NEW)
        self.assertEqual(self.core.data[TARGET2["path"]],OTHER)
        self.assertEqual(len(self.core.saves),1)
        backup=self.m._read_backup(ident)
        self.assertEqual(backup["config"],OLD)
        self.assertEqual((self.dir/"backups"/(ident+".json")).stat().st_mode&0o777,0o600)
        with self.assertRaises(dm.StudioError): self.apply(p)
        loaded=self.m.dispatch("load",self.select)
        req={**self.select,"baseline":loaded["baseline"]}
        listing=self.m.dispatch("backups",req)["backups"];self.assertEqual(len(listing),1)
        exported=self.m.dispatch("backup-download",{**req,"backup_id":ident})
        self.assertEqual(dm.parse_yaml(exported["yaml"]),OLD)
        restore=self.m.dispatch("restore-preview",{**req,"backup_id":ident})
        self.assertEqual(restore["operation"],"rollback")
        r2=self.apply(restore)
        self.assertEqual(self.core.data[TARGET["path"]],OLD)
        self.assertEqual(self.m._read_backup(r2["backup_id"])["config"],NEW)
        with self.assertRaises(dm.StudioError):
            self.m.dispatch("backup-delete",{**req,"backup_id":ident})
        self.m.dispatch("backup-delete",{**req,"backup_id":ident,"confirm":ident,"confirmed":True})
        self.assertEqual(len(self.m.dispatch("backups",req)["backups"]),1)
    def test_readable_view_change_summary(self):
        original={"views":[{"path":"a","title":"A","cards":[]},{"path":"b","title":"B"},
                           {"path":"c","title":"C"},{"path":"removed","title":"Removed"}],
                  "button_card_templates":{"x":{"name":"old"}}}
        new={"views":[{"path":"c","title":"C"},{"path":"a","title":"A","cards":[{"type":"markdown"}]},
                     {"path":"b","title":"B"},{"path":"added","title":"Added"}],
             "button_card_templates":{"x":{"name":"new"}}}
        c=dm.diff_preview(original,new)["changes"]
        self.assertEqual((c["added_count"],c["removed_count"],c["changed_count"],c["unchanged_count"]),(1,1,1,2))
        self.assertEqual(c["changed"][0]["path"],"a")
        self.assertEqual(c["removed"][0]["path"],"removed")
        self.assertEqual(c["root_keys"],["button_card_templates"])
        self.assertTrue(c["reordered"])
    def test_pathless_view_summary_and_root_changes(self):
        old={"views":[{"title":"No explicit path"}],"title":"Old"}
        new={"views":[{"title":"No explicit path"}],"title":"New"}
        c=dm.view_changes(old,new)
        self.assertEqual(c["unchanged_count"],1)
        self.assertEqual(c["root_count"],1)
        self.assertFalse(c["reordered"])
    def test_no_change(self):
        self.assertTrue(self.preview(OLD)["no_change"]);self.assertEqual(self.core.saves,[])
    def test_stale_before_preview(self):
        self.core.data[TARGET["path"]]["title"]="Manual edit"
        with self.assertRaisesRegex(dm.StudioError,"changed since it was loaded"): self.preview()
        self.assertEqual(self.core.saves,[])
    def test_stale_after_preview(self):
        p=self.preview();self.core.data[TARGET["path"]]["title"]="Manual edit"
        with self.assertRaisesRegex(dm.StudioError,"changed since preview"):self.apply(p)
        self.assertEqual(self.core.saves,[])
    def test_stale_during_backup(self):
        p=self.preview();after=self.core.load_count+2
        def change(core,path):
            if core.load_count==after:core.data[path]["title"]="Manual edit"
        self.core.on_load=change
        with self.assertRaisesRegex(dm.StudioError,"changed during backup"):self.apply(p)
        self.assertEqual(self.core.saves,[])
        self.assertEqual(len(list((self.dir/"backups").glob("*.json"))),1)
    def test_identity_changed(self):
        p=self.preview();self.core.targets[0]["id"]="replacement-id"
        with self.assertRaises(dm.StudioError):self.apply(p)
        self.assertEqual(self.core.saves,[])
    def test_backup_failure_blocks_save(self):
        p=self.preview()
        with patch.object(self.m,"_backup",side_effect=dm.StudioError("Storage unavailable",507)):
            with self.assertRaises(dm.StudioError):self.apply(p)
        self.assertEqual(self.core.saves,[])
    def test_save_response_lost_no_retry(self):
        p=self.preview()
        def timeout():raise dm.CoreError("Core timeout",503)
        self.core.on_save=timeout
        with self.assertRaisesRegex(dm.StudioError,"Backup retained"):self.apply(p)
        self.assertEqual(len(self.core.saves),1)
        self.assertEqual(len(list((self.dir/"backups").glob("*.json"))),1)
        with self.assertRaises(dm.StudioError):self.apply(p)
    def test_wrong_target_backup(self):
        b=self.apply(self.preview())["backup_id"]
        with self.assertRaises(dm.StudioError):
            self.m.dispatch("backup-download",{"path":TARGET2["path"],"dashboard_id":TARGET2["id"],"backup_id":b})
        with self.assertRaises(dm.StudioError):
            self.m.dispatch("backup-download",{**self.req,"backup_id":"../../secrets"})
    def test_share_only_on_explicit_action(self):
        self.assertFalse((self.dir/"share").exists())
        r=self.m.dispatch("share",self.req)
        self.assertTrue(r["path"].startswith("/share/lovelace-studio/"))
        p=self.dir/"share"/"lovelace-studio"/Path(r["path"]).name
        self.assertEqual(dm.parse_yaml(p.read_text()),OLD)
        self.assertEqual(p.stat().st_mode&0o777,0o600)
        self.assertEqual(self.core.saves,[])
    def test_expired_preview(self):
        p=self.preview();self.m.previews[p["preview_id"]]["expires"]=0
        with self.assertRaises(dm.StudioError):self.apply(p)
        self.assertEqual(self.core.saves,[])
    def test_corrupt_backup_rejected(self):
        ident=self.apply(self.preview())["backup_id"]
        path=self.dir/"backups"/(ident+".json")
        data=json.loads(path.read_text());data["config"]["title"]="Tampered";path.write_text(json.dumps(data))
        with self.assertRaisesRegex(dm.StudioError,"integrity"):self.m._read_backup(ident)
    def test_symlink_backup_rejected(self):
        ident=self.apply(self.preview())["backup_id"]
        path=self.dir/"backups"/(ident+".json")
        backup=(self.dir/"outside.json");path.rename(backup);path.symlink_to(backup)
        with self.assertRaises(dm.StudioError):self.m._read_backup(ident)
    def start_upload(self, data, **kwargs):
        return self.m.dispatch("upload-start", {**self.req, "size":len(data), **kwargs})["upload_id"]
    def part(self, ident, offset, data):
        return self.m.dispatch("upload-part", {"upload_id":ident, "offset":offset, "data":base64.b64encode(data).decode()})
    def finish(self, ident):
        return self.m.dispatch("upload-finish", {"upload_id":ident})
    def test_upload_unicode_stale_baseline_and_no_save(self):
        data=dm.as_yaml(NEW).encode()
        ident=self.start_upload(data)
        self.part(ident,0,data)
        self.core.data[TARGET["path"]]["title"]="Manual edit"
        with self.assertRaisesRegex(dm.StudioError,"changed since it was loaded"):
            self.finish(ident)
        self.assertEqual(self.core.saves,[])
        self.assertNotIn(ident,self.m.uploads)
    def test_upload_incomplete_invalid_and_cancel(self):
        data=b"x"*(dm.UPLOAD_CHUNK+1)
        ident=self.start_upload(data)
        with self.assertRaisesRegex(dm.StudioError,"incomplete"):self.finish(ident)
        with self.assertRaisesRegex(dm.StudioError,"out of sequence"):self.part(ident,1,data[:dm.UPLOAD_CHUNK])
        with self.assertRaisesRegex(dm.StudioError,"unexpected length"):self.part(ident,0,b"x")
        with self.assertRaisesRegex(dm.StudioError,"too large"):self.part(ident,0,data+b"xxx")
        with self.assertRaisesRegex(dm.StudioError,"encoding"):
            self.m.dispatch("upload-part",{"upload_id":ident,"offset":0,"data":"!!!!"})
        self.assertEqual(self.part(ident,0,data[:dm.UPLOAD_CHUNK])["received"],dm.UPLOAD_CHUNK)
        with self.assertRaisesRegex(dm.StudioError,"out of sequence"):self.part(ident,0,data[:dm.UPLOAD_CHUNK])
        self.m.dispatch("upload-cancel",{"upload_id":ident})
        with self.assertRaisesRegex(dm.StudioError,"expired"):self.finish(ident)
        self.assertEqual(self.core.saves,[])
    def test_upload_expiry_limits_and_invalid_utf8(self):
        with self.assertRaises(dm.StudioError):self.start_upload(b"x",size=dm.MAX_YAML+1)
        with self.assertRaises(dm.StudioError):self.start_upload(b"x",size=True)
        ids=[self.start_upload(b"x") for _ in range(dm.MAX_UPLOADS)]
        with self.assertRaisesRegex(dm.StudioError,"Too many"):self.start_upload(b"x")
        for ident in ids:self.m.uploads[ident]["expires"]=0
        ident=self.start_upload(b"\xff")
        self.assertEqual(len(self.m.uploads),1)
        self.part(ident,0,b"\xff")
        with self.assertRaisesRegex(dm.StudioError,"valid UTF-8"):self.finish(ident)
        self.assertEqual(self.core.saves,[])
    def test_bad_input(self):
        for raw in ["views: []","views: not-a-list","views: [wrong]","views: [{path: a}, {path: a}]",
                    "views: [{path: 1}]", "views: []\nviews: [{}]","views: [!include other.yaml]",
                    "views: [&x {}, *x]","views: [{ 1: value }]","views: [{x: .inf}]",
                    "views: [{}]\n---\nviews: [{}]","views: [!!python/object:os.system {}]"]:
            with self.subTest(raw=raw):
                with self.assertRaises(dm.StudioError):dm.parse_yaml(raw)
        self.assertEqual(self.core.saves,[])
    def test_roundtrip_scalars(self):
        data={"views":[{"on":"off","bool":True,"when":"2026-12-30","scientific":"1e3","num":1000.0,
                        "zero":"0123","colon":"12:34","literal":"\nhello\n","list":[0,"0","null",None]}]}
        self.assertEqual(dm.parse_yaml(dm.as_yaml(data)),data)
        parsed=dm.parse_yaml("views: [{a: on, b: off, c: 0123, d: 1e3, e: 12:34, f: 0o10, g: true}]")
        self.assertEqual(parsed["views"][0],{"a":"on","b":"off","c":123,"d":1000.0,"e":"12:34","f":8,"g":True})

class FakeSocket:
    def __init__(self,responses): self.responses=list(responses);self.sent=[];self.closed=False
    def recv(self,timeout=None): return json.dumps(self.responses.pop(0))
    def send(self,value): self.sent.append(json.loads(value))
    def close(self):self.closed=True

class CoreTests(unittest.TestCase):
    def test_protocol_and_mode_filter(self):
        ws=FakeSocket([{"type":"auth_required"},{"type":"auth_ok"},
          {"type":"result","id":1,"success":True,"result":[
             {"id":"a","url_path":"test-dashboard","title":"Test","mode":"storage"},
             {"id":"b","url_path":"yaml-dashboard","mode":"yaml"},
             {"id":"c","url_path":"../bad","mode":"storage"}]},
          {"type":"result","id":2,"success":True,"result":OLD},
          {"type":"result","id":3,"success":True,"result":None}])
        with patch.dict(os.environ,{"SUPERVISOR_TOKEN":"fake-local-token"}),patch.object(dm,"connect",return_value=ws) as conn:
            with dm.CoreSession() as s:
                self.assertEqual(s.dashboards(),[{"id":"a","path":"test-dashboard","title":"Test"}])
                self.assertEqual(s.load("test-dashboard"),OLD)
                s.save("test-dashboard",NEW)
                with self.assertRaises(ValueError):s._command("call_service")
            self.assertEqual(conn.call_args.args[0],dm.CORE_WS)
            self.assertEqual([x["type"] for x in ws.sent],["auth","lovelace/dashboards/list","lovelace/config","lovelace/config/save"])
            self.assertEqual(ws.sent[-1]["config"],NEW)
            self.assertTrue(ws.closed)
    def test_auth_fail_closed(self):
        ws=FakeSocket([{"type":"auth_required"},{"type":"auth_invalid","message":"fake-local-token"}])
        with patch.dict(os.environ,{"SUPERVISOR_TOKEN":"fake-local-token"}),patch.object(dm,"connect",return_value=ws):
            with self.assertRaises(dm.CoreError) as ctx:
                with dm.CoreSession():pass
            self.assertNotIn("fake-local-token",str(ctx.exception))
            self.assertTrue(ws.closed)
if __name__=="__main__":unittest.main()
