# This file is part of Radicale - CalDAV and CardDAV server
# Copyright © 2026-2026 Dbq0917 <Dbq0917@users.noreply.github.com>
#
# This library is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This library is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Radicale.  If not, see <http://www.gnu.org/licenses/>.

"""Lazy cleanup of orphaned item cache entries."""

import logging
import os
import shutil
import time
from typing import cast

from radicale.storage.multifilesystem.cache import (
    ITEM_CACHE_CLEANUP_INTERVAL, CollectionPartCache)
from radicale.tests import BaseTest
from radicale.tests.helpers import get_file_content
from radicale.tests.test_base import TestBaseRequests as _TestBaseRequests


class TestItemCacheCleanup(BaseTest):
    """Tests for the lazy cleanup of the item cache."""

    def setup_method(self) -> None:
        _TestBaseRequests.setup_method(cast(_TestBaseRequests, self))
        self.configure({"storage": {"type": "multifilesystem"}})

    def test_orphaned_entry_removed_on_cache_hit(self) -> None:
        """A cache hit scans a collection without cleanup marker and
        removes cache entries whose item is gone from the file system."""
        self.mkcalendar("/calendar.ics/")
        event = get_file_content("event1.ics")
        path = "/calendar.ics/event1.ics"
        self.put(path, event)
        _, headers1, answer1 = self.request("GET", path, check=200)
        cache_folder = os.path.join(self.colpath, "collection-root",
                                    "calendar.ics", ".Radicale.cache", "item")
        cache_entry = os.path.join(cache_folder, "event1.ics")
        marker = os.path.join(cache_folder, ".Radicale.item-cache-cleanup")
        assert os.path.exists(cache_entry)
        assert os.path.exists(marker)
        # An orphaned cache entry has no matching item file.
        orphan = os.path.join(cache_folder, "orphan.ics")
        shutil.copy(cache_entry, orphan)
        # A collection restored from before the marker existed has none.
        os.remove(marker)
        _, headers2, answer2 = self.request("GET", path, check=200)
        assert not os.path.exists(orphan)
        assert os.path.exists(cache_entry)
        assert os.path.exists(marker)
        assert headers1["ETag"] == headers2["ETag"]
        assert answer1 == answer2

    def test_orphaned_entry_removed_on_expired_marker(self) -> None:
        """An expired cleanup marker triggers a rescan on a cache hit."""
        self.mkcalendar("/calendar.ics/")
        event = get_file_content("event1.ics")
        path = "/calendar.ics/event1.ics"
        self.put(path, event)
        self.get(path)
        cache_folder = os.path.join(self.colpath, "collection-root",
                                    "calendar.ics", ".Radicale.cache", "item")
        cache_entry = os.path.join(cache_folder, "event1.ics")
        marker = os.path.join(cache_folder, ".Radicale.item-cache-cleanup")
        assert os.path.exists(marker)
        # An orphaned cache entry has no matching item file.
        orphan = os.path.join(cache_folder, "orphan.ics")
        shutil.copy(cache_entry, orphan)
        # The last scan is longer ago than the cleanup interval.
        old = time.time() - ITEM_CACHE_CLEANUP_INTERVAL - 1
        os.utime(marker, (old, old))
        self.get(path)
        assert not os.path.exists(orphan)
        assert os.path.exists(cache_entry)
        assert os.path.getmtime(marker) > old

    def test_cleanup_failure_does_not_fail_request(
            self, monkeypatch, caplog) -> None:
        """A failing cleanup is logged and the request still succeeds."""
        self.mkcalendar("/calendar.ics/")
        event = get_file_content("event1.ics")
        path = "/calendar.ics/event1.ics"
        self.put(path, event)
        self.get(path)
        cache_folder = os.path.join(self.colpath, "collection-root",
                                    "calendar.ics", ".Radicale.cache", "item")
        marker = os.path.join(cache_folder, ".Radicale.item-cache-cleanup")
        assert os.path.exists(marker)
        # An orphaned cache entry has no matching item file.
        orphan = os.path.join(cache_folder, "orphan.ics")
        shutil.copy(os.path.join(cache_folder, "event1.ics"), orphan)
        os.remove(marker)

        def broken_clean(collection) -> None:
            raise OSError("cleanup failed")

        monkeypatch.setattr(CollectionPartCache, "_clean_item_cache",
                            broken_clean)
        caplog.set_level(logging.DEBUG, logger="radicale")
        self.get(path)
        assert "Item cache cleanup failed" in caplog.text
        assert os.path.exists(orphan)
        # The marker is not written, so the next request retries.
        assert not os.path.exists(marker)

    def test_cleanup_marker_stat_failure_does_not_fail_request(
            self, monkeypatch, caplog) -> None:
        """An unreadable cleanup marker is logged and the request still
        succeeds without scanning."""
        self.mkcalendar("/calendar.ics/")
        event = get_file_content("event1.ics")
        path = "/calendar.ics/event1.ics"
        self.put(path, event)
        self.get(path)
        cache_folder = os.path.join(self.colpath, "collection-root",
                                    "calendar.ics", ".Radicale.cache", "item")
        marker = os.path.join(cache_folder, ".Radicale.item-cache-cleanup")
        assert os.path.exists(marker)
        # An orphaned cache entry has no matching item file.
        orphan = os.path.join(cache_folder, "orphan.ics")
        shutil.copy(os.path.join(cache_folder, "event1.ics"), orphan)
        real_getmtime = os.path.getmtime

        def broken_getmtime(file, *args, **kwargs):
            if file == marker:
                raise OSError("stat failed")
            return real_getmtime(file, *args, **kwargs)

        monkeypatch.setattr(os.path, "getmtime", broken_getmtime)
        caplog.set_level(logging.DEBUG, logger="radicale")
        self.get(path)
        assert "Item cache cleanup failed" in caplog.text
        assert os.path.exists(orphan)
