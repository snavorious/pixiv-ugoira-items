import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, os.pardir)
sys.path.insert(0, ROOT)

import pixiv_ugoira_items as I                              # noqa: E402

# The id-existence/frontier-detection ALGORITHM itself (including its own
# regression test for the real gap-near-the-frontier bug) is tested once,
# in pixiv-discovery's own test suite -- not duplicated here. These tests
# only cover that this project's thin wrappers delegate to it correctly
# with the right URL template, plus this project's own CLI/state logic.


def test_illust_exists_delegates_to_pixivdiscovery_with_illust_url(monkeypatch):
    calls = []
    monkeypatch.setattr(I.pixivdiscovery, "id_exists",
                        lambda url_fmt, iid, ua, log=print: calls.append((url_fmt, iid)) or True)
    assert I.illust_exists(100) is True
    assert calls == [(I.ILLUST_URL_FMT, 100)]


def test_detect_frontier_delegates_to_pixivdiscovery_with_illust_url(monkeypatch):
    calls = []

    def fake_detect_frontier(url_fmt, ua, **kw):
        calls.append((url_fmt, kw))
        return 12345

    monkeypatch.setattr(I.pixivdiscovery, "detect_frontier", fake_detect_frontier)
    frontier = I.detect_frontier(seed=1, margin=0, coarse_step=5_000_000,
                                 confirm_run=5)
    assert frontier == 12345
    assert calls[0][0] == I.ILLUST_URL_FMT
    assert calls[0][1]["seed"] == 1
    assert calls[0][1]["confirm_run"] == 5


def test_main_writes_sequential_items_and_updates_state(monkeypatch, tmp_path):
    out_path = str(tmp_path / "out.txt")
    state_path = str(tmp_path / "state.json")
    rc = I.main(["--start", "10", "--end", "13", "--limit", "100",
                "--out", out_path, "--state", state_path, "--quiet"])
    assert rc == 0
    with open(out_path) as fh:
        lines = fh.read().splitlines()
    assert lines == ["illust:10", "illust:11", "illust:12", "illust:13"]
    state = I.load_state(state_path)
    assert state["last_id"] == 13

    # Second run resumes from last_id+1.
    rc = I.main(["--end", "15", "--limit", "100",
                "--out", out_path, "--state", state_path, "--quiet"])
    assert rc == 0
    with open(out_path) as fh:
        lines = fh.read().splitlines()
    assert lines == ["illust:10", "illust:11", "illust:12", "illust:13",
                     "illust:14", "illust:15"]


def test_main_shuffle_order_does_not_advance_state(monkeypatch, tmp_path):
    out_path = str(tmp_path / "out.txt")
    state_path = str(tmp_path / "state.json")
    rc = I.main(["--start", "1", "--end", "100", "--limit", "10",
                "--order", "shuffle", "--seed", "1",
                "--out", out_path, "--state", state_path, "--quiet"])
    assert rc == 0
    state = I.load_state(state_path)
    assert state["last_id"] == 0   # unchanged -- shuffle sampling isn't the real sweep
    with open(out_path) as fh:
        assert len(fh.read().splitlines()) == 10


def test_main_limit_truncates(tmp_path):
    out_path = str(tmp_path / "out.txt")
    rc = I.main(["--start", "1", "--end", "1000", "--limit", "3",
                "--out", out_path, "--quiet"])
    assert rc == 0
    with open(out_path) as fh:
        assert fh.read().splitlines() == ["illust:1", "illust:2", "illust:3"]


def test_main_uses_detect_frontier_as_default_end(monkeypatch, tmp_path):
    monkeypatch.setattr(I, "detect_frontier", lambda log=print: 5)
    out_path = str(tmp_path / "out.txt")
    rc = I.main(["--start", "1", "--limit", "100", "--out", out_path, "--quiet"])
    assert rc == 0
    with open(out_path) as fh:
        assert fh.read().splitlines() == ["illust:1", "illust:2", "illust:3",
                                          "illust:4", "illust:5"]
