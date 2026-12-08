from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections


SHARED_USER_TABLE = "accounts_user"
KITCHEN_USER_TABLE = "kitchen_kitchenuser"
KITCHEN_USER_GROUPS_TABLE = "kitchen_kitchenuser_groups"
KITCHEN_USER_PERMISSIONS_TABLE = "kitchen_kitchenuser_user_permissions"
SHARED_USER_GROUPS_TABLE = "accounts_user_groups"
SHARED_USER_PERMISSIONS_TABLE = "accounts_user_user_permissions"
USER_FK_TABLE = KITCHEN_USER_TABLE

SKIP_SOURCE_TABLES = {KITCHEN_USER_TABLE, KITCHEN_USER_GROUPS_TABLE, KITCHEN_USER_PERMISSIONS_TABLE, "kitchen_foodbusinesssettings"}


def tables(conn, prefix=""):
    query = "SELECT name FROM sqlite_master WHERE type='table'"
    if prefix:
        query += " AND name LIKE ?" if prefix == "" else ""
    return {row[0] for row in conn.execute(query)}


def table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", [name]).fetchone() is not None


def columns(conn, table):
    return {row[1]: row for row in conn.execute(f'PRAGMA table_info("{table}")')}


def quote_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def foreign_keys(conn, table):
    return list(conn.execute(f'PRAGMA foreign_key_list("{table}")'))


def lower(value):
    return (value or "").strip().lower()


def find_shared_user(shared_users, kitchen_user):
    username = lower(kitchen_user.get("username"))
    email = lower(kitchen_user.get("email"))
    for user in shared_users:
        if username and lower(user.get("username")) == username:
            return user
    for user in shared_users:
        if email and lower(user.get("email")) == email:
            return user
    return None


def copy_shared_user(conn, kitchen_user, shared_users):
    shared_columns = columns(conn, SHARED_USER_TABLE)
    kitchen_columns = columns(conn, KITCHEN_USER_TABLE)
    shared = find_shared_user(shared_users, kitchen_user)
    if shared is not None:
        return shared
    new_id = max([int(user["id"]) for user in shared_users] + [0]) + 1
    values = {name: kitchen_user.get(name) for name in kitchen_columns if name in shared_columns and name != "id"}
    values["id"] = new_id
    values.setdefault("password", kitchen_user.get("password") or "")
    values.setdefault("username", kitchen_user.get("username") or "")
    values.setdefault("email", kitchen_user.get("email") or "")
    values.setdefault("first_name", kitchen_user.get("first_name") or "")
    values.setdefault("last_name", kitchen_user.get("last_name") or "")
    values.setdefault("is_active", kitchen_user.get("is_active", 1))
    values.setdefault("is_staff", kitchen_user.get("is_staff", 0))
    values.setdefault("is_superuser", kitchen_user.get("is_superuser", 0))
    values.setdefault("date_joined", kitchen_user.get("date_joined") or datetime.utcnow().isoformat())
    if "role" in shared_columns:
        role = kitchen_user.get("role") or "CLIENT"
        values["role"] = "ADMIN" if kitchen_user.get("is_superuser") else (role if role in {"CLIENT", "OWNER", "ADMIN"} else "CLIENT")
    placeholders = ",".join("?" for _ in values)
    names = ",".join(quote_identifier(name) for name in values)
    conn.execute(f"INSERT INTO {quote_identifier(SHARED_USER_TABLE)} ({names}) VALUES ({placeholders})", list(values.values()))
    shared = dict(values)
    shared_users.append(shared)
    return shared


def remap_row(source_table, row, id_map, target_columns, target_fks):
    values = {key: value for key, value in dict(row).items() if key in target_columns}
    for fk in target_fks:
        column = fk[3] if len(fk) > 3 else fk.get("from")
        referenced_table = fk[2] if len(fk) > 2 else fk.get("table")
        if referenced_table == USER_FK_TABLE and column in values:
            old_id = values.get(column)
            if old_id in id_map:
                values[column] = id_map[old_id]
            elif old_id is not None:
                raise CommandError(f"Cannot remap {source_table}.{column} kitchen user id {old_id}; no matching shared user.")
    return values


def merge_business_settings(source, target):
    if not table_exists(source, "kitchen_foodbusinesssettings") or not table_exists(target, "kitchen_foodbusinesssettings"):
        return
    if source.execute("SELECT COUNT(*) FROM kitchen_foodbusinesssettings").fetchone()[0] == 0:
        return
    source_row = source.execute("SELECT * FROM kitchen_foodbusinesssettings ORDER BY id LIMIT 1").fetchone()
    target_row = target.execute("SELECT * FROM kitchen_foodbusinesssettings ORDER BY id LIMIT 1").fetchone()
    target_columns = columns(target, "kitchen_foodbusinesssettings")
    source_values = dict(source_row); target_values = dict(target_row) if target_row else {}
    if target_values:
        # Fill empty fields; never overwrite existing kitchen administration content.
        updates = {key: source_values.get(key) for key, value in target_values.items() if key in source_values and not value and source_values.get(key)}
        if updates:
            assignments = ",".join(f"{quote_identifier(key)}=?" for key in updates)
            target.execute(f"UPDATE kitchen_foodbusinesssettings SET {assignments} WHERE id=?", [*updates.values(), target_values["id"]])
    elif source_values:
        values = {key: value for key, value in source_values.items() if key in target_columns}
        placeholders = ",".join("?" for _ in values); names = ",".join(quote_identifier(key) for key in values)
        target.execute(f"INSERT INTO kitchen_foodbusinesssettings ({names}) VALUES ({placeholders})", list(values.values()))


def _decode_django_session(value):
    import base64
    import zlib

    try:
        payload = base64.b64decode(value)
        try:
            payload = zlib.decompress(payload)
        except zlib.error:
            pass
        data = json.loads(payload.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _encode_django_session(data):
    import base64
    import zlib

    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.b64encode(zlib.compress(payload)).decode("ascii")


def remap_sessions(target, id_map):
    if not id_map or not table_exists(target, "django_session"):
        return
    rows = list(target.execute("SELECT session_key, session_data FROM django_session"))
    for session_key, session_data in rows:
        try:
            data = _decode_django_session(session_data)
            if not data:
                continue
            old_id = data.get("kitchen_user_id")
            if old_id not in id_map:
                continue
            data["kitchen_user_id"] = id_map[old_id]
            target.execute("UPDATE django_session SET session_data=? WHERE session_key=?", [_encode_django_session(data), session_key])
        except Exception as exc:
            print(f"Session remap skipped for one session: {exc}")
    target.commit()


class Command(BaseCommand):
    help = "Merge separate kitchen_db.sqlite3 into centralized db.sqlite3 without deleting source + without overwriting shared data."

    def add_arguments(self, parser):
        parser.add_argument("--source", default=str(Path(settings.BASE_DIR) / "kitchen_db.sqlite3"))
        parser.add_argument("--target", default=str(settings.DATABASES["default"]["NAME"]))
        parser.add_argument("--backup-dir", default=str(Path(settings.BASE_DIR) / "kitchen_backups"))
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        source_path = Path(options["source"]); target_path = Path(options["target"])
        if not source_path.exists():
            self.stdout.write(self.style.WARNING(f"Source kitchen database doesn't exist: {source_path}; nothing to merge.")); return
        if source_path.resolve() == target_path.resolve():
            raise CommandError("Source + target databases must differ.")
        if settings.DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3":
            raise CommandError("This consolidation helper requires SQLite; use verified provider-native migration for another database.")
        if not target_path.exists():
            raise CommandError(f"Target database doesn't exist: {target_path}. Run migrate first.")

        backup_dir = Path(options["backup_dir"]); backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        source_backup = backup_dir / f"kitchen_db-pre-consolidation-{stamp}.sqlite3"
        target_backup = backup_dir / f"db-pre-consolidation-{stamp}.sqlite3"
        if not options["dry_run"]:
            shutil.copy2(source_path, source_backup); shutil.copy2(target_path, target_backup)

        connections.close_all()
        source = sqlite3.connect(source_path); target = sqlite3.connect(target_path)
        source.row_factory = sqlite3.Row; target.row_factory = sqlite3.Row
        target.execute("PRAGMA foreign_keys=OFF")
        try:
            if not table_exists(source, KITCHEN_USER_TABLE):
                self.stdout.write("Source has no kitchen kitchen-user table; no kitchen tables to merge."); return
            # Require kitchen schema on target first; do not silently create partial schema.
            required = {"kitchen_fooditem", "kitchen_order", "kitchen_foodcategory"}
            missing = [name for name in sorted(required) if not table_exists(target, name)]
            if missing:
                raise CommandError(f"Target kitchen schema isn't migrated; run `manage.py migrate`. Missing: {', '.join(missing)}")

            source_tables = {name for name in tables(source) if name.startswith("kitchen_") and name != KITCHEN_USER_TABLE}
            shared_users = [dict(row) for row in target.execute(f"SELECT * FROM {SHARED_USER_TABLE}")] if table_exists(target, SHARED_USER_TABLE) else []
            kitchen_users = [dict(row) for row in source.execute(f"SELECT * FROM {KITCHEN_USER_TABLE}")]
            id_map = {}
            conflicts = []
            known_names = {lower(user.get("username")) for user in shared_users}
            known_emails = {lower(user.get("email")) for user in shared_users if user.get("email")}
            for kitchen_user in kitchen_users:
                match = find_shared_user(shared_users, kitchen_user)
                if match is None:
                    match = copy_shared_user(target, kitchen_user, shared_users)
                else:
                    username = lower(kitchen_user.get("username")); email = lower(kitchen_user.get("email"))
                    if username in known_names and lower(match.get("username")) != username:
                        conflicts.append(f"username conflict {kitchen_user.get('username')} -> {match.get('username')}")
                    if email and email in known_emails and lower(match.get("email")) != email:
                        conflicts.append(f"email conflict {kitchen_user.get('email')} -> {match.get('email')}")
                id_map[kitchen_user["id"]] = match["id"]
                known_names.add(lower(match.get("username")))
                if match.get("email"):
                    known_emails.add(lower(match.get("email")))

            for conflict in conflicts:
                self.stderr.write(f"CONFLICT {conflict}")
            self.stdout.write(f"Mapping {len(id_map)} kitchen users; conflicts aren't silently overwritten.")

            if options["dry_run"]:
                self.stdout.write("Dry run; no data committed."); target.rollback(); return

            if not target.in_transaction:
                target.execute("BEGIN")
            for source_table in sorted(source_tables - SKIP_SOURCE_TABLES):
                if not table_exists(target, source_table):
                    self.stderr.write(f"Skipping source table without centralized target: {source_table}"); continue
                if source_table == KITCHEN_USER_GROUPS_TABLE or source_table == KITCHEN_USER_PERMISSIONS_TABLE:
                    continue
                # Kitchen rental + all kitchen + shared-table-namespaced rows are preserved, never truncated.
                existing = target.execute(f"SELECT COUNT(*) FROM {quote_identifier(source_table)}").fetchone()[0]
                incoming = source.execute(f"SELECT COUNT(*) FROM {quote_identifier(source_table)}").fetchone()[0]
                if incoming == 0:
                    continue
                if existing:
                    raise CommandError(f"Target table {source_table} already has {existing} row(s); verified manual merge required; nothing overwritten.")
                target_columns = columns(target, source_table); target_fks = foreign_keys(target, source_table)
                inserted = 0
                for source_row in source.execute(f"SELECT * FROM {quote_identifier(source_table)}"):
                    values = remap_row(source_table, source_row, id_map, target_columns, target_fks)
                    if not values:
                        continue
                    names = ",".join(quote_identifier(name) for name in values)
                    placeholders = ",".join("?" for _ in values)
                    target.execute(f"INSERT INTO {quote_identifier(source_table)} ({names}) VALUES ({placeholders})", list(values.values())); inserted += 1
                self.stdout.write(f"Copied {inserted} row(s): {source_table}")

            # Centralized Django kitchen permissions on shared accounts user.
            if table_exists(source, KITCHEN_USER_GROUPS_TABLE) and table_exists(target, SHARED_USER_GROUPS_TABLE):
                for row in source.execute(f"SELECT * FROM {KITCHEN_USER_GROUPS_TABLE}"):
                    data = dict(row); user_id = id_map.get(data.get("kitchenuser_id")); group_id = data.get("group_id")
                    if user_id and not target.execute(f"SELECT 1 FROM {SHARED_USER_GROUPS_TABLE} WHERE user_id=? AND group_id=?", [user_id, group_id]).fetchone():
                        target.execute(f"INSERT INTO {SHARED_USER_GROUPS_TABLE} (user_id,group_id) VALUES (?,?)", [user_id, group_id])
            if table_exists(source, KITCHEN_USER_PERMISSIONS_TABLE) and table_exists(target, SHARED_USER_PERMISSIONS_TABLE):
                for row in source.execute(f"SELECT * FROM {KITCHEN_USER_PERMISSIONS_TABLE}"):
                    data = dict(row); user_id = id_map.get(data.get("kitchenuser_id")); permission_id = data.get("permission_id")
                    if user_id and not target.execute(f"SELECT 1 FROM {SHARED_USER_PERMISSIONS_TABLE} WHERE user_id=? AND permission_id=?", [user_id, permission_id]).fetchone():
                        target.execute(f"INSERT INTO {SHARED_USER_PERMISSIONS_TABLE} (user_id,permission_id) VALUES (?,?)", [user_id, permission_id])

            merge_business_settings(source, target)
            violations = list(target.execute("PRAGMA foreign_key_check"))
            if violations:
                raise CommandError(f"Foreign-key verification failed ({len(violations)} violation(s)); transaction rolled back. First: {violations[0]}")
            target.commit()
            target.execute("PRAGMA foreign_keys=ON")
            remap_sessions(target, id_map)
            self.stdout.write(self.style.SUCCESS("Kitchen + shared records merged into centralized DB; foreign keys verified; original kitchen DB + backups retained."))
            if backup_dir:
                self.stdout.write(f"Backups: {source_backup.name}, {target_backup.name} in {backup_dir}")
        except Exception:
            target.rollback(); raise
        finally:
            source.close(); target.close()
            connections.close_all()
