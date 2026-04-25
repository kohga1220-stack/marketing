# Portfolio Tracker

ペイペイ証券の保有資産を観測するローカル Web アプリ。

## 構成

```
portfolio_tracker/
├── init_db.py                       # DB初期化・保有データ投入・初回価格取得
├── dashboard.py                     # Streamlit ダッシュボード
├── fetch_prices.py                  # 定期価格取得（launchd用）
├── com.portfolio.fetch_prices.plist # launchd設定ファイル
└── README.md
```

## セットアップ（Mac mini M4）

### 1. パッケージインストール

```bash
pip3 install yfinance streamlit plotly pandas
```

### 2. DB 初期化・初回価格取得

```bash
cd ~/portfolio_tracker
python3 init_db.py
```

成功すると以下が表示される：
- 「保有データを初期投入しました」
- 各ティッカーの取得結果（VT, SPY, ACWI, GLD, NVDA）
- 「価格取得が完了しました」

### 3. ダッシュボード起動

```bash
streamlit run dashboard.py
```

ブラウザで http://localhost:8501 を開く。

### 4. launchd 設定（毎日18時自動実行）

```bash
# ユーザー名と python3 パスを確認
whoami
which python3   # 例: /opt/homebrew/bin/python3

# plist の YOUR_USERNAME / YOUR_PYTHON3 を置換
sed -i '' "s|YOUR_USERNAME|$(whoami)|g" ~/portfolio_tracker/com.portfolio.fetch_prices.plist
sed -i '' "s|YOUR_PYTHON3|$(which python3)|g" ~/portfolio_tracker/com.portfolio.fetch_prices.plist

# LaunchAgents に登録
cp ~/portfolio_tracker/com.portfolio.fetch_prices.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.portfolio.fetch_prices.plist

# 動作確認（手動実行）
launchctl start com.portfolio.fetch_prices
cat ~/portfolio_tracker/fetch_prices.log

# 登録確認
launchctl list | grep portfolio
```

## トラブルシューティング

| 症状 | 対処 |
|------|------|
| yfinance で 403 エラー | VPN・ファイアウォール設定を確認 |
| Streamlit が起動しない | `pip3 install streamlit` を再実行 |
| launchd が動かない | plist 内のパスが正しいか再確認 |
| DB エラー | `rm portfolio.db && python3 init_db.py` |
