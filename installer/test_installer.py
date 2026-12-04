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

    def test_gen2_drives(self):
        class Remote:
            def text(self,cmd):
                mounts="/dev/dm-0 / ext4 ro,relatime 0 0\n/dev/mmcblk0p12 /data ext4 rw 0 0\n/dev/loop0p1 /storage exfat rw,relatime 0 0\n/dev/mmcblk1p1 /media/rootfs exfat rw,nosuid,nodev,noexec 0 0\n"
                return 0,mounts+("@@DF\nFilesystem 1024-blocks Used Available Capacity Mounted on\n" if "@@DF" in cmd else ""),""
        drives=app.discover_drives(Remote())
        self.assertEqual([d.mount for d in drives],["/storage","/media/rootfs"])
        self.assertTrue(drives[0].writable)
        self.assertFalse(drives[0].noexec)
        self.assertTrue(drives[1].noexec)
        self.assertEqual(drives[0].plugins_path,"/storage/VST2 Plugins")
        self.assertEqual(app.sdk.device_arch({"arch":"aarch64"}),"arm64")
        app.check_destination(drives[1])
    def test_readonly_and_safe_order(self):
        ro=app.sdk.Drive("/dev/a","/storage","exfat","ro")
        sd=app.sdk.Drive("/dev/b","/media/card","exfat","rw,noexec")
        with self.assertRaises(RuntimeError): app.check_destination(ro)
        with patch.object(app,"_sdk_discover_drives",return_value=[sd]):
            class Remote:
                def text(self,cmd): return 0,"/dev/a /storage exfat ro 0 0",""
            self.assertEqual([d.mount for d in app.discover_drives(Remote())],["/media/card","/storage"])
    def test_existing_nvme(self):
        d=app.sdk.Drive("/dev/nvme0n1","/nvme","ext4","rw")
        with patch.object(app,"_sdk_discover_drives",return_value=[d]):
            class Remote:
                def text(self,cmd): return 0,"",""
            self.assertEqual(app.discover_drives(Remote()),[d])

    def test_nested_actions_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            inner=io.BytesIO()
            with zipfile.ZipFile(inner,"w") as z: z.writestr("Effect/plugin.json","{}")
            p=Path(d)/"artifact.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("Effect-MPC.zip",inner.getvalue())
                z.writestr("SHA256SUMS.txt","example")
            app.check_zip(p)
            packages=app.resolve_packages(p,d)
            self.assertEqual(len(packages),1)
            with zipfile.ZipFile(packages[0]) as z: self.assertIn("Effect/plugin.json",z.namelist())
    def test_nested_unsafe(self):
        with tempfile.TemporaryDirectory() as d:
            inner=io.BytesIO()
            with zipfile.ZipFile(inner,"w") as z:
                z.writestr("plugin.json","{}")
                z.writestr("../escape","bad")
            p=Path(d)/"artifact.zip"
            with zipfile.ZipFile(p,"w") as z: z.writestr("inner.zip",inner.getvalue())
            with self.assertRaises(ValueError): app.check_zip(p)
    def test_missing_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"artifact.zip"
            with zipfile.ZipFile(p,"w") as z: z.writestr("log.txt","no plugin")
            with self.assertRaises(ValueError): app.check_zip(p)

if __name__=="__main__": unittest.main()
