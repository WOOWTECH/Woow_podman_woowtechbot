import json,runpy,subprocess,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1]
target=runpy.run_path(str(root/'scripts/fetch-ha-base.py'))
config='sha256:'+'1'*64
dg='sha256:'+'a'*64
receipt={**json.loads((root/'config/ha-base.json').read_text()),'image':target['REPOSITORY'],'config':config,'manifest':dg,'release':'1.0-rc.1','arch':'amd64'}
ref=receipt['image']+'@'+dg

class Fetch(unittest.TestCase):
    def setUp(self):
        self.doc={'Id':config[7:],'Os':'linux','Architecture':'amd64','RepoDigests':[ref],'RootFS':{'Type':'layers','Layers':(root/'tests/fixtures/base-ha-layers.txt').read_text().splitlines()[1:]}}
        self.calls=[]
    def run_cmd(self,cmd,text):
        self.calls.append(cmd)
        if cmd[1]=='info': return '/store'
        if cmd[1]=='pull': return 'ignored'
        return json.dumps([self.doc])
    def exercise(self,free=10):
        target['pull'](ref,config,run=self.run_cmd,free=lambda p:free*1024**3)
    def test_ref(self):
        self.assertEqual(target['reference'](receipt,config,'1.0-rc.1-2'),ref)
        for k,v in [('config',dg),('manifest',':latest'),('image','example.org/foo'),('arch','arm64'),('release','old')]:
            with self.assertRaises(ValueError):target['reference']({**receipt,k:v},config,'1.0-rc.1-2')
    def test_inspect(self):
        self.exercise()
        self.assertEqual(self.calls[1],['podman','pull','--platform','linux/amd64',ref])
        self.assertEqual(self.calls[2],['podman','image','inspect',ref])
        for k,v in [('Id',dg),('RepoDigests',[]),('Architecture','arm64'),('Os','windows')]:
            old=self.doc[k];self.doc[k]=v
            with self.assertRaises(ValueError):self.exercise()
            self.doc[k]=old
    def test_no_space(self):
        with self.assertRaises(ValueError):self.exercise(8)
        self.assertEqual(len(self.calls),1)
    def test_dry_run(self):
        subprocess.run(['python3',str(root/'scripts/fetch-ha-base.py'),'--dry-run'],check=True)
if __name__=='__main__':unittest.main()
