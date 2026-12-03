import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import installer as app

class InstallerTests(unittest.TestCase):
    def test_ip(self):
        for v in ("192.168.1.50","10.0.0.1","172.16.0.1"):
            self.assertEqual(app.valid_host(v),v)
        for v in ("8.8.8.8","127.0.0.1","169.254.1.1","-oProxyCommand=x","::1",""):
            with self.assertRaises(ValueError): app.valid_host(v)
    def test_zip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"p.zip"
            for bad in ("../escape","/absolute","C:/evil","a/../../evil"):
                with zipfile.ZipFile(p,"w") as z:
                    z.writestr("plugin.json","{}"); z.writestr(bad,"x")
                with self.assertRaises(ValueError): app.check_zip(p)
            with zipfile.ZipFile(p,"w") as z: z.writestr("plugin.json","{}")
            app.check_zip(p)
    def test_settings(self):
        with tempfile.TemporaryDirectory() as d,patch.object(app,"ROOT",Path(d)):
            app.save_settings("192.168.1.42")
            self.assertEqual(app.load_settings(),"192.168.1.42")
            self.assertEqual(json.loads((Path(d)/"settings.json").read_text()),{"host":"192.168.1.42"})
    def test_model(self):
        self.assertTrue(app.is_mpc({"dt.model":"Akai MPC One"}))
        self.assertFalse(app.is_mpc({"dt.model":"Generic PC"}))
        self.assertFalse(app.is_mpc({}))
    def test_artifact_selection(self):
        runs={"workflow_runs":[{"id":1,"head_sha":"abc"},{"id":2,"head_sha":"def"}]}
        old={"artifacts":[{"name":"MX-Delay-MPC","expired":True}]}
        new={"artifacts":[{"name":"MX-Delay-MPC","expired":False,"id":123}]}
        with patch.object(app,"github_json",side_effect=[runs,old,new]):
            a,r=app.latest_artifact()
            self.assertEqual(a["id"],123); self.assertEqual(r["id"],2)
    def test_download_digest(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z: z.writestr("plugin.json","{}")
        data=buf.getvalue()
        artifact={"id":123,"digest":"sha256:"+hashlib.sha256(data).hexdigest()}
        class Opener:
            def open(self,*a,**kw): return io.BytesIO(data)
        with tempfile.TemporaryDirectory() as d,patch.object(app,"ROOT",Path(d)),patch.object(app,"latest_artifact",return_value=(artifact,{"head_sha":"abc"})),patch.object(app.urllib.request,"build_opener",return_value=Opener()):
            self.assertEqual(Path(app.download_latest()).read_bytes(),data)
            artifact["digest"]="sha256:"+"0"*64
            with self.assertRaises(RuntimeError): app.download_latest()
            self.assertEqual(len(list(Path(d).iterdir())),1)
    def test_host_key_policy(self):
        with tempfile.TemporaryDirectory() as d,patch.object(app,"ROOT",Path(d)):
            r=app.sdk.Remote("192.168.1.1")
            r.ssh="ssh"
            try:
                cmd=r._command("true")
                self.assertIn("StrictHostKeyChecking=accept-new",cmd)
                self.assertNotIn("StrictHostKeyChecking=no",cmd)
            finally: r.close()

if __name__=="__main__": unittest.main()
