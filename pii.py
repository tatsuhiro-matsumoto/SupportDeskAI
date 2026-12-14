"""個人情報の検出・マスク・復元。

- 電話番号・メール・郵便番号・IPアドレス・シリアル番号・ケース番号などの「形が決まっているもの」は正規表現で必ず拾う
- 名前・会社名・住所はローカルLLMに抜き出させる（文中にない文字列は捨てる）
- 置き換えの対応表はアプリの中だけで持ち、NAIにもフロンティアにも送らない
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field

# 種類ごとの表示名（記号に使う）と色
KINDS = {
    "name": ("氏名", "#ffd6d6"),
    "company": ("会社", "#fde2f3"),
    "address": ("住所", "#ffe8c2"),
    "phone": ("電話", "#d6ecff"),
    "email": ("メール", "#e2d9ff"),
    "postal": ("郵便番号", "#d8f5e1"),
    "ip": ("IP", "#dff3f8"),
    "serial": ("シリアル", "#eeeeee"),
    "number": ("番号", "#f0f0f0"),
}

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("phone", re.compile(r"(?<![\d-])0\d{1,4}[-‐−ー]\d{1,4}[-‐−ー]\d{3,4}(?![\d-])|(?<!\d)0[789]0\d{8}(?!\d)")),
    ("ip", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    ("serial", re.compile(r"(?<=シリアル番号)[\s:：は]*[A-Za-z0-9]{8,}|(?<=S/N)[\s:：]*[A-Za-z0-9]{8,}")),
    ("postal", re.compile(r"〒\s?\d{3}[-‐−ー]\d{4}|(?<![\d-])\d{3}[-‐−ー]\d{4}(?![\d-])")),
    ("number", re.compile(r"(?<=お客さま番号)[\s:：は]*[A-Za-z0-9][A-Za-z0-9-]{4,}"
                          r"|(?<=契約番号)[\s:：は]*[A-Za-z0-9][A-Za-z0-9-]{4,}"
                          r"|(?<=会員番号)[\s:：は]*[A-Za-z0-9][A-Za-z0-9-]{4,}"
                          r"|(?<=ケース番号)[\s:：は]*[A-Za-z0-9][A-Za-z0-9-]{4,}")),
]

TOKEN_RE = re.compile(r"[［\[](氏名|会社|住所|電話|メール|郵便番号|IP|シリアル|番号)(\d+)[］\]]")

EXTRACT_SYSTEM = (
    "あなたは個人情報を検出するツールです。入力された文章から、人の名前（氏名）、会社名・組織名、住所だけを抜き出してください。"
    "出力はJSONだけにしてください。形式: {\"names\": [\"...\"], \"companies\": [\"...\"], \"addresses\": [\"...\"]}。"
    "会社名は「株式会社」などを含めて書かれているとおりに抜き出してください。"
    "文章に書かれている文字列をそのまま抜き出し、言い換えや補足はしないでください。"
    "電話番号・メールアドレス・郵便番号・IPアドレス・番号類は含めないでください。該当がなければ空の配列にしてください。"
)


@dataclass
class Entity:
    kind: str
    value: str


@dataclass
class MaskResult:
    original: str
    masked: str
    mapping: dict[str, str] = field(default_factory=dict)   # "［氏名1］" -> "山田太郎"
    entities: list[Entity] = field(default_factory=list)


def find_by_regex(text: str) -> list[Entity]:
    found: list[Entity] = []
    rest = text
    for kind, pat in PATTERNS:
        for m in pat.finditer(rest):
            value = m.group(0).strip(" :：は")
            if value:
                found.append(Entity(kind, value))
        # 拾ったものは次のパターンで二重に拾わないよう伏せておく
        rest = pat.sub(lambda m: "＊" * len(m.group(0)), rest)
    return found


def parse_llm_entities(llm_output: str, text: str) -> list[Entity]:
    """ローカルLLMの出力（JSON）を読む。文中に無い文字列は捨てる。"""
    m = re.search(r"\{.*\}", llm_output or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    out: list[Entity] = []
    for key, kind in (("names", "name"), ("companies", "company"), ("addresses", "address")):
        for v in data.get(key, []) or []:
            v = str(v).strip()
            if len(v) >= 2 and v in text:
                out.append(Entity(kind, v))
    return out


def mask(text: str, entities: list[Entity]) -> MaskResult:
    # 同じ値は同じ記号に。長いものから置き換える（「山田太郎」を「山田」より先に）
    uniq: dict[str, Entity] = {}
    for e in entities:
        uniq.setdefault(e.value, e)
    counters: dict[str, int] = {}
    value_to_token: dict[str, str] = {}
    for e in sorted(uniq.values(), key=lambda e: text.find(e.value)):
        label = KINDS[e.kind][0]
        counters[label] = counters.get(label, 0) + 1
        value_to_token[e.value] = f"［{label}{counters[label]}］"
    masked = text
    for value in sorted(value_to_token, key=len, reverse=True):
        masked = masked.replace(value, value_to_token[value])
    mapping = {tok: val for val, tok in value_to_token.items()}
    return MaskResult(original=text, masked=masked, mapping=mapping, entities=list(uniq.values()))


def unmask(text: str, mapping: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        key = f"［{m.group(1)}{m.group(2)}］"
        return mapping.get(key, m.group(0))
    return TOKEN_RE.sub(repl, text)


def leaks(text: str, mapping: dict[str, str]) -> list[str]:
    """マスク後の文章に、元の個人情報が残っていないか確かめる。"""
    return [v for v in mapping.values() if v and v in text]


def highlight(text: str, entities: list[Entity]) -> str:
    """個人情報に色を付けたHTML。"""
    out = html.escape(text)
    for e in sorted(entities, key=lambda e: len(e.value), reverse=True):
        color = KINDS[e.kind][1]
        out = out.replace(html.escape(e.value),
                          f'<span style="background:{color};padding:0 2px;border-radius:3px">{html.escape(e.value)}</span>')
    return out.replace("\n", "<br>")


def highlight_tokens(text: str) -> str:
    """記号（［氏名1］など）に色を付けたHTML。"""
    label_color = {v[0]: v[1] for v in KINDS.values()}
    out = html.escape(text)

    def repl(m: re.Match) -> str:
        color = label_color.get(m.group(1), "#eee")
        return f'<span style="background:{color};padding:0 2px;border-radius:3px;font-weight:600">{m.group(0)}</span>'
    return TOKEN_RE.sub(repl, out).replace("\n", "<br>")


PLACEHOLDER_LINE = re.compile(r"[［\[](?:会社名|担当者名|担当者|氏名|署名|部署名|電話番号|メールアドレス)[］\]]")


def clean_reply(text: str, signature: str) -> str:
    """回答文の後始末：区切り線・見出し記号・仮の記号の行を消し、署名を付ける。"""
    lines = []
    for line in (text or "").splitlines():
        s = line.strip()
        if re.fullmatch(r"[-‐ー―=＊*_]{3,}", s):
            continue
        s_line = re.sub(r"^\s*#+\s*", "", line).replace("**", "")
        if PLACEHOLDER_LINE.search(s_line):
            rest = PLACEHOLDER_LINE.sub("", s_line)
            rest = re.sub(r"テクニカルサポート|サポート|担当|[\s　、。：:]", "", rest)
            if len(rest) <= 8:          # 署名だけの行は消す
                continue
            s_line = re.sub(r"[［\[](?:担当者名|担当者|署名)[］\]]", signature or "担当", s_line)
            s_line = PLACEHOLDER_LINE.sub("", s_line)
        if signature and s_line.strip() == signature.strip():
            continue
        lines.append(s_line)
    body = "\n".join(lines).strip()
    return f"{body}\n\n――――――――――\n{signature}" if signature else body
