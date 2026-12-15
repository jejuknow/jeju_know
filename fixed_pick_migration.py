"""One-time union of existing PICK flags and the active monthly selection."""
from community_migrations import today
from sqlite_migrations import verified_migration

VERSION = "20261215_fixed_pick"


def migrate(database):
    with verified_migration(database, VERSION, "jejuno-before-fixed-pick") as conn:
        if conn is None:
            return
        day = today()
        kept = conn.execute("SELECT count(*) FROM places WHERE is_pick=1").fetchone()[0]
        added = conn.execute("""
            UPDATE places SET is_pick=1
            WHERE is_pick=0 AND id IN (
                SELECT place_id FROM place_pick_periods
                WHERE year=? AND month=? AND is_active=1
            )
        """, (day.year, day.month)).rowcount
    print(f"[JEJUNO] Fixed PICK {day:%Y-%m}: kept={kept}, added={added}", flush=True)
