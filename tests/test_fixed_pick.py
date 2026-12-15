"""One-time data conversion and permanent operator overrides."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fixed_pick_migration import VERSION, migrate


class FixedPickMigrationTest(unittest.TestCase):
    def test_promotes_only_current_active_and_never_restores_after_off(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / 'places.db'
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.executescript("""
                    CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,backup_path TEXT);
                    CREATE TABLE places(id INTEGER PRIMARY KEY,is_pick INTEGER,name TEXT,updated_at TEXT);
                    CREATE TABLE place_pick_periods(place_id INTEGER,year INTEGER,month INTEGER,
                                                    is_active INTEGER,sort_order INTEGER,pick_note TEXT);
                    INSERT INTO places VALUES
                        (1,1,'기존','a'), (2,0,'이관','b'), (3,0,'과거','c'),
                        (4,0,'비활성','d'), (5,0,'미래','e'), (6,1,'중복','f');
                    INSERT INTO place_pick_periods VALUES
                        (2,2026,12,1,3,'active'), (3,2025,12,1,1,'past'),
                        (4,2026,12,0,2,'inactive'), (5,2027,1,1,4,'future'), (6,2026,12,1,1,'both');
                    CREATE TRIGGER protect_existing BEFORE UPDATE ON places WHEN OLD.is_pick=1
                    BEGIN SELECT RAISE(ABORT,'existing PICK must be untouched'); END;
                """)
                original = conn.execute('SELECT * FROM places ORDER BY id').fetchall()
                history = conn.execute('SELECT * FROM place_pick_periods').fetchall()
                with patch('fixed_pick_migration.today', return_value=date(2026,12,31)):
                    migrate(database)
                backup, = conn.execute('SELECT backup_path FROM schema_migrations WHERE version=?', (VERSION,)).fetchone()
                with closing(sqlite3.connect(backup)) as saved:
                    self.assertEqual(saved.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                    self.assertEqual(saved.execute('SELECT * FROM places ORDER BY id').fetchall(), original)
                expected = original.copy()
                expected[1] = (2,1,'이관','b')
                self.assertEqual(conn.execute('SELECT * FROM places ORDER BY id').fetchall(), expected)
                conn.execute('DROP TRIGGER protect_existing')
                conn.execute('UPDATE places SET is_pick=0 WHERE id=2')
                conn.commit()
                for day in (date(2026,12,31), date(2027,1,1)):
                    with patch('fixed_pick_migration.today', return_value=day):
                        migrate(database)
                self.assertEqual(conn.execute('SELECT * FROM places ORDER BY id').fetchall(), original)
                self.assertEqual(conn.execute('SELECT * FROM place_pick_periods').fetchall(), history)
                self.assertEqual(list((database.parent / 'backups').glob('*.db')), [Path(backup)])
