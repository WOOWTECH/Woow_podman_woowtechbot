import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
propose=runpy.run_path(str(ROOT / 'scripts/prepare-ha-upgrade.py'))['propose']

class Pins(unittest.TestCase):
    def setUp(self):
        self.next='99.0.0-rc.1'
        self.doc={'os':'linux','architecture':'amd64','config':{'Cmd':['node','/opt/omb-addon/supervisor.cjs'],
            'Labels':{'io.hass.type':'addon','io.hass.name':'woowtechbot','io.hass.arch':'amd64',
                      'io.hass.version':self.next,'org.opencontainers.image.version':self.next}},
            'rootfs':{'type':'layers','diff_ids':['sha256:'+v*64 for v in '012']}}
        raw = (ROOT/'config/core.lock.json').read_bytes()
        core = json.loads(raw)
        self.doc['config']['Labels'].update({'io.woowtech.core.sha256':hashlib.sha256(raw).hexdigest(),
            'io.woowtech.core.version':core['upstream_version'],
            'io.woowtech.core.revision':core['upstream_commit'],
            'org.opencontainers.image.revision':'1'*40})
    def test_mixed_core(self):
        labels = self.doc['config']['Labels']
        for name in list(labels):
            if 'core.' in name or name.endswith('.revision'):
                old = labels.pop(name)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.patch()
                labels[name] = old
        with self.assertRaises(ValueError):
            self.patch(commit='f'*40)
    def patch(self,expected=None,root=ROOT,**changes):
        raw=json.dumps(self.doc).encode()
        image='sha256:'+hashlib.sha256(raw).hexdigest()
        layers=[{'digest':value,'size':100} for value in self.doc['rootfs']['diff_ids']]
        manifest=json.dumps({'schemaVersion':2,'config':{'digest':image,'size':len(raw)},'layers':layers}).encode()
        receipt={'image':'ghcr.io/woowtech/amd64-woowtechbot','arch':'amd64','release':self.next,
                 'commit':'1'*40,'run':77,'manifest':'sha256:'+hashlib.sha256(manifest).hexdigest(),
                 'config':image,'layers':len(layers),'compressed_bytes':len(layers)*100,'public_manifest_config':True}
        receipt.update(changes)
        return propose(raw,expected or image,self.next,manifest,receipt,root)
    def test_inconsistent_receipt(self):
        for key,bad in [('config','sha256:'+'8'*64),('manifest','sha256:'+'8'*64),('arch','arm64'),
                        ('image','elsewhere/foo'),('release','old'),('compressed_bytes',1),('layers',5),
                        ('run',False),('commit','xyz'),('public_manifest_config',False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.patch(**{key:bad})
    def test_other_digest(self):
        with self.assertRaises(ValueError):self.patch('sha256:'+'0'*64)
    def test_arm(self):
        self.doc['architecture']='arm64'
        with self.assertRaises(ValueError):self.patch()
    def test_disagree(self):
        self.doc['config']['Labels']['io.hass.version']='0.0.1'
        with self.assertRaises(ValueError):self.patch()
    def test_bad_chain(self):
        self.doc['rootfs']['diff_ids'].append('sha256:invalid')
        with self.assertRaises(ValueError):self.patch()
    def test_not_new(self):
        self.next=(ROOT/'VERSION').read_text().strip().rsplit('-',1)[0]
        for k in ['io.hass.version','org.opencontainers.image.version']:self.doc['config']['Labels'][k]=self.next
        with self.assertRaises(ValueError):self.patch()
    def test_stable_release(self):
        self.next='99.0.0'
        for k in ('io.hass.version','org.opencontainers.image.version'):
            self.doc['config']['Labels'][k]=self.next
        self.verify_generated_patch()

    def test_local_trial(self):
        verify=runpy.run_path(str(ROOT / 'scripts/test-local-core.py'))['check_trial_version']
        def trial(version, requested=None, oci=None):
            return verify({'io.hass.version':version,'org.opencontainers.image.version':oci or version},requested)
        self.assertEqual(trial('0.1.7-dev.207'),'0.1.7-dev.207-trial')
        self.assertEqual(trial('0.1.7','0.1.7'),'0.1.7-trial')
        for args in [('0.1.7',),('0.1.7','0.1.6'),('0.1.7','0.1.7','0.1.6'),
                     ('0.1.7-rc.1','0.1.7-rc.1'),('latest','latest')]:
            with self.subTest(case=args), self.assertRaises(ValueError):
                trial(*args)

    def test_release_order(self):
        order=runpy.run_path(str(ROOT / 'scripts/prepare-ha-upgrade.py'))['release_order']
        for before,after in [('0.1.7-rc.9','0.1.7-rc.33'),('0.1.7-rc.999','0.1.7'),
                             ('0.1.7','0.1.8-rc.1'),('0.1.8','0.1.10'),('0.2.1','1.0.0')]:
            with self.subTest(before=before,after=after):
                self.assertLess(order(before),order(after))
        for bad in ('0.1.7-dev.207','0.1.7-rc.','0.1.7-test.1','0.1.7-1',
                    '0.1.7+later','v0.1.7','0.01.7','0.1.7-rc.01','0.1.7\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                order(bad)

    def test_generate(self):
        self.verify_generated_patch()

    def test_new_core(self):
        # The next HA release carries a newer shared core. Its lock is synced first, so the old
        # CORE_SHA256 pin no longer matches config/core.lock.json while the pins are proposed.
        self.next='99.0.0'
        with tempfile.TemporaryDirectory() as d:
            tree=Path(d)/'copy'
            shutil.copytree(ROOT,tree,ignore=shutil.ignore_patterns('.git','__pycache__','node_modules'))
            lock=json.loads((tree/'config/core.lock.json').read_bytes())
            lock.update(upstream_version='9.9.999',upstream_commit='a'*40)
            raw=(json.dumps(lock,indent=2)+'\n').encode()
            (tree/'config/core.lock.json').write_bytes(raw)
            for script in ('scripts/verify-adopted-image.py','scripts/prepare-antigravity.py'):
                with self.subTest(script=script), self.assertRaises(ValueError):
                    runpy.run_path(str(tree/script))
                runpy.run_path(str(tree/script),init_globals={'WTB_PIN_UPDATE':True})
            labels=self.doc['config']['Labels']
            for k in ('io.hass.version','org.opencontainers.image.version'):
                labels[k]=self.next
            labels.update({'io.woowtech.core.sha256':hashlib.sha256(raw).hexdigest(),
                           'io.woowtech.core.version':'9.9.999','io.woowtech.core.revision':'a'*40})
            self.verify_generated_patch(tree)

    def verify_generated_patch(self,source=ROOT):
        with tempfile.TemporaryDirectory() as d:
            tree=Path(d)/'copy'
            shutil.copytree(source,tree,ignore=shutil.ignore_patterns('.git','__pycache__','node_modules'))
            subprocess.run(['git','apply','-'],input=self.patch(root=source),text=True,cwd=tree,check=True)
            updated=json.loads((tree/'config/ha-base.json').read_bytes())
            self.assertEqual(updated['release'],self.next)
            subprocess.run(['python3','scripts/fetch-ha-base.py','--dry-run'],cwd=tree,check=True)
            pins=runpy.run_path(str(tree/'scripts/verify-adopted-image.py'))
            runtime=runpy.run_path(str(tree/'scripts/prepare-antigravity.py'))
            self.assertEqual(pins['CORE_SHA256'], self.doc['config']['Labels']['io.woowtech.core.sha256'])
            self.assertEqual(runtime['CORE_SHA256'], pins['CORE_SHA256'])
            self.assertEqual(set(pins['RUNTIME_FILES']), {'antigravity','release.json'})
            dockerfile=(tree/'image/Containerfile').read_text()
            self.assertNotIn('agy_acp_server.par',dockerfile)
            for name, (size, digest) in pins['RUNTIME_FILES'].items():
                self.assertEqual(size,runtime['MEMBERS'][name])
                self.assertIn(digest+'  /opt/woowtechbot-antigravity/'+name,dockerfile)
            layers=self.doc['rootfs']['diff_ids']
            self.assertEqual(pins['BASE_CHAIN_ID'],pins['chain_id'](layers))
            self.assertEqual(pins['BASE_LAYER_COUNT'],len(layers))
            self.assertIn(pins['BASE_IMAGE'],(tree/'image/Containerfile').read_text())
            self.assertIn('WTB_BASE_IMAGE='+pins['BASE_IMAGE'],(tree/'scripts/common.sh').read_text())
            self.assertEqual((tree/'VERSION').read_text().strip(),self.next+'-1')
            self.assertEqual((tree/'tests/fixtures/base-ha-layers.txt').read_text().splitlines()[1:],layers)

if __name__=='__main__':unittest.main()
