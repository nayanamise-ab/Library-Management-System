from datetime import datetime
from pathlib import Path
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Create a timestamped online backup of the SQLite database inside backend/backups/.'

    def handle(self, *args, **options):
        db_conf = settings.DATABASES['default']
        if db_conf['ENGINE'] != 'django.db.backends.sqlite3':
            self.stderr.write(self.style.WARNING('backup_db only supports SQLite; use pg_dump for PostgreSQL.'))
            return

        src_path = Path(db_conf['NAME'])
        if not src_path.exists():
            self.stderr.write(self.style.ERROR(f'Database file not found: {src_path}'))
            return

        backup_dir = Path(settings.BASE_DIR) / 'backups'
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        dest_path = backup_dir / f'db_backup_{stamp}.sqlite3'

        with sqlite3.connect(src_path) as src_conn, sqlite3.connect(dest_path) as dst_conn:
            src_conn.backup(dst_conn)

        self.stdout.write(self.style.SUCCESS(f'Created database backup: {dest_path}'))

