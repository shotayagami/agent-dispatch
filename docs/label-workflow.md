# ラベルで AI に作業を任せる仕組み

最終確認: 2026-11-14。実行ホストの `~/bin/agent-dispatch` と補助スクリプトを読んで書いた。

## 概要

GitHub と Gitea の Issue や PR にラベルを付けると、実行ホストで前の実行が終わった約 2 分後に動く `agent-dispatch` がそれを拾い、Codex または Claude に作業を渡す。1 回の起動で処理するのは 1 件だけで、PR のマージは人が行う。

対象は `AGENT_GH_OWNER` に設定した GitHub のオーナー配下と、Gitea の全リポジトリである。

## 構成

| 要素 | 実体 |
|---|---|
| 実行ホスト | Proxmox 上の LXC コンテナ（README の「実行環境」） |
| 起動 | systemd ユーザータイマー `agent-dispatch.timer`（`OnUnitInactiveSec=2min`）。service は oneshot で `TimeoutStartSec=65min` |
| 本体 | `~/bin/agent-dispatch` |
| 補助 | `agent-notify`（ntfy 通知）、`agent-impl-ai`、`agent-spec-ai`（担当の切り替え）、`agent-dispatch-handoff`（pr-fix の途中作業の引き継ぎ）、`agent-dispatch-verify`（impl の実装後の検証） |
| 検出 | `agent-detect`。systemd ユーザータイマー `agent-detect.timer`（毎時）で動く。対象は `~/.config/agent-detect/repos`（例は `systemd/agent-detect.repos.example`） |
| 状態とログ | `~/.local/state/agent-dispatch/` |
| 設定 | 環境変数 `AGENT_GH_OWNER`、`AGENT_GITEA_WEB`、`AGENT_GITEA_GIT`、`NTFY_AGENT_URL`、`NTFY_AGENT_TOPIC`（省略時は `agent-decisions`）。例は `systemd/env.example` |
| 決まり | `~/.claude/rules/agent-collaboration.md` と `agent-autonomy.md`。このリポジトリの `rules/` にサンプルがある |
| 役割定義 | `~/.claude/agents/spec.md` と `impl.md`。Codex と Claude に渡す役割の本文で、実行時に読む。このリポジトリの `agents/` にサンプルがある |
| テスト | `~/bin/tests`（`python3 -m unittest`） |

前回の実行が続いている間は flock で排他され、次の起動は何もせず終わる。

## ラベル

| ラベル | 付ける先 | 担当 | 結果 |
|---|---|---|---|
| `agent:spec` | Issue | Claude の `claude-opus-5-5`、次に `fable`。使えなければ Codex の `gpt-6.1-terra`、`gpt-6.2-sol`、`gpt-6.2-astra` の順 | 仕様を Issue にコメントする |
| `agent:spec-gemini` | Issue | Gemini（`agy`）の `gemini-4-neon-medium`、`gemini-4-neon-high`、`gemini-4-carbon-high`、`gemini-4-hydrogen-high` の順。使えなければ Claude の `claude-sonnet-5-5`、`claude-opus-5-5`、`fable`、次に Codex | `agent:spec` と同じ |
| `agent:impl` | Issue（仕様のコメントがあるもの） | Codex の `gpt-6-luna`。切り替えは後述 | worktree で実装し、PR を作ってレビューまで進める |
| `agent:impl-claude` | Issue（仕様のコメントがあるもの） | Claude の `claude-sonnet-5-5`、`claude-opus-5-5`、`fable` の順。使えなければ Codex（`agent:impl` と同じ順） | `agent:impl` と同じ |
| `agent:impl-gemini` | Issue（仕様のコメントがあるもの） | Gemini（`agy`）の `gemini-4-neon-medium`、`gemini-4-neon-high`、`gemini-4-carbon-high`、`gemini-4-hydrogen-high` の順。使えなければ Codex、次に Claude | `agent:impl` と同じ |
| `agent:pr-fix` | 利用者が作った PR | `agent:impl` と同じ | 既存 PR のブランチに修正を push し、PR に報告する |
| `agent:pr-fix-gemini` | 利用者が作った PR | `agent:impl-gemini` と同じ | `agent:pr-fix` と同じ |
| `agent:review` | 利用者が作った PR | 既定は Claude。使えなければ Codex | 差分のレビューを PR にコメントする |
| `agent:review-gemini` | 利用者が作った PR のうち、人が選んだもの | Gemini（Antigravity CLI の `agy`、`gemini-4-neon-high`）。ほかの AI には切り替えない | 2 人目のレビューを PR にコメントする |

## 使い方の流れ

1. Issue に依頼の内容を書き、`agent:spec` を付ける。
2. 次の起動（ほかに待ちがなければ約 2 分以内）で拾われ、処理が終わると Issue に `## 仕様` のコメントが付いて、ntfy に通知が届く。人の判断が要る点があれば、`## 判断待ち` が別のコメントで続くので、判断をコメントで返す。
3. 仕様を確認し、判断待ちがあれば決めて仕様に反映してから、`agent:impl` を付ける。PR ができ、レビューのコメントが付き、ntfy に通知が届く。
4. 人が PR を確認してマージする。修正が必要なら PR に指摘を書いて `agent:pr-fix` を付ける。追加の push のあとにもう一度レビューさせるなら `agent:review` を付ける。
5. マージしたら、作った worktree を `~/bin/worktree-cleanup` で片付ける。

拾われたラベルは着手の時点で外される。続けて依頼するときは、ラベルを付け直す。

## 処理の中身

### 共通

- 候補は GitHub を `gh search`、Gitea を `tea api` で探す。見つけたあと、Issue 本体で open であることとラベルが今も付いていることを確かめ、付いている最初の 1 件を取る。
- 拾う前に、利用者の名義のコメントを読む。「着手: …」のコメントのあとに「完了: …」か「中断: …」の行も、レビューの結果の末尾の行もなければ、着手が閉じていないとみなす。その場合はラベルを外さずに飛ばし、`## 判断待ち` のコメントと ntfy で 1 度だけ知らせる。着手を閉じると、次の起動で拾われる。着手を書いたのが dispatcher か手作業のエージェントかは区別しない。コメントを読めなかったときも飛ばす。
- ラベルを外してから「着手: …」のコメントを書く。終えたときは「完了: …」のコメントで着手を閉じる。止められた場合や失敗した場合は、「中断: …」のコメントと ntfy で知らせる。
- エージェントに渡す Issue の本文とコメントは、`gh` と `tea` にログインしている利用者の名義のものだけで、他人の本文は「(利用者以外が書いたため省略)」に置き換わる。
- エージェントには forge の道具も資格情報も渡さない。コメントの投稿、コミット、push、PR の作成は `agent-dispatch` が行う。
- Claude は `--restricted` で起動するのでユーザー設定を読まない。そこで、`bin/agent-dispatch` の `CLAUDE_PLUGINS` に書いたプラグイン (ponytail) と `CLAUDE_SKILLS` に書いたスキル (yomiyasu) だけを `--plugin-dir` で渡す。`CLAUDE_PLUGINS` に書いたプラグインでも、実行するホストの `~/.claude/settings.json` で無効にしたものは渡さない。以前はすべてのプラグインとスキルを渡していた。そのときはスキルの一覧で最初のプロンプトが約 7k から 21k トークンに増え (2026-11-18〜11-29 の実測)、呼ばれたスキルは yomiyasu だけだったので、渡すものを絞った。tokeneconomizer は渡さない。道具の除外は `--restricted` では読まれず、自身のモデル呼び出しの分だけ費用が増えるためである。スキルを呼べるよう、どの経路でも Skill ツールを渡す。
- MCP は次の項目の graphify を除いて `--strict-mcp-config` で読まない。LSP は使えるツールに含めないので使われない。
- `--restricted` ではリポジトリの CLAUDE.md が読まれない。そこで、作業ディレクトリを `--add-dir` にも渡し、環境変数 `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1` を付けて読ませる。`@` で取り込んだファイルと `.claude/CLAUDE.md` も読まれる。
- `--restricted` では、実行するホストの `~/.claude/CLAUDE.md` と `~/.claude/rules/*.md` も読まれない。Codex は `~/.codex/AGENTS.md` の指示でこれらを読むので、Claude にもそろえて渡す。これらの本文をつないだファイルを `--append-system-prompt-file` で渡すと、最初のプロンプトが約 16k トークン増える (2026-12-01 の実測)。rules の索引が指す `~/.claude/knowledge` は `--add-dir` で読めるようにし、シンボリックリンクとその先の両方への Edit と Write を `--disallowedTools` で拒否する。利用者の CLAUDE.md は PR 本文などを書く前に yomiyasu を呼ぶよう求めている。yomiyasu は最終稿を別のファイルに保存させるので、レビューと実装のプロンプトで、最終稿を出力のファイルだけに書くよう指示する。
- 実行するホストに `graphify` があれば、Claude を起動する前に `graphify update` で作業ディレクトリのグラフを作り、`graphify.serve` を MCP サーバーとして渡す。グラフは作業ディレクトリでなく一時ディレクトリに作る (`GRAPHIFY_OUT`)。Claude には Bash が無いので、Claude が graphify を使えるのはこの経路だけである。許可する道具はグラフを読む 8 つだけで、gh を呼ぶ PR の道具 (`list_prs`、`get_pr_impact`、`triage_prs`) は外す。道具の案内は `-p` の本文の末尾に 1 文足す。`graphify` が PATH に無いときと、グラフを作れないときは、graphify なしで続け、そのことをログに書く。systemd で動かすときは、unit の PATH に `graphify` のあるディレクトリ (`pip install --user` で入れたなら `~/.local/bin`) を入れる。graphify の venv には `mcp` の extra (`graphifyy[mcp]`) が要る。
- 読み取り専用の Codex は `--ignore-user-config` で起動し、読めるファイルを作業ツリーと実行に必要なものに限る。スキルの一覧と `~/.codex/AGENTS.md` はこの制限と関係なく渡るので、その本文を読めるよう、`~/.codex/skills`、`~/.agents/skills` と、AGENTS.md が指す `~/.claude/CLAUDE.md`、`~/.claude/rules`、`~/.claude/knowledge` の読み取りも許可する。`~/.codex/config.toml` は読まないので、そこで信頼済みにしたフックは動かない。実装の Codex はユーザー設定をそのまま読む。

### agent:spec

1. リポジトリを `--depth 100` で clone する。
2. Claude を `--restricted` で起動する。モデルは `claude-opus-5-5` で、利用できなければ `fable` で再試行する。MCP は読み込まず、使えるツールは Read、Grep、Glob、Skill と、仕様のファイルへの Write だけで、Bash は渡さない。時間は 20 分まで、費用の上限は 5 USD である。
3. 書かれた仕様を、`## 仕様` の形（決定、根拠、変更対象、検証方法、リスクと未決事項、次の担当）で Issue にコメントする。人の判断が要る点は `## 判断待ち` の節に書かれ、仕様とは別のコメントで投稿される。このとき仕様の末尾には、判断が決まるまで `agent:impl` を付けないよう書き、次の担当は人にさせる。「検証方法」には、実装後に自動で実行するコマンドを ` ```verify ` の囲みに 1 行 1 コマンドで書かせる（後述の実装後の検証）。書き終えた仕様は、保存する前に yomiyasu で推敲させる。Claude は Skill ツールで呼ぶが、Bash がないので検査スクリプトは動かせず、スキルにある目視の点検で代える。Codex はスキルのファイルを読み、検査スクリプトを記録なし (`--no-record`) で動かす。見出し、項目の名前、` ```verify ` の囲みの中身、コマンド、パス、識別子、数値は変えさせない。
4. Claude のどちらのモデルも利用できないと確認でき、途中の出力もない場合に限り、Codex `gpt-6.1-terra` を読み取り専用で起動する。MCP は読み込まず、web 検索も無効で、時間は 20 分までである。利用できなければ、同じ条件で `gpt-6.2-sol`、`gpt-6.2-astra` の順に再試行する。どれも使えなければ Issue に中断を報告して止まる。

### agent:impl

1. リポジトリごとの bare clone（`~/.local/state/agent-dispatch/repos/`）から、`~/.worktrees/<repo>-issue-<番号>` に worktree を作る。ブランチは `feat/issue-<番号>` で、起点は既定ブランチである。既定ブランチ以外を起点と PR の基準にするリポジトリは、`~/.local/state/agent-dispatch/base-branch` に `<forge>:<リポジトリ> <ブランチ>` の形で 1 行ずつ書く（例: `gitea:gitea/proj dev`）。書いたブランチが origin になければ中断する。同名のブランチがリモートにあれば中断する。
2. Codex を `workspace-write` で起動する。ネットワークは使えず、git の操作もさせない。時間は 20 分までで、Issue のコメントにある `## 仕様` に従って実装し、`.agent-impl-report.md` に報告を書く。
3. 実装後の検証。仕様の最後の ` ```verify ` の囲みを、`agent-dispatch-verify` がネットワークなし・HOME なしの sandbox（bwrap）で順に実行する。1 コマンドは 300 秒までで、終了コード 0 を成功とみなす。失敗したら、出力の末尾を添えて、実装した AI に同じモデルで最大 2 回直させ、検証をやり直す。直させる途中で AI が止まったときは、残った変更をもう一度検証してから PR に進む。起動から 25 分を過ぎていれば、systemd の制限時間に収まらないおそれがあるので直させない。検証を実行するたびに、その結果をジョブのログに残す。2 回以上実行したときは、PR の報告に「検証の経緯」を折りたたんで付け、各回の結果と終了コードを載せる。実装者へのプロンプトでは検証を通すために検査を弱めることを、仕様が求めていない限り禁じている。テストの削除や skip、期待値の書き換え、sleep や再試行の追加、テストの実行設定 (並列数、タイムアウト、対象の絞り込み) や lint・型検査の設定を緩めることがこれにあたる。失敗が環境によると考えたときは、コードを変えずに根拠の出力を報告に引用させる。直らなくても PR は作り、報告、完了のコメント、ntfy に「検証: 失敗」と書く。囲みがなければ「検証: 未実施」と書き、成功とは扱わない。失敗がすべて「コマンドが無い」（終了コード 127）のときは、実装ではなく sandbox の環境の問題として AI に直させず、「検証: 未実施」と書く。sandbox の中では git が動かない。LXC のコンテナで動かすときは、LXCFS が見せている `/proc/cpuinfo` や `/proc/meminfo` などを sandbox の `/proc` に読み取り専用で重ねる。重ねないと、sandbox からはホスト全体の CPU とメモリが見え、テストの道具がコンテナの上限を超えて並列に動く。実行の前に依存を用意する。対象は直下とコマンドに名前が出たディレクトリにある package-lock.json と、`AGENT_VERIFY_PYTHON_REQS` に書いた requirements である。用意にはネットワークだけを使える別の bwrap を使う。この bwrap には HOME も worktree も見せず、検査を通った lockfile と requirements の写しだけを入れる。lockfile で許すのは、取得元が registry.npmjs.org の tarball で、sha512 の integrity がある項目だけである。`.npmrc` は legacy-peer-deps の設定だけを許す。requirements は名前、版、条件の行だけを許し、pip には wheel だけを入れさせる。wheel の無いパッケージは `AGENT_VERIFY_PYTHON_SDIST` に書いたものに限って、取得用の sandbox の中でソースからビルドする。用意した一式は `~/.cache/agent-verify/<repo>/` に内容のハッシュで保管し、検証の sandbox に読み取り専用で重ねる。一式は 14 日で作り直す。用意できなかったときは終了コード 5 を返し、AI に直させずに「検証: 未実施」と書く。npm workspaces では lockfile に載った各パッケージの `package.json` も写し、直下と各パッケージの `node_modules` を重ねる。コマンドに名前が出たディレクトリの下にある lockfile も対象にする。`npm ci` には `--allow-git=none`、`--allow-remote=none`、`--allow-file=none` を付け、`package.json` にだけ書いた git や URL の依存を取りに行かせない。`AGENT_VERIFY_PG` に書いたリポジトリでは Debian の PostgreSQL 17 を `apt-get download` と `dpkg -x` で展開して保管し、検証の sandbox に読み取り専用で重ねる。各コマンドの前に、sandbox の /tmp で使い捨ての PostgreSQL を起動し (socket だけ、fsync なし)、接続先を指定した環境変数で渡す。起動できなかったときは終了コード 125 と決まった行を出し、その行があるときだけ環境の問題として扱う。新しいバージョンを取得できなければ、前に展開したバージョンを使う。
4. 変更されたファイルを名前で指定して add し、`feat: <タイトル> (#番号)` でコミットして push する。PR の本文は報告に `Closes #番号` を足したものである。
5. `.github/workflows/` か `.gitea/workflows/` を変える差分は push せずに中断する。変更が空のときも中断し、`## 判断待ち` が報告にあればそれを添える。
6. 実装していない AI が差分をレビューして PR にコメントし、完了のコメントと ntfy で知らせる。作業用の `.agent-*` ファイルはログの横の `<ログ>.files/` に移す。

### agent:impl-claude と agent:impl-gemini

`agent:impl` と同じ手順で、2. で最初に起動する AI だけを変える。`agent:impl-claude` は Claude を `--restricted` で起動し、ファイルの読み書きだけで実装させる。`agent-impl-ai codex-only` が有効でも Claude から始める。`agent:impl-gemini` は worktree のコピーを作り、指示ファイルとリンク、秘密情報らしい文字列のあるファイルを除いてから、bwrap の中の `agy` にそのコピーだけを読み書きさせる。シェル、URL、MCP は使わせない。成功したときだけ、コピーで変わったファイルを worktree に写す。どちらも、最初の AI が利用上限や認証エラーで使えないと確かめられたときだけ、表の順に切り替える。検証に失敗したときは、Codex と同じく実装した AI に直させる。Gemini には検証の出力をファイルで渡し、送る前にほかのファイルと同じ gitleaks の検査を通す。

### agent:pr-fix

次の条件をすべて満たす PR だけが対象になる。満たさなければ中断する。

- 作成者が利用者である。
- open である。
- fork からの PR ではない。
- 基準ブランチが、既定ブランチか、`base-branch` にそのリポジトリの行として書いたブランチである。
- リモートのブランチ先頭が PR の head と一致している。

PR 専用の worktree（`~/.worktrees/<repo>-pr-<番号>`）で、PR 本文と利用者のコメントにあるレビュー指摘を修正する。PR の本文か利用者のコメントに「Closes #N」(Fixes、Resolves も同じ) があれば、その Issue の本文と利用者のコメントを `.agent-issue.md` の先頭に足す。対象は 3 件までである。仕様と ` ```verify ` の囲みは Issue の側にあるので、pr-fix でも実装後の検証が動く。検証には最後の囲みを使うので、PR のコメントに囲みを書けば、そちらが優先される。pr-fix では、実装者がコードを変えなかったときも検証を実行する。検証が通り、報告に判断待ちが無く、引き継いだ途中作業も無ければ push はしない。このときは、PR が open で head が検証したコミットのままであることを確かめてから、報告と検証の結果を PR に書き、レビューを回し直す。それ以外の場合は中断し、検証の結果を報告に添える。検証コマンドが作業ツリーに新しく作ったファイルは、impl でも pr-fix でも消す。push の直前に PR の状態を測り直し、head が変わっていれば push しない。push は fast-forward のみで、`--force-with-lease` に PR の head を指定する。

元のブランチ（`feat/issue-<番号>`）の worktree に未コミットの変更がある場合は、元を変更せずにスナップショットを取り、専用 worktree に引き継ぐ。PR 専用 worktree に前回の途中変更が残っていれば、内容を記録して再開する。引き継ぎ中に元の内容が変わった場合や、作業元が複数ある場合は、変更を保持したまま中断する。無視対象のファイルは移動も削除もしない。

### agent:review

作成者が利用者の PR だけを扱う。PR の head を `refs/pull/<番号>/head` から取得し、`origin/<基準ブランチ>` との差分を `.agent-diff.patch` に書いてレビューさせる。結果は `## レビュー` から始まり、最後に `判定: 問題なし` か `判定: 要修正` が付く。

Claude は `claude-opus-5-5`（利用できなければ `fable`）を `--restricted` で起動し、使えるツールを読み取りと Skill、`git status`、`git log`、`git show`、`git grep`、`git diff`、`git ls-files`、`ls` に限る。時間は 8 分まで、費用の上限は 3 USD である。Codex の場合も読み取り専用で、時間は 8 分までである。

### agent:review-gemini

`agent:review` と同じ PR を対象に、Gemini が 2 人目としてレビューする。`agy` には Claude の `--restricted` に当たる指定がなく、既定ではワークスペースの外の読み書きとシェルの実行が通るので、次のように囲む。

- `agy` を bwrap の中で起動し、見せるのは `agy` の本体、ログインのトークン、PR の head を `git archive` で書き出したコピーだけにする。`--settings` で書き込み、シェル、URL、MCP と、HOME の読み取りを拒否する。
- コピーからは、`agy` が指示として読むファイルとフォルダ（`AGENTS.md`、`GEMINI.md`、`.agents/` とその別名、プラグイン）とシンボリックリンクを除く。
- 送る前に gitleaks で秘密情報を検査する。設定は固定で、PR に入った `.gitleaks.toml` や `gitleaks:allow` では外せない。候補のあるファイルは送らず、差分か本文にあればレビューをやめる。gitleaks が無ければ送らない。
- 出力にログインのトークンや秘密情報らしい文字列があれば投稿しない。出力の ` ```verify ` の囲みは pr-fix で実行されないよう ` ```text ` に変える。

利用上限に当たったら、ほかの AI に切り替えずに中断する。`gemini-4-carbon-high` で測ったときは 1 件に約 10 分かかり、5 件ほどで 5 時間の枠を使い切ったので、認証や課金のような重い変更に絞って付ける。PR の本文やコメントに「Closes #N」があれば、`agent:pr-fix` と同じくその Issue の内容も渡す。

## 担当の切り替え

| 作業 | 既定 | 利用不可のとき |
|---|---|---|
| spec | Claude `claude-opus-5-5`、次に `fable` | Codex `gpt-6.1-terra`、`gpt-6.2-sol`、`gpt-6.2-astra` の順。どれも使えなければ中断 |
| impl | Codex `gpt-6-luna`、次に `gpt-6.1-terra`、`gpt-6.2-sol`、`gpt-6.2-astra` | Claude `claude-sonnet-5-5`、`claude-opus-5-5`、`fable` の順（ファイルの読み書きだけで実装）。`impl-codex-only` が有効なら Claude には切り替えない |
| review（impl と pr-fix の後） | 実装していない AI。Codex が実装したときは Claude `claude-opus-5-5`、次に `fable` | もう一方の AI。どちらも使えなければ「独立レビューは未実施」と記録する |
| review（`agent:review`） | Claude `claude-opus-5-5`、次に `fable` | Codex |

同じ AI が 3 件続けて使えなかったときは、使えるようになるまで 1 日 1 回 ntfy で知らせる。1 件の中で複数のモデルを試しても 1 件と数え、1 度でも使えれば数え直す。数は `~/.local/state/agent-dispatch/down-<AI の名前>` に残る。

`review-by-codex` が有効な間は、レビューを最初から Codex が行い、Codex が使えなければ Claude に切り替える。実装と同じ AI がレビューしたときは、コメントにその旨が付く。

`gemini-spec-review` が有効な間は、`agent:spec` を `agent:spec-gemini` と同じ順で処理し、`agent:review` と impl の後のレビューを最初に Gemini（`gemini-4-neon-high`）が行う。Gemini のレビューが未実施に終わったときは、利用上限、秘密情報の検出、時間切れなど理由を問わず、上の表の順でレビューし、Gemini が未実施だった理由をコメントに書く。impl の後のレビューでは、dispatcher が実行した検証の結果も Gemini に渡す。Gemini が実装した PR（`agent:impl-gemini` と `agent:pr-fix-gemini`）のレビューには、実装者と別の AI にするため Gemini を使わない。`agent:review-gemini` はこの設定の影響を受けない。

切り替えるのは、利用上限、認証エラー、過負荷、コマンドが起動できないことを確認できた場合に限る。承認や安全上の拒否、時間切れ、原因が不明な失敗では切り替えない。impl では、途中の変更や生成物が worktree に残っている場合も切り替えない。

切り替えのコマンドは次のとおりである。状態は `~/.local/state/agent-dispatch/` にあるファイルの有無で決まる。

| コマンド | 状態ファイル | 内容 |
|---|---|---|
| `agent-impl-ai codex-only` / `default` / `status` | `impl-codex-only` | impl で Codex のモデルがすべて使えないときに、Claude へ切り替えるか |
| `agent-spec-ai review-codex` / `review-claude` / `status` | `review-by-codex` | レビューを最初から Codex にするか、既定に戻すか |
| `agent-spec-ai gemini-on` / `gemini-off` | `gemini-spec-review` | spec とレビューを Gemini に先に任せるか、元に戻すか |

2026-11-21 に `agent-spec-ai status` で確認した現在の状態は、impl が `default`（Claude へ切り替える）、review が既定（Claude）である。

## 検出ループ（agent-detect）

AI を使わずに、仕事の候補を見つけて Issue にする。毎時、対象のリポジトリごとに次の 2 つを調べる。

- 既定ブランチの最新の push の CI が失敗している（cancelled と skipped は対象外）。
- 利用者が作った PR が 14 日以上更新されていない。

2 回続けて見えたものだけを、各リポジトリに Issue として作る。ラベルは付けないので、仕様化を頼むときは人が `agent:spec` を付ける。同じ検出の Issue が開いていれば重複して作らない。検出が解消したら、コメントを付けて閉じる。取得に失敗したリポジトリは「不明」として扱い、Issue を閉じない。Issue の一覧を取得できなかったリポジトリは、件数と名前を表示する。3 回続けて取得できなければ ntfy で 1 度知らせ、取得できたら回数を 0 に戻す。Issue を作ったときだけ ntfy に知らせる。`agent-detect --dry-run` は検出結果を表示するだけである。

### アラートとセキュリティの検出

`AGENT_DETECT_ALERT_REPO` に置き場所のリポジトリを設定すると、次の検出も Issue にする。置き場所は GitHub に限る。取得元ごとの設定は README の「設定」にある。

| 取得元 | 対象 | 1 件の単位 | ラベル |
|---|---|---|---|
| Alertmanager | 発火中のアラート（Watchdog と InfoInhibitor、重大度 none と info を除く） | アラート名・名前空間・対象 | `incident` |
| Zabbix | 重大度が Average 以上の障害 | トリガー | `incident` |
| Wazuh | 修正版のある Critical と High の脆弱性 | ホスト × パッケージ | `security` |
| SimpleRisk | 閉じていないリスク | リスク | `security` |

- `incident` の Issue は、作ったあとに claude -p が読み取りだけで調査し、結果をコメントする。1 回の起動で 3 件までである。`security` の Issue は調査しない。
- 閉じた Issue と同じ検出がまた見えたら、新しく作らずに開き直し、再発の回数をコメントに書く。
- 取得に失敗した取得元の Issue は閉じない。
- Wazuh は、修正版があるかを `vulnerability.scanner.condition` で判定し、`Package default status` のものは数えない。indexer が Wazuh のホストの `127.0.0.1` だけで待ち受ける構成を前提に、起動のたびに SSH のポート転送を張り、読み終えたら閉じる。
- SimpleRisk は、API Extra がなくても読めるように、ログインしたセッションで `/api/v2/risks` を読む。Cloudflare Access の後ろにある前提で、サービストークンのヘッダを付ける。
- 資格情報とセッションの Cookie は、権限 700 の一時ディレクトリのファイルから渡し、コマンドの引数に出さない。

## 安全のための制限

- 利用者以外が作った PR は、`agent:review` でも `agent:pr-fix` でも扱わない。差分や本文が指示として読まれるのを避けるためである。ただし Gitea は全員が同じ `gitea` 名義で書き込まれるため、Gitea 上では作成者による絞り込みが効かない。外部の人の報告を依頼するときは、利用者が内容をコメントに書き直してからラベルを付ける。
- CI の定義を変える差分は push しない。
- 1 日の起動回数に上限がある（既定 60 回、環境変数 `AGENT_DISPATCH_DAILY_MAX` で変える）。検証の再実装も 1 回に数える。上限に達するとラベルを外さずに止め、翌日に自動で再開する。通知は 1 日 1 回である。金額は数えない。
- 危険な操作の判断は `agent-autonomy.md` の 3 段階（単独で実行、実行して報告、止まる）に従う。
- 閉じていない着手のコメントが残っている Issue や PR には手を付けない（`agent-collaboration.md`）。時間切れのあとに強制終了されると「中断」のコメントが書かれないので、そのときは人が「中断」のコメントで着手を閉じる。

## ログと調査

- ログは `~/.local/state/agent-dispatch/<日時>-<リポジトリ>-<番号>.log` にある。作業用のファイルは同名の `.log.files/` に残る。
- 起動の記録は `journalctl --user -u agent-dispatch` で見る。候補がなければ「候補: 0 件」と出る。
- `agent-dispatch --dry-run` は、候補を表示するだけで何も処理しない。
- 拾われないときは、ラベルが実在するか、Issue が open か、前回の実行が続いていないか（flock）を確かめる。GitHub の検索は反映が遅れることがある。
- 中断のコメントが付いたときは、原因を取り除いてからラベルを付け直す。実装の途中で止まった場合は、worktree が残っている。
