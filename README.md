# FX売買方針提案アプリ

USD/JPY, EUR/JPY, GBP/JPY, AUD/JPY, NZD/JPY, EUR/USD, GBP/USD, AUD/USD, NZD/USD, AUD/NZD の
10通貨ペアに対応。テクニカル指標・マルチタイムフレーム分析・サポート/レジスタンス分析をルールベースで組み合わせ、
売買方針（買い/売り/様子見）とその根拠を表示するローカルWebアプリです。外部AI APIは使用しません。

⚠️ 本アプリは投資助言ツールではなく、テクニカル分析の参考情報ツールです。

## セットアップ

```bash
pip install -r requirements.txt
```

## 起動

```bash
streamlit run app.py
```

ブラウザで `http://localhost:8501` が開きます。

## 構成

- `app.py` — Streamlitのメイン画面
- `src/data_fetcher.py` — yfinanceによる複数通貨ペアのOHLCVデータ取得
- `src/indicators.py` — SMA/RSI/MACD/ボリンジャーバンドの計算
- `src/charts.py` — plotlyによるチャート生成
- `src/support_resistance.py` — スイングポイント検出とサポート/レジスタンスライン算出
- `src/mtf_analysis.py` — 日足/4時間足/1時間足のマルチタイムフレームトレンド判定
- `src/strategy.py` — テクニカル・MTF・サポレジを統合したルールベース売買方針判定エンジン
