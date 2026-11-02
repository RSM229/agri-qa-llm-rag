"""Back up the legacy database privately, then apply explicit additive migrations."""
import argparse
import base64
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--backup-only', action='store_true')
    parser.add_argument('--backup-dir', default='')
    args = parser.parse_args()
    from sqlalchemy import inspect, text
    from app.database import engine
    if not args.apply and not args.backup_only:
        print(json.dumps({'tables': inspect(engine).get_table_names(), 'apply': False}))
        return 0
    if engine.dialect.name != 'mysql':
        raise ValueError('Live backup runner requires MySQL; tests use app.migrations directly')
    backup_dir = Path(args.backup_dir) if args.backup_dir else Path(__file__).resolve().parents[1] / 'data/backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / ('learning-before-upgrade-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '.jsonl')
    temporary = target.with_suffix('.partial')
    count = 0
    def encode(value):
        return {'__bytes__': base64.b64encode(value).decode()} if isinstance(value, bytes) else str(value)
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin(), temporary.open('x', encoding='utf-8') as output:
            names = inspect(connection).get_table_names()
            for name in names:
                quoted = engine.dialect.identifier_preparer.quote(name)
                ddl = connection.execute(text('SHOW CREATE TABLE ' + quoted)).one()[1]
                output.write(json.dumps({'table': name, 'ddl': ddl}, ensure_ascii=False) + '\n')
                rows = connection.execute(text('SELECT * FROM ' + quoted))
                for row in rows.mappings():
                    output.write(json.dumps({'table': name, 'row': dict(row)}, ensure_ascii=False, default=encode) + '\n')
                    count += 1
            output.flush()
            os.fsync(output.fileno())
    os.replace(temporary, target)
    print(json.dumps({'backup': str(target), 'tables': len(names), 'rows': count,
        'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}, ensure_ascii=False), flush=True)
    if args.backup_only:
        return 0
    from app.migrations import upgrade
    upgrade()
    with engine.connect() as connection:
        versions = list(connection.execute(text('SELECT version FROM schema_migrations ORDER BY version')).scalars())
    print(json.dumps({'migration_complete': True, 'versions': versions,
        'learning_table': inspect(engine).has_table('learning_samples')}, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
