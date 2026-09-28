"""tools/fetch_gelbooru_tags.py on canned pages; no network."""

import importlib.util
import io

import pytest
from studio.settings import REPO_ROOT

spec = importlib.util.spec_from_file_location(
    "fetch_gelbooru_tags", REPO_ROOT / "tools" / "fetch_gelbooru_tags.py"
)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

# id, name, type, count. By count, pages of 3: [900 800 700] [500 400 90] [60 5 3] [2 1].
TAGS = [
    (1, "1girl", 0, 900), (2, "hatsune_miku", 4, 500), (3, "vocaloid", 3, 400),
    (4, "rare_a", 0, 5), (5, "long_hair", 0, 700), (6, "some_artist", 1, 60),
    (7, "rare_b", 0, 1), (8, "rare_c", 0, 2), (9, "rare_d", 5, 3),
    (10, "smile", 0, 800), (11, "tom_&amp;_jerry", 3, 90),
]
PAGE = 3


class Api:
    """Serves TAGS by count, PAGE per pid; `die_at` raises on that call (a killed run)."""

    def __init__(self, tags=TAGS, die_at=None):
        self.tags, self.die_at, self.calls = tags, die_at, []

    def __call__(self, pid):
        self.calls.append(pid)
        if len(self.calls) == self.die_at:
            raise KeyboardInterrupt
        by_count = sorted(self.tags, key=lambda t: -t[3])
        return [
            {"id": i, "name": n, "type": t, "count": c}
            for i, n, t, c in by_count[pid * PAGE : (pid + 1) * PAGE]
        ]


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(tool, "MIN_ROWS", 3)
    return tmp_path / "data" / "models" / "taggers" / "gelbooru.csv"


def run(api, *args):
    tool.main(["--sleep", "0", "--limit", str(PAGE), *args], fetch=api)


def test_scan_stops_at_the_first_page_under_min_count(out):
    api = Api()
    run(api)
    assert api.calls == [0, 1, 2]  # page 2 dips under 50; page 3 is never asked for
    assert out.read_text(encoding="utf-8").splitlines() == [
        "name,type,count", "1girl,0,900", "smile,0,800", "long_hair,0,700",
        "hatsune_miku,4,500", "vocaloid,3,400", "tom_&_jerry,3,90", "some_artist,1,60",
    ]
    assert not out.with_name("gelbooru.csv.partial").exists()


def test_scan_stops_on_a_short_page(out):
    api = Api()
    run(api, "--min-count", "0")
    assert api.calls == [0, 1, 2, 3]
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1 + len(TAGS)


def test_resume_after_a_torn_write_equals_an_uninterrupted_run(out):
    run(Api())
    whole = out.read_bytes()
    out.unlink()

    with pytest.raises(KeyboardInterrupt):
        run(Api(die_at=3))  # pages 0 and 1 landed
    partial = out.with_name("gelbooru.csv.partial")
    assert len(partial.read_text(encoding="utf-8").splitlines()) == 6
    with partial.open("a", encoding="utf-8") as f:
        f.write("6,some_artist,1,60\n4,rare_")  # died mid-way through page 2
    with pytest.raises(SystemExit, match="--resume"):
        run(Api())
    api = Api()
    run(api, "--resume")
    assert api.calls[0] == 2  # the cut page is fetched again, whole
    assert out.read_bytes() == whole


def test_a_tag_repeated_across_pages_is_kept_once(out):
    out.parent.mkdir(parents=True)
    # 1girl's count moved between two pages, so it came back on the later one. The empty name is
    # one Gelbooru really lists (type 4, the highest count of all).
    rows = [("", 4, 999), ("1girl", 0, 900), ("hatsune_miku", 4, 500), ("vocaloid", 3, 400),
            ("1girl", 0, 399)]
    assert tool.finish(rows, out, 0) == 3
    assert out.read_text(encoding="utf-8").splitlines()[1] == "1girl,0,900"


def test_resume_after_a_write_torn_inside_a_multibyte_name(out):
    # Review round 1: a kill inside a UTF-8 sequence must not make every resume fail to decode.
    run(Api())
    whole = out.read_bytes()
    out.unlink()
    with pytest.raises(KeyboardInterrupt):
        run(Api(die_at=3))
    partial = out.with_name("gelbooru.csv.partial")
    with partial.open("ab") as f:
        f.write(b"6,some_artist,1,60\n4,ra" + "é".encode()[:1])
    run(Api(), "--resume")
    assert out.read_bytes() == whole


def test_a_page_that_does_not_advance_stops(out):
    stuck = lambda pid: [{"id": 1, "name": "1girl", "type": 0, "count": 900}] * PAGE
    with pytest.raises(SystemExit, match="did not advance"):
        run(stuck)


def test_network_errors_are_retried(monkeypatch):
    answers = [tool.urllib.error.URLError("reset"), TimeoutError(),
               io.BytesIO(b'{"tag": [{"id": 1}]}')]

    def urlopen(req, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(tool.urllib.request, "urlopen", urlopen)
    assert tool.fetch_page(0, 100, {}, 0) == [{"id": 1}]


@pytest.mark.parametrize(
    "bad",
    [
        TAGS + [(12, "odd", 9, 100)],  # type code outside 0–6
        [t for t in TAGS if t[1] != "vocaloid"],  # a canary missing
        [(3, "vocaloid", 0, 400) if t[1] == "vocaloid" else t for t in TAGS],  # wrong type
    ],
)
def test_failed_checks_leave_the_existing_csv_untouched(out, tmp_path, bad):
    run(Api())
    before = out.read_bytes()
    with pytest.raises(SystemExit):
        run(Api(bad))
    assert out.read_bytes() == before

    src = tmp_path / "import.csv"
    src.write_text(
        "name,type,count\n" + "".join(f"{n},{t},{c}\n" for _, n, t, c in bad),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit):
        tool.main(["--from-csv", str(src)])
    assert out.read_bytes() == before


def test_from_csv(out, tmp_path):
    src = tmp_path / "import.csv"
    src.write_text(
        "name,type,count\n" + "".join(f"{n},{t},{c}\n" for _, n, t, c in TAGS[:6]),
        encoding="utf-8",
    )
    tool.main(["--from-csv", str(src), "--min-count", "100"])
    assert out.read_text(encoding="utf-8").splitlines()[1:] == [
        "1girl,0,900", "long_hair,0,700", "hatsune_miku,4,500", "vocaloid,3,400",
    ]
