# GitHub 公開手順

このフォルダ（`ネットワークツール/`）をそのまま1つのGitHubリポジトリとして公開する手順。
コマンドは **このフォルダ内で** 実行する。`gh`（GitHub CLI）が `shuyaofficial` で認証済みであることを前提とする。

> ⚠️ **公開前の最重要事項**: `data/`（認証情報 `credentials.json`・取得ログ・SQLite DB）と `.venv/` は
> `.gitignore` で除外済み。**手順1の確認で、これらが追跡対象に入っていないことを必ず目視すること。**

---

## 手順0 — 事前確認（1回だけ）

```bash
gh auth status          # Logged in to github.com account shuyaofficial なら OK
git --version           # git があること
```

---

## 手順1 — ローカルリポジトリの初期化と安全確認

```bash
# このフォルダで（未初期化なら）
git init -b main

# .gitignore が効いているか＝機密が追跡対象に入っていないかを確認
git add -A
git status --short | grep -iE 'data/|\.venv/|credentials|\.db$|\.log$'
```

**上のgrepが何も表示しなければ安全**（＝認証情報・ログ・DB・仮想環境はコミットされない）。
もし表示されたら公開を中止し、`.gitignore` を見直すこと。

続けて内容を確認:

```bash
git status --short | head -40      # コミット対象の一覧を目視
```

コード・`static/`・`shared/`・`vendor-src/xterm/`・各 `説明書.html`・`README.md`・`DESIGN.md`・
`LICENSE`・`構築レポート.html` が対象。`data/` や `.venv/` が無いことを再確認。

---

## 手順2 — 最初のコミット

```bash
git add -A
git commit -m "feat: ネットワークツール 6アプリ（マクロ/Ping/ログ/FW/コンフィグ/ターミナル）"
```

---

## 手順3 — GitHub にリポジトリを作成して公開

`gh` を使えばリポジトリ作成・リモート登録・push が1コマンドで済む。

```bash
# public で公開する場合
gh repo create network-tools --public --source=. --remote=origin --push \
  --description "ネットワークエンジニア向けの完全独立6ツール（FastAPI + ビルド不要UI）"
```

- 非公開にしたい場合は `--public` を `--private` に変える。
- リポジトリ名 `network-tools` は好みで変更可。

作成後、リポジトリURLが表示される。ブラウザで開いて確認:

```bash
gh repo view --web
```

---

## 手順4 — 公開後の確認（任意だが推奨）

GitHub上で以下を目視:

1. **`data/` フォルダが存在しないこと**（認証情報・ログが上がっていない）
2. `README.md` がトップに表示され、各アプリ説明書へのリンクが機能すること
3. `LICENSE` が「MIT」と認識されていること（リポジトリ右側の About に出る）

`説明書.html` や `構築レポート.html` はGitHub上では**ソース表示**になる（ブラウザで直接レンダリングされない）。
レンダリング済みで見せたい場合は手順5へ。

---

## 手順5 —（任意）GitHub Pages で説明書を公開

HTMLの説明書・構築レポートをブラウザで直接見られるようにする場合:

```bash
# main ブランチのルートを Pages のソースにする
gh api -X POST repos/shuyaofficial/network-tools/pages \
  -f "source[branch]=main" -f "source[path]=/" 2>/dev/null || \
  echo "→ 失敗する場合は GitHub の Settings > Pages から main / (root) を選択"
```

数分後、以下で各ページが見られる（`%E2%80%A6` はURLエンコード。日本語ファイル名のため）:

- 構築レポート: `https://shuyaofficial.github.io/network-tools/構築レポート.html`
- 各説明書: `https://shuyaofficial.github.io/network-tools/06_terminal/説明書.html` など

> ⚠️ **Pages は公開Webに出る**。ソースコードと説明書のみを載せる分には問題ないが、
> `data/` が除外されていること（手順1）が前提。バックエンド（FastAPI）はPagesでは動かない
> ＝静的な説明書とコードの閲覧のみ。実アプリは各自 `bash start.sh` で手元起動する。

---

## 更新の反映（2回目以降）

```bash
git add -A
git commit -m "docs: 説明書を更新"
git push
```

Pages を有効にしていれば、`main` への push で数分後に自動反映される。

---

## トラブルシューティング

| 症状 | 対処 |
|------|------|
| `data/` が push されそう | `.gitignore` に `data/` があるか確認。既に追跡済みなら `git rm -r --cached */data` |
| `gh: authentication required` | `gh auth login` で再認証（HTTPS・ブラウザ認証） |
| リポジトリ名が既に存在 | 別名にするか `gh repo delete` で削除してから再作成 |
| Pages で日本語ファイルが404 | ファイル名を英語に変えるか、URLエンコードしたパスでアクセス |
