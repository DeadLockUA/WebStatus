import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from webstatuslib.paths import Paths
from webstatuslib.store import Store


class HomeTest(unittest.TestCase):
    """A test with its own temporary home folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.paths = Paths(self.home)

    def states(self):
        store = Store(self.paths.db)
        try:
            return store.all()
        finally:
            store.close()

    def put(self, *states):
        store = Store(self.paths.db)
        for state in states:
            store.update(state.row.session_id, lambda _: state)
        store.close()

    def shorten_lock_timeout(self):
        short = mock.patch.object(Store, "lock_timeout", 0.2)
        short.start()
        self.addCleanup(short.stop)

    def lock_database(self):
        self.shorten_lock_timeout()
        Store(self.paths.db).close()
        other = sqlite3.connect(self.paths.db, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        return other
