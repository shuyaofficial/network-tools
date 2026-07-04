# DESIGN.md — ネットワークツール群 デザイン言語

6つの完全独立アプリが「同じ道具箱から出てきた」と一目で分かるための共通言語。
`Claude成果物/showcase-dynamic/DESIGN.md` のトークンを継承し、**長時間使う運用ツール**向けに再調整した。

## アートディレクション

- **方向性**: Precision instrument（精密計器）。暗室のコックピット。静かで、密度が高く、迷いがない。
- **トーン**: 誇張しない。装飾より判読性。色は「意味があるときだけ」使う。
- **判断基準**: ジョブズ基準 —— 削れる要素が残っていないか / 初見で3秒以内に「何をする画面か」分かるか / 操作の結果が必ず視覚で返ってくるか。
- **禁止**: グラデーションブロブ、無意味なカードの等間隔グリッド、テンプレ然としたヒーロー、常時アニメーション。

## スイート構成とアクセント色（固定）

各アプリは自分の `app.css` で `--accent` を1色だけ定義する。**アクセントは1アプリ1色。混ぜない。**

| # | アプリ | port | --accent | 意味 |
|---|--------|------|----------|------|
| 01 | マクロ作成 | 8601 | `#8B5CF6` violet | 生成・展開 |
| 02 | Ping | 8602 | `#34D399` green | 生死・疎通 |
| 03 | 事後ログ | 8603 | `#F472B6` pink | 記録・証跡 |
| 04 | FWポリシー | 8604 | `#FB923C` orange | 防御・警戒 |
| 05 | コンフィグ管理 | 8605 | `#818CF8` indigo | 構成・版管理 |
| 06 | ターミナル | 8606 | `#22D3EE` cyan | 対話・接続 |

## カラートークン（base.css で定義済み）

```
--bg-0:#0B0F1A   /* アプリ背景（最深部） */
--bg-1:#111827   /* パネル・サイドバー */
--bg-2:#0E1322   /* カード・入力欄の奥 */
--text:#E5E7EB   --muted:#9CA3AF   --faint:#6B7280
--line:rgba(255,255,255,.09)
--card:rgba(255,255,255,.04)
--ok:#34D399  --warn:#FBBF24  --err:#F87171  /* 状態色。装飾に流用しない */
```

- 状態色（ok/warn/err）は **状態表示にのみ**使う。ボタン装飾等に流用しない。
- コントラスト: 本文 4.5:1 以上。`--faint` は補足ラベル限定。

## タイポグラフィ

```
--font-ui:  system-ui,-apple-system,"Hiragino Sans","Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif
--font-mono:"SF Mono",ui-monospace,Menlo,Monaco,"Cascadia Mono",monospace
--t-sm:.8rem  --t-base:.92rem  --t-lg:1.05rem
--t-title:1.15rem            /* トップバーのアプリ名 */
--t-num:clamp(1.6rem,1.2rem + 1.5vw,2.4rem)  /* 計器数字 */
```

- **IPアドレス・ホスト名・コマンド・コンフィグ・ログは必ず `--font-mono`**。`font-variant-numeric: tabular-nums`。
- 見出しの多用禁止。1画面に H1 相当は1つ（トップバーのアプリ名）。

## 余白・形状・モーション

```
--radius-lg:14px  --radius-md:10px  --radius-sm:7px
--gap:12px  --pad:16px
--dur:480ms  --dur-fast:200ms
--ease:cubic-bezier(.22,1,.36,1)   /* 署名イージング */
```

- アニメは `transform` / `opacity` のみ。layout プロパティは触らない。
- モーションは「操作の結果を伝える」ためだけに使う（トースト、パネル展開、状態遷移）。飾りの常時アニメは禁止。
- `prefers-reduced-motion: reduce` でトランジション即時化（base.css 対応済み）。

## アプリシェル（全アプリ共通構造）

```
┌──────────────────────────────────────────┐
│ topbar: ●(accent dot) アプリ名 ・ 状態表示 ・ 主要アクション │
├────────────┬─────────────────────────────┤
│ sidebar     │ main（作業領域）              │
│ (任意)      │                             │
└────────────┴─────────────────────────────┘
+ toast（右下） + modal（中央）
```

- topbar 左端: accent 色の丸ドット + アプリ名。これがスイートの署名。
- 主要アクション（実行/保存/接続）は topbar 右 or main 上部に **1つだけ** primary ボタン。他は ghost。
- 空状態（データ0件）には必ず empty-state（説明 + 最初の一歩のボタン）を置く。素の空白を見せない。

## コンポーネント（base.css 実装済みクラス）

`btn / btn-primary / btn-ghost / btn-danger`、`input / select / textarea`、`card`、`table`（.tbl）、
`badge`、`dot`（.ok/.warn/.err/.idle）、`tabs`、`toast`、`modal`、`empty`、`kbd`、`switch`、`spinner`。

- ボタンの hover/active/focus-visible は base.css で設計済み。**独自ボタンを発明しない。**
- フォーカスリング（accent 2px）は絶対に消さない。

## アクセシビリティ

- セマンティックHTML（header/main/section、button は button 要素）。
- すべての操作はキーボード到達可能。Enter で主要アクション。
- 色だけで状態を伝えない（dot + テキストラベル併記）。

## 実装規約

- 各アプリは `shared/base.css` `shared/base.js` を **自分の `static/assets/` にコピー**して同梱（ランタイム共有禁止＝完全独立）。
- `app.css` には「`--accent` 定義 + アプリ固有スタイル」のみ書く。base.css を書き換えない。
- UIテキストは日本語。ラベルは名詞、ボタンは動詞（「実行」「保存」「接続」）。
- 1ファイル800行以内。超えたら分割。
