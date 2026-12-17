"""The real release fixture and negative offline cache cases."""
import json
from pathlib import Path
import runpy
import unittest

root = Path(__file__).resolve().parents[1]
fetch = runpy.run_path(str(root/'scripts/fetch-ha-base.py'))
receipt = json.loads((root/'config/ha-base.json').read_text())
release = (root/'VERSION').read_text().strip()
ref = receipt['image']+'@'+receipt['manifest']
layers = (root/'tests/fixtures/base-ha-layers.txt').read_text().splitlines()[1:]

class Cache(unittest.TestCase):
    def setUp(self):
        self.doc = {'Id':receipt['config'][7:], 'Os':'linux', 'Architecture':'amd64',
                    'RootFS':{'Type':'layers', 'Layers':layers}, 'RepoDigests':[ref]}
        self.calls = []

    def command(self, args, text):
        self.calls.append(args)
        if args[1]=='info':
            return '/store'
        if args[1]=='pull':
            return 'pulled'
        return json.dumps([self.doc])

    def pull(self):
        fetch['pull'](ref, receipt['config'], run=self.command, free=lambda _:20*1024**3)

    def test_reordered_layer_list(self):
        self.doc['RootFS']['Layers']=layers[::-1]
        with self.assertRaises(ValueError):
            self.pull()

    def test_exact_layers(self):
        self.pull()
        for bad in (layers[1:], layers+[layers[0]], [], None):
            self.doc['RootFS']['Layers']=bad
            with self.subTest(bad_length=len(bad or [])), self.assertRaises(ValueError):
                self.pull()

    def test_receipt_integrity(self):
        for k,v in [('layers',True),('layers',37),('run',0),('commit','abc'),('compressed_bytes',-1),('public_manifest_config',False)]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                fetch['reference']({**receipt,k:v},receipt['config'],release)

    def test_local_import_only_uses_immutable_config_id(self):
        self.doc['RepoDigests']=[]
        fetch['inspect_base'](receipt['config'], run=self.command)
        self.assertEqual(self.calls,[['podman','image','inspect',receipt['config']]])
        self.doc['Id']='0'*64
        with self.assertRaises(ValueError):
            fetch['inspect_base'](receipt['config'], run=self.command)

if __name__=="__main__":
    unittest.main()
