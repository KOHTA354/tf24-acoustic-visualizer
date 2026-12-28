# TF24 ハイブリッド造形（Houdini オフライン版）

TouchDesigner 版とは独立したパイプライン。既存の CSV を読むだけで、既存ファイルは変更しない。

> **状態**: Houdini 22.0.508（Apprentice、M2 / 16 GB）で、シーン構築・全キャッシュ・PoC 全 240 枚の描画まで実行済み。
> VEX のエラーは 0 件、EXR は 16 bit half。欠落・破損は 0 枚。Resolve での仕上げは未実施。

> **v04 は確定版**: 64.2 秒・3850 枚を描画済み（1 枚 平均 9.6 秒、合計 約 10 時間 20 分、EXR 11.9 GB）。仕上げの基準は 5 章の表と[仕様書](specs/tf24_houdini_spec.md)の 8 章。

> PoC の設定は **v02**（流線を半分・6 mm、音が引くと速く暗くなる）。最初の PoC（v01）は `hip/tf24_hybrid_v01.hipnc`・`cache/cache_*`・
> `renders/poc/` に残してあり、v02 とは混ざらない。下の表は v01 の実測で、v02 は 1 枚 平均 10.5 秒、キャッシュ 5.4 GB。

| PoC（4 秒）の実測 | 時間 | 容量 |
| --- | --- | --- |
| `cache_particles` / `flow_curves` / `wall_map` / `wall_strokes` | 43 / 21 / 40 / 14 秒 | 合計 6.7 GB |
| Karma CPU 1280×720、16 サンプル | 全 240 枚で 72 分（1 枚 平均 18.0 秒。他のアプリの負荷がないテストでは 13.2 秒） | 合計 917 MB（1 枚 約 3.8 MB） |

```
CSV → CTRL → 00a 発生 → POP Network（00b 移流 → 01 交差判定） → cache_particles
  ├ 00c 間引き → Trail → Add（id 別） → 02 整形 ……………… cache_flow_curves  → 06 → R
  └ 00d ヒット抽出 ┬ Solver（03 更新 ＋ 04 追加） … cache_wall_map     → 06 → G（パルスは B）
                   └ Trail → 05 ダッシュ線 ………… cache_wall_strokes → 06 → B
06 の出力 → Solaris → Karma CPU → renders/<name>/tf24_<name>.####.exr（<name> の既定は v02）
```

| 場所 | 内容 |
| --- | --- |
| `specs/` | [仕様書](specs/tf24_houdini_spec.md)、ホール寸法 |
| `vex/` | 全 VEX。シーンには埋め込まず、式で読み込む |
| `scripts/` | `edit_track.py`（曲の切り出しと最終音声）、`build_houdini_scene.py`（構築・キャッシュ・試し描き）、`render_sequence.py`（全範囲の描画）、`preview_mono.py`（全数検査とモノクロ動画）、`camera_path.py`（カメラの検算。v04 は `specs/camera_v04_one_take.json`、v03 は `specs/camera_one_take.json`、旧案 A・B は `specs/camera_full.json`）、`look_test.py`（v01 のシーンを使う流線の見た目の比較。本番のシーンとキャッシュは変えず `look_tests/` に出力）、`load_tf24_csv.py`、`check_exr.py` |
| `tests/` | Houdini なしで動く自己点検（`uv run pytest houdini_scan/tests`）と、`vcc_check.py`（本物の `vcc` で全 VEX を検査） |
| `hip/` `cache/` `renders/` `backup/` | 生成物（Git 対象外） |

## 1. 準備（人が行う）

1. [SideFX](https://www.sidefx.com/download/) から Houdini を入れ、Apprentice などのライセンスを有効にする。
   Apprentice は非商用で `.hipnc` になり、レンダリングは最大 1920×1080・透かし入り（条件は SideFX のサイトで確認する）。
2. 空き容量を 15 GB 以上にする（PoC のキャッシュは 6.7 GB）。

## 2. シーンを作る

ターミナルを開き、Houdini の環境を読み込む（パスのバージョンは入れたものに合わせる）。

```bash
cd /Applications/Houdini/Houdini22.0.508/Frameworks/Houdini.framework/Versions/22.0/Resources && source houdini_setup && cd -
```

リポジトリのルートで実行する。

```bash
hython houdini_scan/scripts/build_houdini_scene.py
```

- 全尺（v03）は別名で作る。シーン・キャッシュ・描画先は v01 / v02 と混ざらない:

  ```bash
  caffeinate -i hython houdini_scan/scripts/build_houdini_scene.py --name v03 --start 1 --end 2037 --preroll 390 --camera houdini_scan/specs/camera_one_take.json --cache
  ```

  カメラは `specs/camera_one_take.json`（28 mm 固定のワンカット）。`scripts/camera_path.py` で検算し、同じ計算を 1 フレームごとのキーに焼く。
  キャッシュは実測 7 分 41 秒・22 GB。`--preroll 390` は 6.5 秒。
- 64.2 秒版（v04）は新マスター `forever.wav` の 180〜210 秒 ＋ 285 秒〜終わり。音源 → CSV → シーンの順に作る:

  ```bash
  uv run python houdini_scan/scripts/edit_track.py cut
  ```

  ```bash
  uv run tf24-prepare-track houdini_scan/audio/forever_v04.wav --out-name forever_v04
  ```

  ```bash
  uv run python houdini_scan/scripts/edit_track.py final
  ```

  ```bash
  caffeinate -i hython houdini_scan/scripts/build_houdini_scene.py --spec houdini_scan/specs/scene_v04.json --cache
  ```

  曲名・範囲・カメラ・露出は `specs/scene_v04.json`、曲の切り方は `specs/edit_v04.json`。`--intro-floor 0.08` のように個別に上書きできる。
  描画は次のとおり（出力 `renders/v04_full/`。`renders/v04/` は 14 dB で描いたテスト画像なので混ぜない）。止まっても同じ行で続きから再開する:

  ```bash
  caffeinate -i hython houdini_scan/scripts/render_sequence.py --name v04 --resume
  ```

  ```bash
  uv run python houdini_scan/scripts/preview_mono.py --name v04_full --start 1 --end 3850 --gain 1.25 0.25 1.6 --grade 0.005 1.3 --fade 61.6 64.0 --audio houdini_scan/audio/forever_v04_final.wav
  ```

  `houdini_scan/audio/forever_v04_final.wav` が最終動画に付ける音（本編 = 新マスター、60.05〜60.35 秒で残響へ移る）。
- キャッシュ後に変えられる値（EXR だけ描き直す）: `/obj/tf24/fade_flow` の `intro_floor`（導入の明るさ、候補 0.05〜0.08）・`intro_end_s`・
  `flow_floor`、`/obj/tf24/CTRL` の `flow_range_db`。`loud_ref_db` は壁の明るさにも効くので、変えたらキャッシュも作り直す。
- `houdini_scan/hip/tf24_hybrid_v02.hipnc` と `houdini_scan/hip/build_report.txt` ができる。
- 最初の 13 フレームだけ計算し、**全 VEX の本当のコンパイル結果**をレポートに書く。`ERROR` が 0 件になるまで先に進まない。
- 再実行するとシーンは作り直される。前のファイルは `backup/` に残るが、手直しは引き継がれない。
- `hython` を使わない場合は、空のシーンの Python Shell から実行する:

```python
import sys

sys.path.insert(0, "<リポジトリ>/houdini_scan/scripts")
import build_houdini_scene as b

b.build()
```

## 3. GUI で人が確認・修正する項目

`build_report.txt` の `[ ]` を先に直す。そのうえで、名前がバージョンで変わりやすい次の項目を見る。

| 場所 | 確認すること |
| --- | --- |
| `pop_tf24` 内 POP Source | Emission Type = All Points、Impulse のみ有効、Inherit Attributes = `*`、初速は継承、ID 追加 |
| 同 POP Solver | **Integrate Velocity / Integrate Positions が OFF**（ON だと二重に動き、壁を抜ける） |
| 同 接続 | POP Source → `flow_advect` → `octa_hit` → Merge → POP Solver（3 番目の入力） |
| `wall_map_solver` 内 | 03 = (Prev_Frame, Input_2)、04 = (Input_2, Prev_Frame)、Merge が出力 |
| `trail_flow` / `trail_hits` | どちらも Preserve Original。流線は次の `lines_by_id`（Add SOP）が `id` ごとに線にする |
| `/stage/emit_material` | `displayColor` → emission_color、`tf24_alpha` → opacity、base と specular = 0 |
| `/stage/karma_poc` | CPU、カメラ、出力先。**beauty = half、OCIO 変換・トーンマップ・デノイズなし** |
| カメラ `/obj/cam_poc` | 動きの好み（Animation Editor で調整） |

VEX を直したら Python Shell で `b.reload_vex()` を実行する。

## 4. PoC（4 秒だけ）

範囲はフレーム **1247〜1486**。約 0.5 秒かけて音が引く区間 → フレーム 1277 で強い直接音 → 壁の反射が走る。
（完全な無音ではなく、曲中でいちばん落差の大きい箇所。）

1. **キャッシュ**: 次を実行する。4 つのキャッシュの所要時間が表示される。

   ```bash
   hython houdini_scan/scripts/build_houdini_scene.py --cache
   ```

   手直しをしたシーンでは、このコマンドを使わない（作り直されるため）。GUI で `cache_particles` →
   `cache_flow_curves` → `cache_wall_map` → `cache_wall_strokes` の順に **Save to Disk** を押し、**Load from Disk** を ON にする。
2. **Flipbook**: `/obj/tf24` を表示し、ビュー右上のカメラメニューで `cam_poc` を選ぶ。ビュー左側の
   Flipbook アイコンを右クリック → Flipbook with new settings → 範囲 1247〜1486、1280×720。
   見る点: 流線にワープ線がない、粒子が壁を抜けない、アタックで壁が光る、カメラ直前に線が残らない。
   赤・緑・青は仮の色（チャンネル分け）で、最終の色ではない。
3. **テスト EXR**: `/stage/render_poc` で 1247・1271・1279・1366・1486 の 5 枚を描き、1 フレームの秒数を記録する。
   手直しがなければ自動で計測できる（静寂・アタック・その後）:

   ```bash
   hython houdini_scan/scripts/build_houdini_scene.py --cache --frames 1247 1271 1279 1366 1486
   ```

4. **EXR の確認**: `HALF` と出れば OK。

   ```bash
   uv run python houdini_scan/scripts/check_exr.py houdini_scan/renders/v02/tf24_v02.1247.exr
   ```

5. **判断**: 秒数 × 240 で PoC 全体、秒数 × 2037 で全曲の描画時間を見積もる。問題なければ全範囲を描く。
   シーンは作り直さず、保存もしない。途中で止まったら `--resume` を付けると、ないフレームだけ描く。

   ```bash
   caffeinate -i hython houdini_scan/scripts/render_sequence.py
   ```

6. **全数検査とプレビュー**: 欠落・破損・形式を調べ、`renders/<name>/preview_mono_60fps.mp4` を作る（ffmpeg が必要、EXR は変更しない）。

   ```bash
   uv run python houdini_scan/scripts/preview_mono.py
   ```

7. **音付きの軽量版**: フレーム 1247〜1486 は原音の 996800〜1188800 サンプル目（20.7667〜24.7667 秒、48 kHz、1 フレーム = 800）。

   ```bash
   ffmpeg -i houdini_scan/renders/v02/preview_mono_60fps.mp4 -i data/raw/music/forever_test.wav \
     -filter_complex "[1:a]atrim=start_sample=996800:end_sample=1188800,asetpts=PTS-STARTPTS[a]" -map 0:v -map "[a]" \
     -c:v libx264 -preset slow -b:v 15M -maxrate 20M -bufsize 20M -pix_fmt yuv420p \
     -c:a aac -b:a 192k -movflags +faststart houdini_scan/renders/v02/preview_mono_60fps_av.mp4
   ```

   v01 の `uv run tf24-av-check` の結果（モノクロ仮合成）: 発光率 83 %（目標 25 % 以下）と明暗比 1.26×（目標 2× 以上）が未達、
   残り 4 項目は合格。流線が画面を埋めることと sRGB 変換が主因で、ロゴの影響はほぼない。

**合成の仕上げ値**（EXR はリニアのまま。`preview_mono.py --grade 黒引き ガンマ` で試せる）。案 C の軽量描画 240 枚での計算値:

| 流線の露出（立ち上がり / 減衰） | 黒引き / ガンマ | 発光率 | 明暗比 | ストロボ感 |
| --- | --- | --- | --- | --- |
| 0.20 / 0.12 秒（現在） | 0.010 / 1.5 | 22 % | 2.32× | 2.49×（余裕なし） |
| 0.20 / 0.12 秒（現在） | **0.005 / 1.4（推奨）** | 21 % | 2.14× | **2.25×** |
| 0.25 / 0.10 秒 | 0.010 / 1.5 | 19 % | 2.31× | 2.28× |
| 0.25 / 0.10 秒 | 0.005 / 1.4 | 18 % | 2.11× | 2.08× |

全尺 v03（等間隔 34 枚の実描画からの**推定**。上の表は PoC の 4 秒区間）では、同じ 0.005 / 1.4 でも発光率の中央値が 25 % を超える:

| 黒引き / ガンマ | 発光率の中央値（80 % 区間） | 強いアタック 8 か所の 1/30 秒の明るさ比（最大） |
| --- | --- | --- |
| 0.005 / 1.4 | 28.7 %（24〜35） | 2.59× |
| 0.005 / 1.3 | 24.5 %（21〜29） | 2.66× |
| **0.005 / 1.2（候補）** | 20.2 %（17〜24） | 2.73× |

ストロボ感の合否は 99 パーセンタイル（上限 2.5×）なので、全フレームを描いてから `tf24-av-check` で確定する。

立ち上がり・減衰は `load_tf24_csv.py` の `FLOW_RISE_S` / `FLOW_FALL_S`。描画の直前に掛かるので、変えてもキャッシュは作り直さなくてよい（EXR は描き直す）。

重いとき: `cache_particles` 側は `emit_spawn` の `pool_points`（40 万）、流線は `flow_select` の `flow_fraction`（0.03）、
描画は Primary Samples（16）を下げる。

## 5. DaVinci Resolve で 3 層に分ける

1. 連番を 1 クリップとして 60 fps で読み込む（プロジェクトも 60 fps）。
2. **色変換を切る**: Color Science を DaVinci YRGB（非管理）にするか、クリップの Input Color Space を Bypass にする。
   変換が入ると R・G・B が混ざり、層が分かれない。
3. Fusion ページで `MediaIn` を 3 つの **Channel Booleans** につなぎ、それぞれ次のように設定する。

   | 層 | To Red / Green / Blue |
   | --- | --- |
   | 流線 | すべて Red BG |
   | LiDAR 地図 | すべて Green BG |
   | パルス＋ダッシュ | すべて Blue BG |

4. 各層に色（Color Corrector など）と Glow を付ける。流線は細かいグロー、地図は暗めの単色、パルスは強いグローが目安。
5. **加算**（Merge の Alpha Gain = 0）で重ね、最後にガンマを付けて `MediaOut` へ。素材はリニアなので、そのままだと暗く見える。
   **v04 の正式な仕上げ基準（2026-12-27 確定、`renders/v04_full/`、18 dB）**は次のとおり。順番は Gain → 加算 → 黒引き → Gamma。

   | 層 | Gain |
   | --- | --- |
   | 流線（R） | 1.25 |
   | LiDAR 地図（G） | 0.25 |
   | パルス＋ダッシュ（B） | 1.6 |
   | 全体 | 黒引き 0.005、Gamma 1.3、61.6〜64.0 秒で黒へフェード |

   音は `houdini_scan/audio/forever_v04_final.wav` を先頭（0 秒）に合わせる。以下は v01〜v03 の場合。
6. 音: `data/raw/music/forever_test.wav` を置き、**20.767 秒**（= 1246 / 60）の位置を連番の先頭に合わせる。

### v04 の引き視点とマーカー（試作）

v04 のシーン・キャッシュ・EXR は変えない。`render_wide.py` は v04 のシーンをメモリ上でだけ変え、保存しない。

```bash
hython houdini_scan/scripts/render_wide.py --view houdini_scan/specs/camera_v04_w1.json --frames 919 2383 3601
```

- `camera_v04_w1.json`: 天井を消した斜め俯瞰（28 mm）。`camera_v04_w2.json`: 後壁の最上部からの内観（16 mm）。
  遠い点は細くなって消えるので、`look` で点と線を太くする（`vex/07_wide_view.vfl`）。`--set width_map=2.5 --tag test` で別フォルダに試せる。
- `camera_v04_pullout_w1.json`（試作済み）: 48.0 秒（フレーム 2881）までは v04 と同じカメラで、そこから天井を抜けて 60.3 秒に W1 俯瞰へ着地する。
  48.0 秒までは `renders/v04_full/` の EXR をそのまま使い、描くのは 2882〜3850 だけ。天井の消え方・太さ・輪郭線は `look_ramp` で決まる。

  ```bash
  caffeinate -i hython houdini_scan/scripts/render_wide.py --view houdini_scan/specs/camera_v04_pullout_w1.json --resume --frames $(seq 2882 3850)
  ```

  マーカーは `marker_overlay.py --view v04_pullout_w1 --hall`（輪郭線は天井の上に出てから自動で現れる）。
- `camera_v04_pullout_e1.json`（D1 / D2 の元）: 48.0 秒まで v04 と同じカメラ、52.28 秒の拍で天井を最高速度 9.8 m/s で通過し、56.8 秒から正中軸（X = 0）を
  視線方向に約 0.9 m だけゆっくり引いて、60.3 秒に完全静止する。採用した D2 の描画（途中で止まっても同じコマンドで続きから）:

  ```bash
  caffeinate -i hython houdini_scan/scripts/render_wide.py --view houdini_scan/specs/camera_v04_pullout_e1_d2.json --blur --tag blur --resume --frames $(seq 2882 3850)
  ```

  出力は `renders/v04_pullout_e1_d2_blur/`。`--blur --tag blur` を外すとブラーなしで `renders/v04_pullout_e1_d2/` に出る。マーカーは `marker_overlay.py --view v04_pullout_e1_d2 --hall`。
- `camera_v04_pullout_e1_d2.json`（**本番に採用**）/ `_d1`（比較用）: E1 と同じ動きで、56.8〜60.3 秒のドリフトだけを約 3.8 m / 2.4 m に強めた版。
- 音に連動する SP マーカー（2D 後合成のみ。本番は s3）: `marker_overlay.py` に `--pulse s1`（リング半径 1.0〜1.6 倍）または `--pulse s3`（1.0〜1.35 倍 ＋ 強いアタックで
  細い波紋を 1 回）を付ける。中心点・十字・文字は動かず、大きさは画面の px で決まる。音量は最終音声の RMS、アタックはタイムライン CSV から取る。
- 全編の結合: 48.0 秒までの v04 と D2 の 969 枚をつなぎ、仕上げ・マーカー・輪郭線・黒フェード・音声を入れて ProRes 422 HQ（10 bit）で書き出す。
  `--marker none / m1 / s1 / s3` と `--tail-map-gain`（突破後の壁 Gain、既定 0.25）は、EXR を描き直さずに変えられる。既存の出力は上書きしない。

  ```bash
  uv run python houdini_scan/scripts/assemble_final.py --marker s3 --out houdini_scan/renders/v04_final/tf24_v04_final_s3.mov
  ```
- `camera_v04_launch_p1.json` / `_p2` / `_p3`（比較用の設計）: 同じ W1 俯瞰へ、タメ → 急加速 → 長い減速で抜ける版。天井（8.0 m）の通過を拍に合わせ、
  そこを最高速度にしている。分岐までは v04 と同じカメラなので EXR を流用できる。

  | 案 | 分岐 | 天井通過 | 最高速度 | ほぼ着地 / 静止 | 新規の枚数 |
  | --- | --- | --- | --- | --- | --- |
  | P1 | 48.0 秒 | 51.80 秒 | 11.8 m/s | 56.5 / 58.4 秒 | 969 |
  | P2 | 52.0 秒 | 53.67 秒 | 15.6 m/s | 56.9 / 57.9 秒 | 729 |
  | P3 | 48.0 秒 | 52.28 秒 | 9.4 m/s | 57.6 / 59.3 秒 | 969 |

  `look_keys` が天井のフェード、太さ、輪郭線、手前の壁の抑制（`wall_graze` = 真横から見た壁、`near_fade_m` = 近くの点と線）の時刻を決める。
  `render_wide.py --blur --tag blur` はカメラの動きだけにモーションブラー（180° シャッター）を付ける。粒子の動きには付かない。
- マーカー M1（2D）: 完成画に**加算**するグレーの PNG を書き出す。`--tf24` で TF24、`--hall` で八角形の輪郭線も描く。画面の端では自動で消える。

  ```bash
  uv run python houdini_scan/scripts/marker_overlay.py --view v04 --frames 301 919 2383 3391 --out houdini_scan/renders/marker_m1
  ```

- マーカー M2（Karma の別パス）: 音源をワイヤー箱で描く。箱の寸法（0.30×0.50×0.35 m）は**仮の値で、実測ではない**。

  ```bash
  hython houdini_scan/scripts/render_marker.py --camera houdini_scan/specs/camera_v04_one_take.json --frames 301 919 2383 3391
  ```

## 6. 補助演出: 全方向放射

粒子の 15 % は 65° の範囲ではなく全方向へ放射している。ホールの**空間輪郭を可視化するための補助演出**で、
**実測データには基づかない**。指向性のある流れより目立たないよう、暗くしてある。作品の説明では実測の可視化と区別する。

- 調整: `/obj/tf24/emit_spawn` の `omni_share`（割合、0 で無効）、`pop_tf24` 内 `flow_advect` の
  `omni_flow_gain`（流線 0.35）と `omni_wall_gain`（壁の点 0.6）。変えたらキャッシュを 4 つとも作り直す。
- 恒久的に変えるなら `scripts/build_houdini_scene.py` の `VEX_PARMS` を書き換える。

## 7. 制約

- **常駐地図の起点**: 地図は曲頭からではなく、書き出し範囲の 15 秒前（v03 は 6.5 秒前）から溜まり始める（`--preroll` で変えられる）。
- **音源の背後の壁**（−Z の「前」と「右前」）に付く点は、ほぼすべて補助演出の粒子による（6 章）。
- **層の重なり**: 1 回の描画で 3 層を詰めるため、手前の不透明な線の裏にある層は隠れる。完全に独立させるには層ごとに 3 回描く。
- 天井高 8.0 m と音源高 1.2 m は未実測。変えるときは `specs/hall_params.json` を直して作り直す。
- 粒子速度 6.5 m/s は見せるための時間スケールで、実際の音速ではない。反射時刻は実測値ではない。
- 描画されるのは流線・地図・ダッシュ線で、粒子そのものは点として描かない。
- 流線のモーションブラーは切ってある（軌跡がすでに動きを表すため）。
