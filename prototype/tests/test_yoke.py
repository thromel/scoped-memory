"""Memory List waits as long as Scoped Memory's rule check at the same task position (yoke.py)."""

import random
import time

from scoped_memory import yoke
from scoped_memory.store import Store
from tests.test_study import events, ready, send


def test_draw_uses_the_same_position_then_any_then_zero(tmp_path):
    store = Store(tmp_path, "m")
    assert yoke.draw(store, 3) == 0  # nothing recorded yet
    yoke.record(store, 5, 800)
    assert yoke.draw(store, 3) == 800  # no check at position 3: any position
    yoke.record(store, 3, 0)
    assert {yoke.draw(store, 3, random.Random(i)) for i in range(20)} == {0}  # same position first


def test_scoped_memory_records_its_wait_and_memory_list_waits_as_long(client, tmp_path):
    study = ready(client, cell=1)  # cell 1: Memory List first
    first, second = study["interface_tasks"]
    store = Store(tmp_path, "m")
    yoke.record(store, 0, 300)  # a Scoped Memory check of 300 ms at the first task
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    started = time.monotonic()
    send(client, first[0])  # Memory List: waits 300 ms before answering
    assert time.monotonic() - started >= 0.3
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    send(client, second[0])  # Scoped Memory: records its own check (no rules yet, so about 0 ms)
    sent = [e for e in events(client) if e["event"] == "request_sent"]
    assert sent[0]["yoked_delay_ms"] == 300 and sent[0]["rule_check_ms"] is None
    assert sent[1]["yoked_delay_ms"] is None and sent[1]["rule_check_ms"] < 100
    assert len(yoke._read(tmp_path / yoke.FILE)["0"]) == 2
