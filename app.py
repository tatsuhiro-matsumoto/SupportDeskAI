"""Support Desk AI — NAI のマルチテナントと、ローカル／フロンティアの使い分けを見せるデモアプリ。

起動: streamlit run app.py --server.address 0.0.0.0 --server.port 8501
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import streamlit as st
import yaml
from dotenv import load_dotenv

import pii
from nai_client import CallResult, NAIClient
from samples import SAMPLES

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

st.set_page_config(page_title="Support Desk AI", page_icon="💬", layout="wide")


# ---------------------------------------------------------------- 設定
@st.cache_data
def load_config() -> tuple[dict, str]:
    path = BASE / "config.yaml"
    if not path.exists():
        path = BASE / "config.example.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f), path.name


CFG, CFG_NAME = load_config()
NAI = CFG["nai"]
BASE_URL = os.getenv("NAI_BASE_URL") or NAI["base_url"]
TENANTS: dict = CFG["tenants"]


def client_for(tenant_id: str, endpoint: str | None = None) -> NAIClient:
    """テナントの接続先。エンドポイントに base_url / api_key_env があれば、そちらを優先する。"""
    t = TENANTS[tenant_id]
    ep = next((e for e in t["endpoints"] if e["name"] == endpoint), {}) if endpoint else {}
    base_url = ep.get("base_url") or BASE_URL
    key = os.getenv(ep.get("api_key_env") or t["api_key_env"], "")
    return NAIClient(base_url, key,
                     verify_tls=NAI.get("verify_tls", True), timeout_sec=NAI.get("timeout_sec", 60))


# ---------------------------------------------------------------- 利用量（この画面から送った分だけを数える）
if "usage" not in st.session_state:
    st.session_state.usage = []  # (time, tenant_id, tokens)


def record(tenant_id: str, r: CallResult) -> None:
    if r.ok:
        st.session_state.usage.append((time.time(), tenant_id, r.total_tokens))


def used_last_minute(tenant_id: str) -> int:
    now = time.time()
    return sum(tok for ts, tid, tok in st.session_state.usage if tid == tenant_id and now - ts < 60)


def meter(tenant_id: str) -> None:
    limit = TENANTS[tenant_id].get("token_limit_per_min") or 0
    used = used_last_minute(tenant_id)
    if limit:
        st.progress(min(used / limit, 1.0), text=f"直近1分の利用：{used:,} ／ 上限 {limit:,} トークン")
    else:
        st.caption(f"直近1分の利用：{used:,} トークン")
    st.caption("※ この画面から送った分の目安。正式な利用量はNAIの画面で確認します。")


def badge(kind: str) -> str:
    colors = {"local": ("#4B00AA", "ローカル"), "frontier": ("#7855FA", "フロンティア"),
              "program": ("#5D5D5D", "プログラム"), "app": ("#9E9E9E", "アプリ")}
    c, label = colors[kind]
    return (f'<span style="background:{c};color:white;padding:2px 10px;border-radius:10px;'
            f'font-size:0.8em;font-weight:600">{label}</span>')


def result_caption(r: CallResult) -> str:
    return f"{r.seconds:.1f} 秒 ／ {r.total_tokens:,} トークン（入力 {r.prompt_tokens:,}・出力 {r.completion_tokens:,}）"


def show_error(r: CallResult) -> None:
    if r.rate_limited:
        st.error("上限に達しました（429）。このテナントだけが止まり、他のテナントには影響しません。")
    else:
        st.error(f"エラー（{r.status or '-'}）：{r.error}")


# ---------------------------------------------------------------- ヘッダー
st.markdown("## 💬 Support Desk AI")
st.caption(f"NAI：{BASE_URL} ／ 設定：{CFG_NAME}")
tab1, tab2 = st.tabs(["① Tenant Chat（テナント別チャット）", "② Inquiry（問い合わせ対応・個人情報マスク）"])

# ================================================================ ① Tenant Chat
with tab1:
    tenant_id = st.radio("テナント", list(TENANTS), horizontal=True,
                         format_func=lambda k: TENANTS[k]["display_name"], key="t1_tenant")
    t = TENANTS[tenant_id]
    left, right = st.columns([1, 2], gap="large")

    with left:
        with st.container(border=True):
            st.markdown(f"### {t['display_name']}")
            st.markdown(f"**プラン**：{t.get('plan', '-')}")
            st.markdown(f"**APIキー**：環境変数 `{t['api_key_env']}`"
                        + (" ✅" if os.getenv(t["api_key_env"]) else " ⚠️ 未設定"))
            st.markdown("**使えるエンドポイント**")
            for ep in t["endpoints"]:
                where = f"（接続先：{ep['base_url']}）" if ep.get("base_url") else ""
                st.markdown(f"- `{ep['name']}` — {ep.get('label', '')}{where}")
            meter(tenant_id)
        if st.button("NAIに「使えるモデル」を問い合わせる", key="t1_models"):
            models, err = client_for(tenant_id).list_models()
            if models is not None:
                st.success("このAPIキーで見えるもの：\n\n" + "\n".join(f"- `{m}`" for m in models))
            else:
                st.warning(f"一覧を取得できませんでした：{err}")

    with right:
        ep_names = [ep["name"] for ep in t["endpoints"]]
        model = st.selectbox("エンドポイント", ep_names, key=f"t1_ep_{tenant_id}")
        hist_key = f"t1_hist_{tenant_id}"
        st.session_state.setdefault(hist_key, [])

        for m in st.session_state[hist_key]:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
                if m.get("caption"):
                    st.caption(m["caption"])

        with st.form(f"t1_form_{tenant_id}", clear_on_submit=True):
            q = st.text_area("メッセージ", height=80, placeholder="例：AHVでVMのスナップショットを取る手順は？")
            sent = st.form_submit_button("送信", type="primary")
        if sent and q.strip():
            st.session_state[hist_key].append({"role": "user", "content": q})
            msgs = [{"role": m["role"], "content": m["content"]} for m in st.session_state[hist_key]]
            with st.spinner(f"{model} に問い合わせ中…"):
                r = client_for(tenant_id, model).chat(model, msgs, max_tokens=600)
            record(tenant_id, r)
            if r.ok:
                st.session_state[hist_key].append(
                    {"role": "assistant", "content": r.text, "caption": f"{model} ／ " + result_caption(r)})
            else:
                st.session_state[hist_key].append(
                    {"role": "assistant",
                     "content": "⛔ 上限に達しました（429）" if r.rate_limited else f"⛔ エラー：{r.error}"})
            st.rerun()

        c1, c2 = st.columns(2)
        if c1.button("会話をクリア", key=f"t1_clear_{tenant_id}"):
            st.session_state[hist_key] = []
            st.rerun()

        with st.expander("上限テスト：続けて送る"):
            n = st.number_input("送る回数", 1, 50, 10, key="t1_n")
            if st.button("続けて送る", key=f"t1_burst_{tenant_id}"):
                rows = []
                prog = st.progress(0.0)
                for i in range(int(n)):
                    r = client_for(tenant_id, model).chat(
                        model, [{"role": "user", "content": "日本の四季について200字程度で説明してください。"}],
                        max_tokens=300)
                    record(tenant_id, r)
                    rows.append({"#": i + 1, "結果": "OK" if r.ok else ("429 上限" if r.rate_limited else f"NG {r.status}"),
                                 "トークン": r.total_tokens, "秒": round(r.seconds, 1)})
                    prog.progress((i + 1) / n)
                st.dataframe(rows, hide_index=True, width="stretch")
                ng = sum(1 for x in rows if x["結果"].startswith("429"))
                if ng:
                    st.warning(f"{ng} 回が上限で止められました。別のテナントに切り替えると、そちらは普通に使えます。")

# ================================================================ ② Inquiry
with tab2:
    inq = CFG["inquiry"]
    it = TENANTS[inq["tenant"]]
    st.markdown(f"**{it['display_name']}** の問い合わせ窓口として動きます。"
                f"個人情報は **ローカル**（`{inq['local_endpoint']}`）で隠してから、"
                f"**フロンティア**（`{inq['frontier_endpoint']}`）に渡します。")

    st.session_state.setdefault("inq_text", next(iter(SAMPLES.values())))
    cols = st.columns(len(SAMPLES))
    for col, (title, body) in zip(cols, SAMPLES.items()):
        if col.button(title, width="stretch"):
            st.session_state.inq_text = body
            st.session_state.pop("inq_result", None)
            st.rerun()
    st.text_area("問い合わせ", key="inq_text", height=120)
    run = st.button("▶ 実行", type="primary")

    if run:
        text = st.session_state.inq_text
        c_local = client_for(inq["tenant"], inq["local_endpoint"])
        c_front = client_for(inq["tenant"], inq["frontier_endpoint"])
        res: dict = {"text": text}

        # 2. 個人情報を見つけて隠す（ローカル＋正規表現）
        with st.spinner("STEP 2：ローカルモデルで個人情報を探しています…"):
            r2 = c_local.chat(inq["local_endpoint"],
                        [{"role": "system", "content": pii.EXTRACT_SYSTEM}, {"role": "user", "content": text}],
                        max_tokens=400, temperature=0)
        record(inq["tenant"], r2)
        res["r2"] = r2
        entities = pii.find_by_regex(text) + (pii.parse_llm_entities(r2.text, text) if r2.ok else [])
        m = pii.mask(text, entities)
        res["mask"] = m
        res["leaks"] = pii.leaks(m.masked, m.mapping)

        # 3. フロンティアで解決策を考える（漏れがあれば送らない）
        if not res["leaks"] and r2.ok:
            with st.spinner("STEP 3：フロンティアモデルで対応を考えています…"):
                r3 = c_front.chat(inq["frontier_endpoint"], [
                    {"role": "system", "content": inq.get("frontier_system", "")},
                    {"role": "user", "content": m.masked}], max_tokens=1200)
            record(inq["tenant"], r3)
            res["r3"] = r3
            if r3.ok:
                # 4. 記号を元に戻す（プログラム）
                draft = r3.text
                mm = re.search(r"【回答案】(.*)", draft, re.S)
                res["draft_masked"] = (mm.group(1) if mm else draft).strip()
                res["draft"] = pii.unmask(res["draft_masked"], m.mapping)
                # 5. 回答文に整える（ローカル）
                with st.spinner("STEP 5：ローカルモデルで回答文を整えています…"):
                    r5 = c_local.chat(inq["local_endpoint"], [
                        {"role": "system", "content": inq.get("polish_system", "")},
                        {"role": "user", "content": res["draft"]}], max_tokens=1000)
                record(inq["tenant"], r5)
                res["r5"] = r5
        st.session_state.inq_result = res

    res = st.session_state.get("inq_result")
    if res:
        m: pii.MaskResult = res["mask"]
        sent_pii = len(res["leaks"])
        if "r3" in res:
            st.success(f"フロンティアに渡した個人情報：{sent_pii} 件 ／ 隠した個人情報：{len(m.mapping)} 件")

        def card(step: str, title: str, kind: str):
            box = st.container(border=True)
            box.markdown(f"**{step}　{title}**　{badge(kind)}", unsafe_allow_html=True)
            return box

        b = card("STEP 1", "問い合わせ（原文）", "app")
        b.markdown(pii.highlight(res["text"], m.entities), unsafe_allow_html=True)

        b = card("STEP 2", "個人情報を隠す", "local")
        r2: CallResult = res["r2"]
        if not r2.ok:
            with b:
                show_error(r2)
        else:
            b.markdown(pii.highlight_tokens(m.masked), unsafe_allow_html=True)
            b.caption(result_caption(r2) + "　※ 電話・メール・郵便番号・IP・シリアル番号・ケース番号は正規表現でも検出")
            with b.expander("置き換えの対応表（アプリの中だけで持ち、どこにも送らない）"):
                st.table([{"記号": k, "元の値": v} for k, v in m.mapping.items()])

        if res["leaks"]:
            st.error(f"隠しきれていない個人情報があるため、フロンティアへの送信を止めました：{res['leaks']}")
        elif "r3" in res:
            r3: CallResult = res["r3"]
            b = card("STEP 3", "解決策を考える（Geminiに渡した文章と返事）", "frontier")
            b.markdown("**渡した文章**")
            b.markdown(pii.highlight_tokens(m.masked), unsafe_allow_html=True)
            b.markdown("**返事**")
            if r3.ok:
                b.markdown(pii.highlight_tokens(r3.text), unsafe_allow_html=True)
                b.caption(result_caption(r3))
            else:
                with b:
                    show_error(r3)

            if "draft" in res:
                b = card("STEP 4", "記号を元に戻す", "program")
                b.markdown(pii.highlight(res["draft"], m.entities), unsafe_allow_html=True)

            if "r5" in res:
                r5: CallResult = res["r5"]
                b = card("STEP 5", "回答文に整える", "local")
                if r5.ok:
                    b.markdown(r5.text)
                    b.caption(result_caption(r5))
                else:
                    with b:
                        show_error(r5)
