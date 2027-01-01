"""Regression tests for the psycopg2 pool unkeyed-connection crash.

No real Postgres is needed: FakePool mimics psycopg2's keyed semantics
(default key = thread id; putconn of a connection the pool does not
know raises PoolError: trying to put unkeyed connection).
"""
import threading

import pytest

from core import auth


class PoolError(Exception):
    pass


class FakeConn:
    closed = False

    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakePool:
    def __init__(self):
        self._used = {}
        self._rused = {}
        self.created = []

    def getconn(self, key=None):
        if key is None:
            key = threading.get_ident()
        if key in self._used:
            return self._used[key]
        conn = FakeConn()
        self.created.append(conn)
        self._used[key] = conn
        self._rused[id(conn)] = key
        return conn

    def putconn(self, conn, key=None, close=False):
        if key is None:
            key = self._rused.get(id(conn))
        if key is None or self._used.get(key) is not conn:
            raise PoolError("trying to put unkeyed connection")
        del self._used[key]
        self._rused.pop(id(conn), None)
        if close:
            conn.close()


@pytest.fixture
def fake_pool(monkeypatch):
    pool = FakePool()
    monkeypatch.setattr(auth, "_pg_pool", pool)
    monkeypatch.setattr(auth, "_db_url", lambda: "postgres://fake")
    return pool


def test_nested_connect_gets_distinct_connections(fake_pool):
    with auth._connect() as (outer, ph):
        assert ph == "%s"
        with auth._connect() as (inner, _):
            assert inner is not outer
    assert fake_pool._used == {}
    assert all(c.commits == 1 for c in fake_pool.created)


def test_return_unkeyed_connection_closes_instead_of_raising(fake_pool):
    conn = FakeConn()
    auth._return_pg_conn(fake_pool, conn, object())
    assert conn.closed


def test_get_pg_pool_returns_existing_pool(monkeypatch):
    pool = FakePool()
    monkeypatch.setattr(auth, "_pg_pool", pool)
    assert auth._get_pg_pool("postgres://fake") is pool


def test_connect_error_rolls_back_and_returns_connection(fake_pool):
    with pytest.raises(RuntimeError):
        with auth._connect() as (conn, _):
            raise RuntimeError("boom")
    assert fake_pool._used == {}
    assert fake_pool.created[0].rollbacks == 1
