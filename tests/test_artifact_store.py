import tempfile
import unittest
from pathlib import Path

from owe.storage.artifact_store import ArtifactStore


class ArtifactStoreTests(unittest.TestCase):
    def test_unique_names_versions_unstructured_payload_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'agents.sqlite3'
            db = ArtifactStore(path)
            one = db.create_version(kind='journey', identity='motor', name='Motor Payment',
                                    status='saved_draft', digest='a',
                                    payload={'states': [], 'notes': 'Free-form explanation of a gap'}, at=1)
            self.assertEqual(one['version'], 1)
            self.assertEqual(one['snapshot']['notes'], 'Free-form explanation of a gap')
            self.assertEqual(db.create_version(kind='journey', identity='motor', name='Motor Payment',
                             status='saved_draft', digest='b', payload={'states': []}, at=2)['version'], 2)
            with self.assertRaises(ValueError):
                db.create_version(kind='journey', identity='other', name=' motor  payment ',
                                  status='saved_draft', digest='c', payload={}, at=3)
            db.update(one['id'], status='approved', payload=one['snapshot'], at=4)
            db.update(one['id'], status='published', payload=one['snapshot'], at=5)
            with self.assertRaises(ValueError):
                db.update(one['id'], status='saved_draft', payload={}, at=6)
            reopened = ArtifactStore(path)
            self.assertEqual(reopened.get(one['id'])['status'], 'published')
            self.assertEqual(len(reopened.list('journey')), 2)


if __name__ == '__main__':
    unittest.main()
