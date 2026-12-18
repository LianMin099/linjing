"""Exercise the isolated launcher without opening a public socket."""
from contextlib import closing, redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import start_longgang_review as review


class ReviewStartup(unittest.TestCase):
    def test_guard(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp).resolve() / 'longgang_acceptance.sqlite'
            env = dict(LJ_DB=str(db), LJ_PUBLIC_HOSTS=review.HOST, LJ_TRUST_PROXY='1',
                       LJ_ADMIN_CODE=secrets.token_urlsafe(20), PORT='8080',
                       LJ_DEEPSEEK_API_KEY='mock', LJ_OSM_AUTO='1', LJ_REVIEW_RELAY='0')
            with patch.object(review, 'DATABASE', db), patch.dict(os.environ, env), patch.object(
                    review, 'start_server') as serve, redirect_stdout(io.StringIO()) as log:
                self.assertRaises(FileNotFoundError, review.main)
                self.assertFalse(db.exists())
                source = Path('data/preview-longgang.sqlite').resolve()
                with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original:
                    with closing(sqlite3.connect(str(db))) as copy:
                        original.backup(copy)
                for key, value in [('LJ_DB', str(db.parent/'wrong.sqlite')),
                                   ('LJ_PUBLIC_HOSTS', 'other.example.test'), ('LJ_TRUST_PROXY', '0')]:
                    with patch.dict(os.environ, {key: value}):
                        self.assertRaises(ValueError, review.main)
                with patch.object(review, 'backup_database', side_effect=OSError('disk full')):
                    self.assertRaises(OSError, review.main)
                serve.assert_not_called()
                digest = hashlib.sha256(db.read_bytes()).hexdigest()
                review.main()
                serve.assert_called_once_with(db, port=8080, host='0.0.0.0', review_relay=False)
                self.assertNotIn('LJ_DEEPSEEK_API_KEY', os.environ)
                self.assertEqual(os.environ['LJ_OSM_AUTO'], '0')
                self.assertEqual(os.environ['LJ_NATURAL_SEARCH'], '1')
                self.assertEqual(digest, hashlib.sha256(db.read_bytes()).hexdigest())
                snapshot, = (db.parent/'backups').glob('*.sqlite')
                self.assertIn(hashlib.sha256(snapshot.read_bytes()).hexdigest(), log.getvalue())
                self.assertNotIn(env['LJ_ADMIN_CODE'], log.getvalue())
                serve.reset_mock()
                with closing(sqlite3.connect(str(db))) as copy:
                    for sql in ["DELETE FROM database_scope", "DELETE FROM place_import_evidence",
                                "DELETE FROM places"]:
                        copy.execute(sql)
                        copy.commit()
                        self.assertRaises(ValueError, review.main)
                        with closing(sqlite3.connect(str(snapshot))) as saved:
                            saved.backup(copy)
                serve.assert_not_called()


if __name__ == '__main__':
    unittest.main()
