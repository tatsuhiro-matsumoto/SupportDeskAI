import pii
from samples import SAMPLES


def test_regex_finds_fixed_patterns():
    ents = pii.find_by_regex(SAMPLES["請求額が先月と違う"])
    found = {(e.kind, e.value) for e in ents}
    assert ("phone", "090-1234-5678") in found
    assert ("email", "taro.yamada@example.com") in found
    assert ("number", "A1234567") in found


def test_postal_not_taken_from_phone():
    ents = pii.find_by_regex("電話は090-1234-5678、〒530-0001です")
    kinds = [(e.kind, e.value) for e in ents]
    assert ("phone", "090-1234-5678") in kinds
    assert ("postal", "〒530-0001") in kinds
    assert len(kinds) == 2


def test_llm_output_ignores_strings_not_in_text():
    text = "山田太郎です。"
    out = '前置き {"names": ["山田太郎", "田中一郎"], "addresses": []} 後書き'
    ents = pii.parse_llm_entities(out, text)
    assert [e.value for e in ents] == ["山田太郎"]


def test_mask_and_unmask_round_trip():
    text = SAMPLES["引っ越しで回線を移したい"]
    ents = pii.find_by_regex(text) + [
        pii.Entity("name", "佐藤花子"),
        pii.Entity("address", "大阪市北区梅田1-2-3 グランドハイツ501号室"),
        pii.Entity("address", "神戸市中央区三宮町4-5-6"),
    ]
    m = pii.mask(text, ents)
    assert pii.leaks(m.masked, m.mapping) == []
    assert "［氏名1］" in m.masked and "［住所1］" in m.masked and "［住所2］" in m.masked
    assert pii.unmask(m.masked, m.mapping) == text


def test_unmask_accepts_half_width_brackets():
    assert pii.unmask("[氏名1]様", {"［氏名1］": "山田太郎"}) == "山田太郎様"
