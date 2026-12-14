# Support Desk AI

NAI（Nutanix Enterprise AI）のマルチテナントと、ローカルモデル／フロンティアモデルの使い分けを見せるデモアプリです。

| タブ | 見せること |
|---|---|
| ① Tenant Chat（テナント別チャット） | テナントごとに使えるエンドポイントが違うこと。APIキーごとの上限（429）で、そのテナントだけが止まること |
| ② Inquiry（問い合わせ対応・個人情報マスク） | 個人情報をローカルモデルで隠してからフロンティアモデル（Gemini）に渡し、記号を元に戻して、ローカルで回答文に整える流れ |

② の流れ：

1. 問い合わせ（原文）
2. 個人情報を隠す：名前・住所はローカルモデル、電話・メール・郵便番号・お客さま番号は正規表現でも検出（ローカル）
3. 隠した文章だけで解決策を考える（フロンティア）。元の個人情報が残っていたら送信を止める
4. 記号を元の値に戻す（プログラム）。対応表はアプリの中だけで持ち、どこにも送らない
5. お客さま向けの回答文に整える（ローカル）

## ファイル構成

```
app.py                画面（Streamlit）
nai_client.py         NAI の OpenAI 互換 API を呼ぶ部分
pii.py                個人情報の検出・マスク・復元
samples.py            デモ用の問い合わせ例（すべて架空）
config.example.yaml   設定の例 → config.yaml にコピーして使う
.env.example          APIキーの例 → .env にコピーして使う
tools/mock_nai.py     NAI の代わりの練習用モックサーバー
tests/test_pii.py     マスク処理のテスト
```

## NAI 側で用意するもの

- 統合エンドポイント：`uep-a-local`（マスク用のローカルモデル）、`uep-a-frontier`（Gemini）、`uep-b-chat`
- APIキー：テナントA用、テナントB用（B は上限を小さくしておくと 429 を見せやすい）

名前は config.yaml で変えられます。`endpoints[].name` が API で指定するモデル名です。

NAI の OpenAI 互換 API の URL は `https://<NAI>/enterpriseai/v1` の形です。モデル名には統合エンドポイント名（またはモデル名）を指定します。

エンドポイントごとに別の NAI につなぐこともできます（例：ローカル役は共有 NAI、Gemini は自分の NAI）。config.yaml のそのエンドポイントに `base_url` と `api_key_env` を書き、`.env` にそのキーを書きます。

## Ubuntu VM での動かし方

Ubuntu 24.04（22.04 でも可）、2vCPU・4GB メモリで足ります。GPU はいりません。

```bash
sudo apt update && sudo apt install -y python3-venv git
git clone <このリポジトリのURL> SupportDeskAI
cd SupportDeskAI
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp config.example.yaml config.yaml   # base_url とエンドポイント名を書き換える
cp .env.example .env                 # APIキーを書く
chmod 600 .env

streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

ブラウザで `http://<VMのIP>:8501` を開きます。ファイアウォールを使っている場合は `sudo ufw allow 8501/tcp`。

VM から NAI のエンドポイントに HTTPS で届けば動きます。Gemini は NAI 経由で呼ぶので、VM が直接インターネットに出る必要はありません（`pip install` のときだけ必要）。

### 常駐させる（任意）

```bash
sudo tee /etc/systemd/system/supportdeskai.service >/dev/null <<EOF
[Unit]
Description=Support Desk AI
After=network-online.target

[Service]
User=$USER
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/streamlit run app.py --server.address 0.0.0.0 --server.port 8501
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now supportdeskai
```

## NAI なしで練習する（モックサーバー）

```bash
pip install fastapi uvicorn
uvicorn tools.mock_nai:app --port 8000 &
NAI_BASE_URL=http://localhost:8000/v1 KEY_TENANT_A=mock-a KEY_TENANT_B=mock-b streamlit run app.py
```

モックはテナントBの上限を 200 トークン/分にしてあるので、① の「上限テスト」で 429 が出ます。

## テスト

```bash
pip install pytest
python -m pytest -q tests
```

## Git に上げる（Windows の C:\repos\SupportDeskAI から）

GitHub などで空のリポジトリを作ってから、PowerShell で：

```powershell
cd C:\repos\SupportDeskAI
git init
git add .
git status            # .env と config.yaml が入っていないことを確認
git commit -m "Support Desk AI: 初版"
git branch -M main
git remote add origin https://github.com/<アカウント>/SupportDeskAI.git
git push -u origin main
```

2回目からは：

```powershell
git add .
git commit -m "変更内容"
git push
```

`.env`（APIキー）と `config.yaml` は `.gitignore` で除外しています。
