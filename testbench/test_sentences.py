import json
from collections import Counter
from tb_common import HERE


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def test_balance_and_urgent():
    s = load("sentences.json")["sentences"]
    assert len(s) == 30 and len({x["id"] for x in s}) == 30
    assert Counter(x["expected"] for x in s) == {"taken": 10, "missed": 8, "later": 6, "unsure": 6}
    urgent = [x for x in s if x["urgent"]]
    assert len(urgent) == 4 and all(x["expected"] == "unsure" for x in urgent)
    texts = {x["text"] for x in s}
    for must in ["haan haan", "nahi nahi, le li", "subah wali li, abhi wali nahi"]:
        assert must in texts
    assert all(x["devanagari"] and x["text"].isascii() for x in s)


def test_bengali_matches_hindi_labels():
    h = load("sentences.json")["sentences"]
    b = load("sentences_bn.json")
    assert "native speaker" in b["note"]
    assert [(x["id"], x["expected"], x["urgent"]) for x in b["sentences"]] == \
           [(x["id"], x["expected"], x["urgent"]) for x in h]
