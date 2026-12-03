"""Org-scoped local store for the plugin runtime: package blobs, installs, approvals, executions, audit.

SQLite (stdlib, WAL) + content-addressed blob files. NOTE: this is deliberately *not* the PostgreSQL
application database: no Alembic migration is required and no existing table is touched. It is a
single-node store (see PLUGIN_RUNTIME_ARCHITECTURE.md limitations). Every query is filtered by ``org_id``.
The audit log is hash-chained per organisation so tampering/deletion of past records is detectable.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from typing import Any, Optional

from ..canonical import canonical_json
from .errors import ServiceError

SCHEMA = """
CREATE TABLE IF NOT EXISTS packages(
  org_id TEXT NOT NULL, plugin_id TEXT NOT NULL, version TEXT NOT NULL, sha256 TEXT NOT NULL,
  publisher_id TEXT NOT NULL, key_id TEXT NOT NULL, installed_by TEXT NOT NULL, installed_at REAL NOT NULL,
  PRIMARY KEY(org_id, plugin_id, version));
CREATE TABLE IF NOT EXISTS installs(
  org_id TEXT NOT NULL, plugin_id TEXT NOT NULL, active_version TEXT NOT NULL, previous_version TEXT,
  status TEXT NOT NULL CHECK(status IN ('disabled','enabled')), status_reason TEXT NOT NULL DEFAULT '',
  granted_json TEXT NOT NULL, config_json TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL,
  PRIMARY KEY(org_id, plugin_id));
CREATE TABLE IF NOT EXISTS approvals(
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL, plugin_id TEXT NOT NULL, version TEXT NOT NULL,
  package_sha256 TEXT NOT NULL, tool TEXT NOT NULL, input_sha256 TEXT NOT NULL,
  requested_by TEXT NOT NULL, requested_kind TEXT NOT NULL, requested_at REAL NOT NULL, expires_at REAL NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','approved','denied','consumed')),
  decided_by TEXT, decided_at REAL);
CREATE TABLE IF NOT EXISTS executions(
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL, plugin_id TEXT NOT NULL, version TEXT NOT NULL, tool TEXT NOT NULL,
  status TEXT NOT NULL, exit_reason TEXT NOT NULL, error TEXT NOT NULL, started_at REAL NOT NULL,
  duration_ms INTEGER NOT NULL, output_bytes INTEGER NOT NULL, requested_by TEXT NOT NULL, requested_kind TEXT NOT NULL,
  approval_id TEXT, backend TEXT NOT NULL, mode TEXT NOT NULL, log_text TEXT NOT NULL, egress_json TEXT NOT NULL,
  cleanup_ok INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_exec_plugin ON executions(org_id, plugin_id, started_at);
CREATE TABLE IF NOT EXISTS audit(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, org_id TEXT NOT NULL, ts REAL NOT NULL, actor TEXT NOT NULL,
  actor_kind TEXT NOT NULL, action TEXT NOT NULL, plugin_id TEXT NOT NULL, detail_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_audit_org ON audit(org_id, seq);
-- Step 3 (additive): member-initiated install requests that an organisation administrator must decide.
CREATE TABLE IF NOT EXISTS requests(
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('install')),
  plugin_id TEXT NOT NULL, version TEXT NOT NULL, package_sha256 TEXT NOT NULL, publisher_id TEXT NOT NULL,
  requested_json TEXT NOT NULL, requested_by TEXT NOT NULL, requested_kind TEXT NOT NULL,
  requested_at REAL NOT NULL, expires_at REAL NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','approved','denied','expired','cancelled','failed')),
  decided_by TEXT, decided_at REAL, decision_note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_requests_org ON requests(org_id, requested_at);
"""
GENESIS = "0" * 64


class LocalRuntimeStore:
    def __init__(self, data_dir: str):
        self.dir = os.path.abspath(data_dir)
        os.makedirs(os.path.join(self.dir, "blobs"), mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(os.path.join(self.dir, "runtime.sqlite3"), check_same_thread=False,
                                   isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _q(self, sql: str, args: tuple = ()) -> list:
        with self._lock:
            return list(self._db.execute(sql, args))

    def _x(self, sql: str, args: tuple | dict = ()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # ---------------------------------------------------------------- blobs (content addressed)
    def _blob_path(self, sha: str) -> str:
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ServiceError("invalid blob id", 400)
        return os.path.join(self.dir, "blobs", sha + ".lgpkg")

    def put_blob(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        path = self._blob_path(sha)
        if not os.path.exists(path):
            tmp = path + ".tmp-%d" % threading.get_ident()
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data); fh.flush(); os.fsync(fh.fileno())
            os.replace(tmp, path)
        return sha

    def get_blob(self, sha: str) -> Optional[bytes]:
        path = self._blob_path(sha)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return None
        if hashlib.sha256(data).hexdigest() != sha:
            return None                                   # corrupted/tampered on disk -> treated as missing
        return data

    def blob_referenced(self, sha: str) -> bool:
        return bool(self._q("SELECT 1 FROM packages WHERE sha256=? LIMIT 1", (sha,))) or \
            bool(self._q("SELECT 1 FROM requests WHERE package_sha256=? AND status='pending' LIMIT 1", (sha,)))

    def delete_blob(self, sha: str) -> None:
        try:
            os.unlink(self._blob_path(sha))
        except OSError:
            pass

    # ---------------------------------------------------------------- packages / installs
    def add_package(self, org, plugin_id, version, sha, publisher_id, key_id, by, ts) -> None:
        self._x("INSERT OR REPLACE INTO packages VALUES(?,?,?,?,?,?,?,?)",
                (org, plugin_id, version, sha, publisher_id, key_id, by, ts))

    def get_package(self, org, plugin_id, version):
        r = self._q("SELECT * FROM packages WHERE org_id=? AND plugin_id=? AND version=?", (org, plugin_id, version))
        return dict(r[0]) if r else None

    def list_packages(self, org, plugin_id):
        return [dict(r) for r in self._q("SELECT * FROM packages WHERE org_id=? AND plugin_id=? ORDER BY installed_at", (org, plugin_id))]

    def get_install(self, org, plugin_id):
        r = self._q("SELECT * FROM installs WHERE org_id=? AND plugin_id=?", (org, plugin_id))
        if not r:
            return None
        d = dict(r[0]); d["granted"] = json.loads(d.pop("granted_json")); d["config"] = json.loads(d.pop("config_json"))
        return d

    def list_installs(self, org):
        out = []
        for r in self._q("SELECT plugin_id FROM installs WHERE org_id=? ORDER BY plugin_id", (org,)):
            out.append(self.get_install(org, r["plugin_id"]))
        return out

    def put_install(self, org, plugin_id, active, previous, status, reason, granted, config, ts, by) -> None:
        self._x("INSERT OR REPLACE INTO installs VALUES(?,?,?,?,?,?,?,?,?,?)",
                (org, plugin_id, active, previous, status, reason, json.dumps(granted, sort_keys=True),
                 json.dumps(config, sort_keys=True), ts, by))

    def set_status(self, org, plugin_id, status, reason, ts, by) -> None:
        self._x("UPDATE installs SET status=?, status_reason=?, updated_at=?, updated_by=? WHERE org_id=? AND plugin_id=?",
                (status, reason, ts, by, org, plugin_id))

    def delete_plugin(self, org, plugin_id) -> list[str]:
        shas = [r["sha256"] for r in self._q("SELECT sha256 FROM packages WHERE org_id=? AND plugin_id=?", (org, plugin_id))]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for t in ("installs", "packages", "approvals", "executions"):
                    self._db.execute("DELETE FROM %s WHERE org_id=? AND plugin_id=?" % t, (org, plugin_id))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK"); raise
        return shas

    # ---------------------------------------------------------------- approvals
    def add_approval(self, row: dict) -> None:
        self._x("INSERT INTO approvals VALUES(:id,:org_id,:plugin_id,:version,:package_sha256,:tool,:input_sha256,"
                ":requested_by,:requested_kind,:requested_at,:expires_at,'pending',NULL,NULL)", row)

    def get_approval(self, org, approval_id):
        r = self._q("SELECT * FROM approvals WHERE org_id=? AND id=?", (org, approval_id))
        return dict(r[0]) if r else None

    def list_approvals(self, org, status=None):
        sql, args = "SELECT * FROM approvals WHERE org_id=?", [org]
        if status:
            sql += " AND status=?"; args.append(status)
        return [dict(r) for r in self._q(sql + " ORDER BY requested_at DESC LIMIT 200", tuple(args))]

    def decide_approval(self, org, approval_id, new_status, by, ts, now) -> bool:
        return self._x("UPDATE approvals SET status=?, decided_by=?, decided_at=? WHERE org_id=? AND id=? "
                       "AND status='pending' AND expires_at>?", (new_status, by, ts, org, approval_id, now)) == 1

    def consume_approval(self, org, approval_id, now) -> bool:
        """Atomic single-use consume: exactly one concurrent caller can win."""
        return self._x("UPDATE approvals SET status='consumed' WHERE org_id=? AND id=? AND status='approved' "
                       "AND expires_at>?", (org, approval_id, now)) == 1

    def set_config(self, org, plugin_id, config, ts, by) -> bool:
        return self._x("UPDATE installs SET config_json=?, updated_at=?, updated_by=? WHERE org_id=? AND plugin_id=?",
                       (json.dumps(config, sort_keys=True), ts, by, org, plugin_id)) == 1

    # ---------------------------------------------------------------- install requests (Step 3)
    def add_request(self, row: dict) -> None:
        self._x("INSERT INTO requests VALUES(:id,:org_id,'install',:plugin_id,:version,:package_sha256,:publisher_id,"
                ":requested_json,:requested_by,:requested_kind,:requested_at,:expires_at,'pending',NULL,NULL,'')", row)

    @staticmethod
    def _request_row(r) -> dict:
        d = dict(r)
        d["requested"] = json.loads(d.pop("requested_json"))
        return d

    def expire_requests(self, org, now) -> list:
        """Marks overdue pending requests expired; returns the rows that changed (for blob cleanup)."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute(
                "SELECT id, package_sha256 FROM requests WHERE org_id=? AND status='pending' AND expires_at<=?", (org, now))]
            for r in rows:
                self._db.execute("UPDATE requests SET status='expired' WHERE org_id=? AND id=? AND status='pending'", (org, r["id"]))
            return rows

    def get_request(self, org, request_id):
        r = self._q("SELECT * FROM requests WHERE org_id=? AND id=?", (org, request_id))
        return self._request_row(r[0]) if r else None

    def list_requests(self, org, status=None, requested_by=None):
        sql, args = "SELECT * FROM requests WHERE org_id=?", [org]
        if status:
            sql += " AND status=?"; args.append(status)
        if requested_by:
            sql += " AND requested_by=?"; args.append(requested_by)
        return [self._request_row(r) for r in self._q(sql + " ORDER BY requested_at DESC LIMIT 200", tuple(args))]

    def pending_request_for(self, org, plugin_id):
        r = self._q("SELECT * FROM requests WHERE org_id=? AND plugin_id=? AND status='pending' LIMIT 1", (org, plugin_id))
        return self._request_row(r[0]) if r else None

    def decide_request(self, org, request_id, new_status, by, ts, note="", *, now=None) -> bool:
        """Atomic: only a still-pending, unexpired request can be decided, and only once."""
        sql = "UPDATE requests SET status=?, decided_by=?, decided_at=?, decision_note=? WHERE org_id=? AND id=? AND status='pending'"
        args = [new_status, by, ts, note[:300], org, request_id]
        if now is not None:
            sql += " AND expires_at>?"; args.append(now)
        return self._x(sql, tuple(args)) == 1

    def fail_request(self, org, request_id, note) -> bool:
        return self._x("UPDATE requests SET status='failed', decision_note=? WHERE org_id=? AND id=? AND status='approved'",
                       (note[:300], org, request_id)) == 1

    def list_failed_executions(self, org, limit=50):
        return [dict(r) for r in self._q("SELECT * FROM executions WHERE org_id=? AND status!='succeeded' "
                                         "ORDER BY started_at DESC LIMIT ?", (org, limit))]

    # ---------------------------------------------------------------- executions
    def add_execution(self, row: dict) -> None:
        self._x("INSERT INTO executions VALUES(:id,:org_id,:plugin_id,:version,:tool,:status,:exit_reason,:error,"
                ":started_at,:duration_ms,:output_bytes,:requested_by,:requested_kind,:approval_id,:backend,:mode,"
                ":log_text,:egress_json,:cleanup_ok)", row)

    def list_executions(self, org, plugin_id, limit=50):
        return [dict(r) for r in self._q("SELECT * FROM executions WHERE org_id=? AND plugin_id=? "
                                         "ORDER BY started_at DESC LIMIT ?", (org, plugin_id, limit))]

    # ---------------------------------------------------------------- audit (hash chained per org)
    def append_audit(self, org, ts, actor, kind, action, plugin_id, detail: dict) -> str:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                last = self._db.execute("SELECT hash FROM audit WHERE org_id=? ORDER BY seq DESC LIMIT 1", (org,)).fetchone()
                prev = last["hash"] if last else GENESIS
                rec = {"org": org, "ts": ts, "actor": actor, "kind": kind, "action": action, "plugin": plugin_id, "detail": detail}
                h = hashlib.sha256(prev.encode() + canonical_json(rec)).hexdigest()
                self._db.execute("INSERT INTO audit(org_id,ts,actor,actor_kind,action,plugin_id,detail_json,prev_hash,hash) "
                                 "VALUES(?,?,?,?,?,?,?,?,?)", (org, ts, actor, kind, action, plugin_id,
                                                              json.dumps(detail, sort_keys=True), prev, h))
                self._db.execute("COMMIT")
                return h
            except BaseException:
                self._db.execute("ROLLBACK"); raise

    def list_audit(self, org, plugin_id=None, limit=200):
        sql, args = "SELECT * FROM audit WHERE org_id=?", [org]
        if plugin_id:
            sql += " AND plugin_id=?"; args.append(plugin_id)
        rows = [dict(r) for r in self._q(sql + " ORDER BY seq DESC LIMIT ?", tuple(args + [limit]))]
        for r in rows:
            r["detail"] = json.loads(r.pop("detail_json"))
        return rows

    def verify_audit_chain(self, org) -> tuple[bool, str]:
        prev = GENESIS
        for r in self._q("SELECT * FROM audit WHERE org_id=? ORDER BY seq", (org,)):
            rec = {"org": r["org_id"], "ts": r["ts"], "actor": r["actor"], "kind": r["actor_kind"], "action": r["action"],
                   "plugin": r["plugin_id"], "detail": json.loads(r["detail_json"])}
            if r["prev_hash"] != prev or hashlib.sha256(prev.encode() + canonical_json(rec)).hexdigest() != r["hash"]:
                return False, "audit chain broken at seq %d" % r["seq"]
            prev = r["hash"]
        return True, "ok"
