import pii
from samples import SAMPLES


def test_regex_finds_fixed_patterns():
    found = {(e.kind, e.value) for e in pii.find_by_regex(SAMPLES["ハードウェア障害（部品交換）"])}
    assert ("phone", "080-1111-2222") in found
    assert ("email", "k.tanaka@minato-ss.example.co.jp") in found
    assert ("serial", "22SM6B450123") in found
    assert ("number", "00123456") in found


def test_ip_addresses():
    found = {(e.kind, e.value) for e in pii.find_by_regex(SAMPLES["リモート接続の支援"])}
    assert ("ip", "192.168.10.25") in found
    assert ("ip", "192.168.10.30") in found
    assert ("phone", "090-3333-4444") in found


def test_postal_not_taken_from_phone():
    kinds = [(e.kind, e.value) for e in pii.find_by_regex("電話は090-1234-5678、〒530-0001です")]
    assert ("phone", "090-1234-5678") in kinds
    assert ("postal", "〒530-0001") in kinds
    assert len(kinds) == 2


def test_llm_output_ignores_strings_not_in_text():
    text = "株式会社ひかり物流の中村美咲です。"
    out = '前置き {"names": ["中村美咲", "田中一郎"], "companies": ["株式会社ひかり物流"], "addresses": []} 後書き'
    ents = pii.parse_llm_entities(out, text)
    assert [(e.kind, e.value) for e in ents] == [("name", "中村美咲"), ("company", "株式会社ひかり物流")]


def test_mask_and_unmask_round_trip():
    text = SAMPLES["ハードウェア障害（部品交換）"]
    ents = pii.find_by_regex(text) + [
        pii.Entity("name", "田中健一"),
        pii.Entity("company", "株式会社みなと製作所"),
        pii.Entity("address", "大阪市中央区本町2-3-4 本町ビル8階"),
    ]
    m = pii.mask(text, ents)
    assert pii.leaks(m.masked, m.mapping) == []
    for tok in ("［氏名1］", "［会社1］", "［住所1］", "［シリアル1］", "［番号1］", "［電話1］", "［メール1］"):
        assert tok in m.masked
    assert pii.unmask(m.masked, m.mapping) == text


def test_unmask_accepts_half_width_brackets():
    assert pii.unmask("[会社1] [氏名1]様", {"［会社1］": "株式会社A", "［氏名1］": "山田太郎"}) == "株式会社A 山田太郎様"


def test_clean_reply_removes_placeholders_and_adds_signature():
    text = ("株式会社A 山田様\n\nいつもありがとうございます。担当の［担当者名］でございます。\n"
            "**ご確認ください**\n---\n# ［会社名］ テクニカルサポート担当 ［担当者名］")
    out = pii.clean_reply(text, "Nutanix 松本")
    assert "［担当者名］" not in out and "［会社名］" not in out
    assert "---" not in out.split("――")[0] and "#" not in out and "**" not in out
    assert out.endswith("Nutanix 松本")
    assert "ご確認ください" in out
    assert "いつもありがとうございます。担当のNutanix 松本でございます。" in out
