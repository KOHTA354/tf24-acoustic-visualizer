# Project: tf24-td-visualizer

24ch球面マイクアレイ「TF24」で実測したRIR（`data/raw/IR_0mm_24ch.wav`）を楽曲WAVに畳み込み、C-C法で算出した3D音響インテンシティ（伝搬方向ベクトル）をTouchDesigner（`particlesGPU`）用の60fpsタイムラインCSVへ変換するパイプライン。

## Commands
- 依存追加: `uv add <package>`（`pip` は使用禁止）
- パイプライン実行: `uv run tf24-td`
- 自動テスト: `uv run pytest`
- コード整形・検査: `uv run ruff check --fix . && uv run ruff format .`

## Architecture & Rules
- コアロジックは `src/tf24_td/` 配下にモジュール分割して実装し、ルート直下に単発スクリプトを乱立させない。
- 物理規約・座標系・数式は @.claude/rules/tf24_physics.md を厳守すること。
- TouchDesigner用CSV仕様は @.claude/rules/td_output_spec.md に従うこと。
- 実装・修正後は必ず `uv run pytest` と `uv run ruff check .` を実行し、すべてパスした状態で完了報告すること。

## Prohibitions
- インテンシティベクトルの符号を反転させない（伝搬方向を正とする）。
- 0.5秒IRの60秒引き伸ばし処理や、12軸個別CSV（48列）は実装・出力しない。
