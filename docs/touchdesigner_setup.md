# TouchDesigner 構築手順書 — 部屋ワイヤーフレーム × 白い流体パーティクル

TF24 パイプラインの出力を、**黒背景・白い微細粒子・建築ワイヤーフレーム** のルックで可視化する手順書。
粒子が **音源から放たれ、床・壁で反射し、TF24 を通過して空間に拡散していく** 様子を見せる。

| 入力ファイル | 仕様 |
|---|---|
| `data/raw/music/<name>.wav` | 畳み込み前の原音（スピーカーで鳴らす）。test_track: 44.1 kHz / 2ch / 11.613 s |
| `output/td_timeline/<name>_td_60fps.csv` | 畳み込み後の音から算出（粒子を動かす）。60 fps / 1行=1フレーム / 26列（test_track: 876 行 = 14.600 s） |

> **注意**: パラメータは **ラベル名** で示す。内部名・表示名はビルドで異なることがあるので、
> 見つからない場合はパラメータにマウスを乗せて確認すること。GLSL は TouchDesigner 2023 以降（Vulkan / GLSL 4.60）を想定。

---

## 最短セットアップ（自動構築スクリプト）

手作業なしでネットワーク一式を組み立てる手順。§0 以降は、生成される構成の **設計説明とリファレンス** として読む。

### 手順

1. 音源から「同期用 WAV ＋ TF24 CSV」のペアを作っておく（例: `uv run tf24-prepare-track data/raw/music/test_track.wav --out-name test_track`。詳細は次節）。
2. TouchDesigner を起動し、空のプロジェクトを **`<repo>/td/tf24_viewer.toe`** として保存する（*File > Save As*）。
   以降の相対パス（`scripts/…`, `shaders/…`, `../output/…`, `../data/…`）はこの `.toe` の場所が基準になる。
3. `/project1` に **Text DAT** を1つ置き、次のどちらかで `build_network.py` を読み込む。
   - Text DAT の **File** パラメータに `build_network.py` を指定する（推奨。修正が自動で反映される）
   - または `td/build_network.py` の中身を貼り付ける
4. Text DAT を右クリック → **Run Script**（または Text DAT を選択して `Ctrl/Cmd + R`）。
5. **Textport**（`Alt + T`）に構築レポートが出る。`issue` が 0 件なら完了。
   出力は `/project1/tf24/OUT`。タイムラインを再生すると音声と同期して動く。

`.toe` を `td/` 以外に保存した場合は、Textport で先に
`TF24_TD_DIR = '/absolute/path/to/repo/td'` を実行してから同じ Text DAT を Run Script する（パスは絶対パスで設定される）。

> TouchDesigner は「表示されているオペレータ」しかクックしない。フィードバックで状態を持つ粒子シミュレーションは、
> `OUT` を表示していないと止まってしまうため、`cook_driver` が毎フレーム出力を引いて進める。

Non-Commercial ライセンスでは Render TOP が最大 1280 × 1280 に制限される（`render` に警告が出るが動作はする。出力は 1280 × 720）。

`.toe`（と TouchDesigner が作る `tf24_viewer.1.toe` などの連番バックアップ）は `.gitignore` 済み。ネットワークは毎回スクリプトから再生成できる。

### 音源の差し替え（任意の WAV / MP3 → 音声＋CSV ペア）

TF24 の IR を畳み込んで CSV を作る処理（`tf24-td` と同じ）を、任意の音源ファイルに対して1コマンドで実行する。

```bash
uv run tf24-prepare-track ~/Music/new_track.mp3 --out-name new_track
```

`uv run python scripts/prepare_track.py <音源> --out-name <名前>` でも同じ処理を実行できる。

| 項目 | 内容 |
|---|---|
| 入力 | WAV / MP3 / FLAC / AIFF / OGG。48 kHz 以外は 48 kHz に変換する（ステレオはそのまま、モノラルは両チャンネルに複製） |
| `--out-name` | 出力名 `<name>`（英数字・`_`・`-`。省略時は入力ファイル名から作る） |
| **`Audiofile` に指定** | `data/raw/music/<name>.wav`（**畳み込み前の原音**。残響なしのクリアな音をスピーカーで鳴らす） |
| **`Csvfile` に指定** | `output/td_timeline/<name>_td_60fps.csv`（**畳み込み後**の音から算出。粒子を動かす） |
| 確認用 | `data/processed/<name>_stereo.wav`（ホール残響入りのステレオ）、`data/processed/<name>_24ch.wav` |

CSV の解析は常にモノラル化した原音に TF24 の IR を畳み込んで行う（原音のステレオ情報は CSV に影響しない）。
`data/raw/music/<name>.wav` に置いた原音をそのまま入力にした場合、ステレオならファイルを書き換えない
（44.1 kHz などのまま再生する。Audio File In CHOP がリサンプルする）。

実行後に、TouchDesigner へ入れる相対パスが表示される。

```
TouchDesigner (/project1/tf24):
  Audiofile = ../data/raw/music/new_track.wav   (dry source -> speakers)
  Csvfile   = ../output/td_timeline/new_track_td_60fps.csv   (convolved -> particles)
```

> **直接音の遅延補正**: TF24 の IR では直接音が約 20 ms（960 samples）遅れて届く。CSV 生成時にこの遅延を
> IR から自動検出し（全チャンネルのエネルギー和が最大の位置）、畳み込み後の信号の先頭をその分だけ削ってから解析する。
> そのため CSV のフレーム 0 は原音の時刻 0 に揃い、**`Avoffset = 0` のまま原音のアタックと粒子の発生が同じフレームになる**
> （実測: test_track はフレーム 37、forever_test はフレーム 9 の最初の強いアタックで `global_emission` が立ち上がる。補正前は 1 フレーム遅れていた）。
> 確認用の `data/processed/<name>_stereo.wav` / `_24ch.wav` も同じだけ削ってあり、原音と同じ時刻に揃っている。
>
> CSV は畳み込み後の長さ（原音＋IR 3 秒−20 ms）で作られるため、タイムラインは原音より約 3 秒長い。
> 原音が終わった後の約 3 秒は無音のまま、粒子だけがホールの残響に合わせて減衰していく。
> 遅延補正を入れる前に作った CSV は、`tf24-prepare-track` を再実行して作り直すこと。
> 輪郭がはっきり見えるのは、アタックが明確で 1k / 2k / 4k 帯域にエネルギーがある音源（打楽器、ピアノ、ギターのカッティングなど）。
> 低音だけのパッドや持続音は、方向も `emission` も変化が小さくなる。

### 音源・CSV の切り替え（`/project1/tf24` の Track ページ）

| パラメータ | 型 | 内容 |
|---|---|---|
| `Audiofile` | File | スピーカーで鳴らす音（既定は原音 `data/raw/music/<name>.wav`）。`audio_in`（Audio File In CHOP）が参照する |
| `Csvfile` | File | 粒子を動かすタイムライン CSV（畳み込み後の音から算出した `<name>_td_60fps.csv`）。`csv_table` が参照する |
| `Avoffset` | Int | 音ズレ補正（フレーム。正の値で粒子が早く反応する） |
| `Applytimeline` | Pulse | タイムライン範囲を CSV に合わせ直す（同じファイルを再生成したあとなど） |

- 右端のフォルダアイコンからファイルを選ぶと、`track_parexec` が **CSV を読み直し、タイムラインの終了フレーム（`end` / `rangeend`）を
  新しい CSV の行数に合わせる**。再生位置が新しい終了フレームより後ろなら 1 フレーム目に戻す。
- **`Audiofile` だけ選べば足りる**: `data/raw/music/<name>.wav` を選ぶと、同じ `<name>` の
  `output/td_timeline/<name>_td_60fps.csv` があれば `Csvfile` も自動で切り替わる。
  ホールの響きを聴き比べたいときは `data/processed/<name>_stereo.wav`（残響入り）を選んでもよい（同じ CSV に切り替わる）。
  対応する CSV がない場合や別の組み合わせにしたい場合は、`Csvfile` を手で指定する。
- CSV が見つからない・空のときは Textport に `[tf24] CSV not found or empty` と出る（タイムラインは 1 フレームになる）。
- 既定値は `test_track` のペア（`.toe` が `td/` 以外にある場合は絶対パス）。Run Script で作り直すと既定値に戻るので、
  常用する曲はスクリプトの `DEFAULT_TRACK` を変えるか、`.toe` を保存して使う。

### 再実行（冪等）

もう一度 Run Script すると `/project1/tf24` を **削除して作り直す**。手で変えたノードは消えるので、
恒久的な変更は `td/` のファイル（またはスクリプト内の既定値）に入れること。

### 外部ファイルとホットリロード

| TouchDesigner 側 | ファイル | 役割 |
|---|---|---|
| `sim_pixel`（Text DAT → GLSL TOP `sim`） | `td/shaders/sim_pixel.glsl` | 粒子シミュレーション（発生・カールノイズ・TF24 誘導・八角形の壁/床/天井での反射） |
| `points_vertex`（→ GLSL MAT `mat_points`） | `td/shaders/points_vertex.glsl` | 粒子を極小の点として描く |
| `streaks_vertex`（→ GLSL MAT `mat_streaks`） | `td/shaders/streaks_vertex.glsl` | 速度方向の風の筋を描く |
| `particle_pixel`（→ 両 GLSL MAT） | `td/shaders/particle_pixel.glsl` | 加算合成用の色出力 |
| `hall_sop_py`（→ Script SOP） | `td/scripts/hall_sop.py` | 八角形ホールの床・天井の輪郭と縦の稜線 |
| `floor_grid_sop_py`（→ Script SOP） | `td/scripts/floor_grid_sop.py` | 八角形に収めた 1 m 床グリッド |
| `markers_sop_py`（→ Script SOP ×2） | `td/scripts/markers_sop.py` | 音源・TF24 のマーカー、実測ベクトルの針、直接音・床反射の経路 |
| `timeline_sync`（Text DAT モジュール） | `td/scripts/timeline_sync.py` | タイムラインを 60 fps・CSV 行数に合わせる。音声ファイル名から対応する CSV を探す |
| `scene_parexec`（Parameter Execute DAT） | `td/scripts/scene_parexec.py` | `scene` の `Resetsim` パルスへの反応 |
| `track_parexec`（Parameter Execute DAT） | `td/scripts/track_parexec.py` | `Audiofile` / `Csvfile` の変更・`Applytimeline` で CSV を読み直し、タイムライン範囲を更新 |
| `cook_driver`（Execute DAT） | `td/scripts/cook_driver.py` | 毎フレーム `OUT` と `sel_vel` をクックし、画面に表示していなくてもシミュレーションを進める。`manual_view` のドラッグを手動カメラへ渡す |
| `manual_nav`（Text DAT モジュール） | `td/scripts/manual_nav.py` | 手動カメラのマウス操作（回転・パン・ズーム） |
| — | `td/build_network.py` | ネットワーク全体の生成 |

各 DAT は **File = 相対パス**、**Sync to File = On** で読み込むので、エディタ（や Claude Code）でファイルを保存すると
TouchDesigner 側に即座に反映される（GLSL は再コンパイル、Script SOP は再クック）。
構築スクリプトは実行前後でこれらのファイルの内容を比較し、万一 TouchDesigner 側から書き換わっていたら元に戻す。
CSV を読む `csv_table` も Sync to File が On なので、パイプラインを再実行すると自動で読み直される（TD 上で表を編集しないこと）。
同じ名前で作り直して行数が変わったときは `Applytimeline` を押す。

### カメラ（`/project1/tf24` の Camera ページ）

`Cammode` = **Orbit**（既定。TF24 を中心に自動周回）/ **Manual**（`manual_view` をマウスでドラッグ）/ **Preset**（`scene` の `Camera`）。
周回は `Orbitspeed`（deg/s）・`Orbitradius` / `Orbitbreath`（距離とその呼吸）・`Orbitheight` / `Orbitbob` / `Orbitperiod`（高さとそのゆっくりした上下）・`Orbitease`（斜め 45° での滞在）・`Orbitdrift`（浮遊ドリフト）・`Orbitlead` / `Orbitaim`（注視点）・`Orbitclock`（タイムライン / 実時間）・`Camfov`（画角）で調整する。詳細は §5-6。

ホールの外と中は `Viewmode` = **exterior**（既定。上の `Cammode` のカメラをそのまま使う）/ **interior**（ホール内部）/ **auto**（曲の途中でホールへ入って出る）で切り替える。
内側の構図は `Interiorpose`（`tf24` / `corner` / `drift`）と `Interiorfov`、見た目は Interior ページ。詳細は §5-7。

### 見た目・HUD（`/project1/tf24` の Look / HUD ページ）

`Fog`（距離フォグ）、`Hallbase` / `Gridbase`（ホールの線と床グリッドの基本の明るさ）、`Wallglow` / `Wallhold`（壁反射の浮かび上がり）、`Grazefade`（床・天井を真横から見たときのストロークの抑制）、`Markers`（音源・TF24・照準ライン）、`Sourceglow` / `Markeroutline`（音源マーカーだけの強調と暗い縁取り）、`Hud` / `Hudbright` / `Hudsize`（四隅のデータ表示）。詳細は §5-3b。

### `scene` コンポーネントで操作するもの

| ページ | パラメータ |
|---|---|
| Hall | `Hallcx`, `Hallcz`, `Hallr`, `Halla`, `Ceiling`, `Src`, `Mic` |
| Motion / Field / Spawn | 速度・抵抗・反発・拡散 / カール・TF24 誘導 / 発生率・コーン角・筋の長さ、`Resetsim` |
| Look | `Camera`（Overview / Section / Plan。`Cammode = Preset` のときに使う） |
| Dynamics | メリハリ（無音で暗く、音で光る）: `Lifescale`, `Levelfloor`, `Levelgamma`, `Flashgain`, `Kickspeed`, `Kicklag`, `Flashage`, `Loudrise`, `Loudfall`, `Traildecay`, `Loudweight`, `Loudrange`、冒頭の持ち上げ `Openfloor`, `Opengain`, `Openhold`, `Openfade`、壁の最低輝度 `Wallfloor`（§6-2） |

### macOS（Apple Silicon / Metal）について

- シェーダーには `#version` を書かない（TouchDesigner が付加する）。出力は `TDOutputSwizzle()`、
  色バッファは `layout(location = 0) out vec4 fragColor[TD_NUM_COLOR_BUFFERS]` の TouchDesigner 規約に従う。
- ベクトルの動的インデックスや配列定数を避け、分岐で値を選ぶ書き方にしている（MoltenVK での変換を安全にするため）。
- コンピュートシェーダーは使っていない（GLSL TOP のピクセルシェーダーで状態を更新する）。

### 構築スクリプトの限界

TouchDesigner のビルドによってオペレータ型名・パラメータ名・メニュー値が異なるため、
スクリプトは候補を順に試し、設定できなかった項目を **エラーで止めずに** レポート（Textport と `/project1/tf24/build_report`）に列挙する。
レポートに出た項目は、§0 以降の説明を見て手で補うこと。

---

## 0. 設計方針 — なぜ particlesGPU をやめるか

### 0-1. 旧構成が「上端で燃える塊」になった原因

| 症状 | 原因 |
|---|---|
| 塊に潰れる | 粒子サイズ・発生数が過大。さらに **全粒子に同じ外力ベクトル** が掛かるため、全員が同じ方向へ一斉に流れる |
| 上端で見切れる | test_track の平均伝搬方向は TD 座標で `(0.02, 0.30, 0.93)`（カメラ側＋やや上）。一様な外力で原点から押し出すと、**カメラに向かって上へ** 飛び出して画面外に抜ける |
| 白く飽和 | `Feedback TOP` を **加算** で重ねていたため、残像が毎フレーム積み上がって 1.0 に張り付く |
| 反射が見えない | `particlesGPU` には部屋（八角形ホール）の壁で跳ね返す仕組みがなく、外力は空間的に一様なので、床・壁・天井という **場所の構造** が表現できない |

### 0-2. 採用する構成: GLSL TOP による自前 GPU パーティクル ＋ インスタンシング

| 要件 | particlesGPU | 自前 GLSL（採用） |
|---|---|---|
| 部屋の境界で鏡面反射＋拡散 | × | ◎ シェーダーで壁ごとに反射・反発係数・拡散を制御 |
| 音源位置から放射（指向性コーン） | △ | ◎ |
| TF24 の位置で「実測ベクトルに沿って流れを曲げる」 | × | ◎ マイク周辺だけ局所的に誘導 |
| カールノイズによる流体的な揺らぎ | ○ | ◎ 帯域ごとの `curl_strength` で振幅を変える |
| 年齢・速度に応じたアルファ減衰 | △ | ◎ 色バッファに直接書き出す |
| 反射の瞬間の発光 | × | ◎ 反射フラグを持たせて一瞬明るくする |
| 3帯域を1システムで管理 | 3系統必要 | ◎ 粒子 ID で帯域を割り当てる |

**シミュレーションの仕組み**: 粒子の状態（位置・速度）を 32-bit float テクスチャに保持し、
`GLSL TOP` で1フレーム進め、`Feedback TOP` で次のフレームに戻す（ピンポン）。
描画は `Geometry COMP` のインスタンシングで、テクスチャの各画素を1粒子として描く。

### 0-3. 時間スケールについて（アートとしての割り切り）

実際の音速は 343 m/s で、部屋を約 20 ms（≒1フレーム）で横切る。これをそのまま描くと何も見えないため、
粒子の速度は **約 6.5 m/s（実時間の約 1/50 のスローモーション）** にしている。
そのため、**反射の経路（どこで跳ね返るか）は幾何学的に正しいが、到達時刻は音とは一致しない**。
音との同期は「ビートで放出される瞬間（`emission`）」と「乱流の強さ（`curl_strength`）」で取る。

---

## 1. シーン座標と部屋メタデータ

### 1-1. 座標系

TF24 → TouchDesigner の変換（符号反転なし・軸の入れ替えのみ）:

```
X_td =  y_right   (= dir_y_b)     右
Y_td =  z_up      (= dir_z_b)     上
Z_td = -x_front   (= -dir_x_b)    TF24 の「前」= TD の −Z（画面奥）
```

シーン全体は **床を Y=0**、**TF24 を X=0, Z=0** に置く（単位: m）。音源は TF24 の前方なので Z < 0 側にある。

### 1-2. 測定空間: 多次元ホール（八角形）

測定概要図（図 C.1）と IR の解析から決めた値。

```
            前壁（直線部）
         ┌────────────┐            図の y 軸（前方）= TD の −Z
       ／   Speaker ◇    ＼        図の x 軸（右）  = TD の +X
     ／       │ 8.0 m      ＼
    │         │             │      ・音源 → 前壁: 4.0 m
    │       Mic ○   ┊center │      ・音源 → TF24: 8.0 m
    │                ┊      │      ・測定軸はホール中心線から 0.5 m 左
     ＼                    ／      ・TF24 はホール中心（前後方向）
       ＼                ／
         └────────────┘
```

| 項目 | TD 座標の値 | 根拠 |
|---|---|---|
| TF24 `Mic` | `(0, 1.2, 0)` | 図＋**TF24 の高さ 1.2 m** |
| 音源 `Src` | `(0, 1.2, −8.0)` | 図（8.0 m）。**音源の高さは未確認のため TF24 と同じ 1.2 m と仮定** |
| ホール中心（XZ） | `(0.5, 0)` | 測定軸が中心線から 0.5 m 左 → 中心は TF24 の 0.5 m 右。前壁 Z = −12 なので前後方向の中心は TF24 位置 |
| 外接正方形の半幅 `R` | `11.5`（幅 23 m） | 図の比率では約 24 m。IR の反射時刻（前方左の斜め壁 +19.5 ms、左壁 +44.4 ms）が **幅 23 m で最もよく一致** するため 11.5 を採用 |
| 直線部の半長 `a` | `2.59`（直線部 5.2 m） | 図の比率（直線部 ÷ 外接幅 ≈ 0.225） |
| 斜め壁までの距離 | `(R + a) / √2 = 9.96` | 八角形の幾何 |
| 天井高 `H` | `8.0` | **未確認（仮）** |

IR の到来方向との整合（音源高 1.2 m の仮定で一次反射を予測）:

| 反射面 | 予測: 遅れ / 到来方位 | IR 実測: 遅れ / 到来方位 |
|---|---|---|
| 床 | +1.0 ms / 前方・仰角 −17° | 直接音と重なり、直接音の仰角が −14° に引っ張られている |
| 前方左の斜め壁 | +19.5 ms / 336° | +19.5 ms / 338° |
| 前壁・前方右 | +21〜24 ms / 0〜25° | +21.7 ms / 13° |
| 左壁・左後方 | +45〜51 ms / 237〜289° | +44.4 ms / 249°、+47.9 ms / 228° |

> 方位は TF24 の規約（上から見て時計回り、0°=前、270°=左）。
> 天井高と音源の高さが分かれば `scene` の値を置き換えること（天井反射は仰角 50〜65° 方向から届くはず）。

### 1-3. `scene` Base COMP にカスタムパラメータとして持たせる

`/project1/scene`（Base COMP）を作り、**Customize Component** で以下を追加する。以降すべての式はここを参照する。

| ページ | 名前（ラベル） | 型 | 既定値 |
|---|---|---|---|
| Hall | `Hallcx` | Float | `0.5`（ホール中心 X） |
| Hall | `Hallcz` | Float | `0.0`（ホール中心 Z） |
| Hall | `Hallr` | Float | `11.5`（外接正方形の半幅） |
| Hall | `Halla` | Float | `2.59`（直線部の半長） |
| Hall | `Ceiling` | Float | `8.0`（天井高・要確認） |
| Hall | `Src` | XYZ | `0, 1.2, -8` |
| Hall | `Mic` | XYZ | `0, 1.2, 0` |
| Motion | `Speed` | Float | `6.5`（m/s） |
| Motion | `Drag` | Float | `0.5`（1/s。粒子が減速して消え、ホールに溜まらない） |
| Motion | `Restitution` | Float | `0.75`（反発係数） |
| Motion | `Diffuse` | Float | `0.35`（反射時の拡散 0〜1） |
| Field | `Curlamp` | Float | `2.5` |
| Field | `Curlfreq` | Float | `0.35`（1/m） |
| Field | `Steerradius` | Float | `1.2`（m） |
| Field | `Steer` | Float | `1.0` |
| Spawn | `Spawnrate` | Float | `0.3`（1/s。0.8 で約 50%、3 で約 80% の粒子が常時生存し白飛びする） |
| Spawn | `Cone` | Float | `65`（度） |
| Spawn | `Srcradius` | Float | `0.15`（m） |
| Spawn | `Prewarm` | Float | `1.0`（0〜1。タイムライン 1 フレーム目の暖機。下記） |
| Spawn | `Streak` | Float | `0.04`（s） |

XYZ 型は内部名が `Srcx`, `Srcy`, `Srcz` のように展開される。
音源・CSV・`Avoffset` は `scene` ではなく `/project1/tf24` の Track ページにある（最短セットアップの「音源・CSV の切り替え」参照）。

---

## 2. 音声・CSV の完全同期（変更なし）

マスタークロックは **タイムライン1本**。音声もCSVもタイムラインのフレーム番号から位置を決める。

```
[Audio File In CHOP: audio_in] ──► [Audio Device Out CHOP]

[Table DAT: csv_table] ──► [DAT to CHOP: csv_chop] ──┐ input 2
[Constant CHOP: frame_index] ──────────► input 1 ─► [Lookup CHOP] ──► [Null CHOP: CSV]
```

| 対象 | 設定 |
|---|---|
| タイムライン | FPS `60` / Start `1` / End = CSV 行数（test_track: `876`。`Csvfile` を変えると自動更新）/ **Real Time On** |
| Audio File In CHOP | File = `parent().par.Audiofile`（既定は原音 `../data/raw/music/test_track.wav`）、Play Mode = **Locked to Timeline** |
| Table DAT | File = `parent().par.Csvfile`（既定 `../output/td_timeline/test_track_td_60fps.csv`） |
| DAT to CHOP | Output = **Channel per Column** / First Row is = **Names** / First Column is = **Values** |
| Constant CHOP `frame_index` | `index` = `me.time.frame - 1 + parent().par.Avoffset` |
| Lookup CHOP | Index Range = `0` 〜 `op('csv_chop').numSamples - 1` |

確認: `op('CSV')['frame']` が常に `me.time.frame - 1` と一致すること。音が映像より遅れて聞こえる場合は `Avoffset` を `-1`〜`-3` にする。
（パスは `.toe` を `td/` に保存した場合の相対パス。同じファイルを再生成した後は `/project1/tf24` の `Applytimeline` を押す。）

---

## 3. 制御 CHOP — 帯域ごとの値を TD 座標に変換

**Constant CHOP `ctrl`** → **Null CHOP `CTRL`**。`b` ∈ {`1k`, `2k`, `4k`} の3帯域ぶん、計 18 チャンネル。

| Name | Value（Python 式、1k の例） |
|---|---|
| `dir1k_x` | `op('CSV')['dir_y_1k']` |
| `dir1k_y` | `op('CSV')['dir_z_1k']` |
| `dir1k_z` | `-op('CSV')['dir_x_1k']` |
| `emit1k` | `op('CSV')['emission_1k']` |
| `mag1k` | `op('CSV')['magnitude_visual_1k']` |
| `curl1k` | `op('CSV')['curl_strength_1k']` |

2k・4k も同様に `dir2k_x` … `curl4k` を作る。**Lag / Filter は入れない**（`emission` はビートの鋭さが命）。

---

## 4. GPU パーティクルシミュレーション

### 4-1. ネットワーク

```
[Constant TOP: pos_init] ─► [Feedback TOP: fb_pos  (Target TOP = sel_pos)] ─► input 0 ┐
[Constant TOP: vel_init] ─► [Feedback TOP: fb_vel  (Target TOP = sel_vel)] ─► input 1 ┤
[Constant TOP: hit_init] ─► [Feedback TOP: fb_hit  (Target TOP = sel_hit)] ─► input 2 ┤
                                                                                      ▼
                                                             [GLSL TOP: sim]（Color Buffers = 5）
                                                                   │
              ┌────────────────────┬────────────────────┬──────────┴─────────┬────────────────────┐
              ▼                    ▼                    ▼                    ▼                    ▼
   [Render Select TOP:    [Render Select TOP:   [Render Select TOP:   [Render Select TOP:   [Render Select TOP:
      sel_pos  (0)]          sel_vel (1)]          sel_col (2)]          sel_streak (3)]       sel_hit (4)]
```

| オペレータ | 設定 |
|---|---|
| `pos_init` | Constant TOP、解像度 **512 × 256**（= 131,072 粒子）、Pixel Format **32-bit float (RGBA)**、RGBA = `(0, 0, 0, 0)`（w = 0 は「未使用（死んだ）粒子」。生存中は w = 1 + 年齢） |
| `vel_init` / `hit_init` | 同じ解像度・フォーマット、RGBA = `(0, 0, 0, 0)`（`hit` の xyz = 最後の反射点、w = 反射エネルギー） |
| `fb_pos` / `fb_vel` / `fb_hit` | Target TOP = `sel_pos` / `sel_vel` / `sel_hit`。リセットしたいときは **Reset** をパルス |
| `sim` | GLSL TOP。Output Resolution = Use Input、Pixel Format = **32-bit float (RGBA)**、**# of Color Buffers = 5**、Pixel Shader = `sim_pixel` Text DAT（`td/shaders/sim_pixel.glsl`） |
| `sel_*` | Render Select TOP。TOP = `sim`、Color Buffer Index = `0` / `1` / `2` / `3` / `4` |

GPU が厳しい場合は解像度を **512 × 128**（65,536 粒子）に下げる（シェーダーの変更は不要）。

### 4-2. Uniform（GLSL TOP の Vectors ページ）

| Uniform Name | 値（x, y, z, w） |
|---|---|
| `uTime` | `absTime.seconds` |
| `uDt` | `1/60` |
| `uFrame` | `absTime.frame`（タイムライン停止中も乱数を変えるため） |
| `uSrc` | `op('scene').par.Srcx`, `…Srcy`, `…Srcz` |
| `uMic` | `op('scene').par.Micx`, `…Micy`, `…Micz` |
| `uHall` | `op('scene').par.Hallcx`, `op('scene').par.Hallcz`, `op('scene').par.Hallr`, `(op('scene').par.Hallr + op('scene').par.Halla) / 2**0.5` |
| `uCeil` | `op('scene').par.Ceiling` |
| `uEmit` | `op('CTRL')['emit1k']`, `op('CTRL')['emit2k']`, `op('CTRL')['emit4k']` |
| `uMag` | `op('CTRL')['mag1k']`, `…mag2k`, `…mag4k` |
| `uCurl` | `op('CTRL')['curl1k']`, `…curl2k`, `…curl4k` |
| `uDir1k` | `op('CTRL')['dir1k_x']`, `…dir1k_y`, `…dir1k_z` |
| `uDir2k` | `op('CTRL')['dir2k_x']`, `…dir2k_y`, `…dir2k_z` |
| `uDir4k` | `op('CTRL')['dir4k_x']`, `…dir4k_y`, `…dir4k_z` |
| `uMotion` | `scene.par.Speed`, `Drag`, `Restitution`, `Diffuse` |
| `uField` | `scene.par.Curlamp`, `Curlfreq`, `Steerradius`, `Steer` |
| `uSpawn` | `scene.par.Spawnrate`, `Cone`, `Srcradius`, `Streak` |
| `uDyn` | `scene.par.Lifescale`, `Levelfloor`, `Levelgamma`, `Flashgain` |
| `uKick` | `op('KICK')['kick1k']`, `…kick2k`, `…kick4k`, `scene.par.Kickspeed` |
| `uLoud` | `op('LOUD')['loud']`, `scene.par.Loudweight` |
| `uFlash` | `scene.par.Flashage` |
| `uWarm` | `scene.par.Prewarm`（タイムライン 1 フレーム目だけ。他は 0）, 曲全体の `emission_1k` / `2k` / `4k` の平均（同じく 1 フレーム目だけ評価） |

**再生開始の暖機（`Prewarm`）**: シミュレーションは再生開始やループで初期化されず、曲末尾の無音で粒子が死に切ったまま
次の再生が始まるため、冒頭 2〜3 秒が真っ黒になっていた（CSV の最初の行は平滑化が 0 から始まるので emission も ≈ 0）。
タイムライン 1 フレーム目に、死んでいる粒子を **定常状態の割合**（生成率 q = 曲平均 emission × `Spawnrate`、寿命 L として q L / (1 + q L)）で
生き返らせ、年齢を寿命内に一様に散らし、抵抗つきの直進（曲線ノイズなし）でその年齢ぶん進めた位置・速度から始める（壁を越えた分は反射で戻る）。
これで再生直後から音源まわりの粒子の雲とホールが見え、ループの継ぎ目も暗転しない。

（`scene.par.X` は `op('scene').par.X` の略記。実際には `op('scene').par.Speed` のように書く。）

### 4-3. シェーダー（`td/shaders/sim_pixel.glsl`）

シェーダー本体は **`td/shaders/sim_pixel.glsl`** にある（このファイルが正。手順書にはコードを複製しない）。構成は次のとおり。

| ブロック | 内容 |
|---|---|
| 状態の読み出し | `texelFetch(sTD2DInputs[0/1], px, 0)` で前フレームの位置・速度を読む。粒子 ID = 画素番号。ID で帯域を割り当てる（1k 25% / 2k 50% / 4k 25%） |
| 発生 | 死んだ粒子（`pos.w = 0`）を確率 `emission × Spawnrate × dt` で音源から放射コーン内に再発生 |
| 運動 | カールノイズ（`TDSimplexNoise` のポテンシャルの回転）、TF24 近傍での実測方向への誘導、抵抗、積分 |
| 反射 | 八角形の 8 枚の壁（`uHall`）・床（Y=0）・天井（`uCeil`）で鏡面反射＋拡散、反射フラッシュ |
| 出力 | `fragColor[0]` 位置（w = 1 + 年齢）、`[1]` 速度（w = フラッシュ）、`[2]` 色（a = アルファ）、`[3]` 筋（xyz = 方向, w = 長さ） |

ポイント:

- **発生**: 未使用の粒子は、毎フレーム `emission × Spawnrate × dt` の確率で音源から再発生する。拍の瞬間に一斉に放出され、**波面の殻** になって部屋に広がる。
- **反射**: 八角形の 8 枚の壁・床・天井を半空間の集合として扱う。越えた粒子は鏡像位置に戻し、法線方向の速度を反転して反発係数を掛ける（接線方向は保存）。`Diffuse` で散乱させ、その瞬間の `flash` で **反射点が一瞬光る**。
- **TF24 での誘導**: TF24 から `Steerradius` 以内を通過する粒子は、実測の伝搬方向（`dir_*`、誇張・補間済み）へ向きを曲げられる。測定点で流れが変わる様子が見える。
- **カール**: 振幅は `Curlamp × (0.15 + curl_strength)`。ビートの合間の残響で渦が強くなる。

> **事前検証**: 同じアルゴリズム（八角形ホール・上記の既定値）を numpy に移植して test_track で実行し、
> 「拍ごとの波面」「床反射の帯」「斜め壁・側壁での反射」が見え、音源付近が白飛びしないことを確認済み
> （`output/reports/td_look_preview.png`。TouchDesigner 上での見え方は MSAA・粒子サイズで変わる）。

---

## 5. レンダリング

### 5-1. ネットワーク

```
[Geometry COMP: geo_room]     Script SOP（hall_sop.py: 八角柱の稜線）          + GLSL MAT lines（α = Hallbase 0.10）
[Geometry COMP: geo_floor]    Script SOP（floor_grid_sop.py: 1 m グリッド）     + GLSL MAT lines（α = Gridbase 0.06）
[Geometry COMP: geo_paths]    Script SOP（markers_sop.py: 直接音・床反射経路）  + GLSL MAT lines（α = 0.042 固定）
[Geometry COMP: geo_src]      Script SOP（markers_sop.py: 音源の十字＋2 リング） + GLSL MAT lines（α = Markers × Sourceglow × 脈動）
[Geometry COMP: geo_tf24]     Script SOP（markers_sop.py: TF24 の極小十字＋輪） + GLSL MAT lines（直接音の到達で鋭く光る）
[Geometry COMP: geo_reticle]  Script SOP（markers_sop.py: 照準ライン）          + GLSL MAT lines（α = Markers × (0.2 + 0.5 × 最大レベル)）
[Geometry COMP: geo_points]   Sphere SOP（半径 0.008）を sel_pos でインスタンス + GLSL MAT（points_vertex / particle_pixel）
[Geometry COMP: geo_streaks]  Line SOP（0,0,0 → 0,0,−1）を sel_pos でインスタンス + GLSL MAT（streaks_vertex / particle_pixel）
[Geometry COMP: geo_hits]     Line SOP（3 点、−0.5 → 0.5）を sel_hit（最後の反射点）でインスタンス + GLSL MAT（hits_vertex）→ 専用の Render TOP: render_hits
[Camera COMP: cam_orbit / cam_manual / cam] + [Null COMP: orbit_pivot / orbit_target / target]（§5-6）
                    ▼
[Render TOP: render]  1920×1080, Antialias 8x, Pixel Format 16-bit float, 背景 黒(α=1)
```

### 5-2. ホール（建築ワイヤーフレーム）

八角形は標準の SOP では作りにくいので、`Script SOP` で `scene` の値から線を生成する（`td/scripts/hall_sop.py`, `floor_grid_sop.py`）。
すべて **開いたポリライン** で出力するので、面ではなく線として描かれる（共通の `lines_vertex.glsl` で距離フォグをかける）。
寸法を変えるとホールの形・床グリッド・シェーダーの反射面がすべて連動する。

床グリッドは、ホール中心からの局所座標 `(u, w)` で八角形の内側（`|u| ≤ R`, `|w| ≤ R`, `|u| + |w| ≤ R + a`）だけに 1 m 間隔で引く。

### 5-3. マーカー（音源・TF24・照準ライン・経路）

`td/scripts/markers_sop.py` を複数の Script SOP で共有し、SOP 名で描く内容を切り替える。説明的にならないよう、すべて極細・極小。

| 要素 | 描き方 |
|---|---|
| 音源（geo_src） | 3 軸の極小十字（±6 cm）＋水平の極細リング（半径 0.22 m）＋ TF24 の方を向いた小リング（半径 0.13 m、音源から 0.10 m 前。放射の向きを示す）。**原音が鳴っている間・アタックの瞬間にほのかに脈動**: `Markers × Sourceglow × (0.2 + 0.8 × max(loud², max(kick)²))`。無音では 0.2 倍まで沈み、暗闇に馴染む |
| TF24（geo_tf24） | 極小十字＋水平の小さな輪。**直接音が届いた瞬間（アタックの kick）に鋭く光る**: `Markers × (0.3 + 0.7 × max(kick)²)`（2 乗で短く鋭い光り方） |
| 照準ライン（geo_reticle） | TF24 から、今いちばん強い帯域（`magnitude_visual` 最大）の伝搬方向へ伸びる極細線。長さ `0.8 + 2.4 × レベル` m、先端に小さな直交ティック |
| 直接音の経路（geo_paths） | `Src` → `Mic`（α 0.042 固定、ほぼ見えない） |
| 床反射の経路（geo_paths） | `Src` → `Q` → `Mic` |

床反射点 `Q` は、音源を床で鏡映した点 `S' = (Sx, −Sy, Sz)` と `Mic` を結ぶ線が Y=0 と交わる点:

```
t = Sy / (Sy + My)
Q = (Sx + (Mx − Sx)·t, 0, Sz + (Mz − Sz)·t)
```

現在の値（音源・TF24 とも高さ 1.2 m）では `t = 0.5`、`Q = (0, 0, −4.0)`（音源と TF24 のちょうど中間の床）。音源の高さを変えると自動で移動する。

### 5-3b. 距離フォグ・壁反射の浮かび上がり・データ HUD（`/project1/tf24` の Look / HUD ページ）

**距離フォグ**: 全 GLSL MAT の頂点シェーダーにある `fogFactor()` が、カメラから要素までの距離 `d` と、カメラから TF24 までの距離 `dc` を比べる。
`t = (d − dc) / Hallr`（ホールの手前側 −1 〜 奥側 +1）として、明るさ・α に `1 − Fog × smoothstep(−0.6, 1, t)` を掛ける。
ぼかしではなく **明るさの差** で前後を見せるので、輪郭は甘くならない。カメラとの相対距離で決まるので、周回・手動・プリセットのどのカメラでも同じ効き方になる。

**高さフォグ**: さらに高さ `y` で `1 − Heightfog × (1 − smoothstep(0, Heightfogh, y))` を掛ける（床に近いほど暗い）。
距離フォグは真上から見るとほとんど差が出ない（どこもカメラから同じくらいの距離）が、高さフォグは見下ろしの視点でも
床 → 音源の高さ → 天井の上下の立体感を出す。既定（0.35 / 3 m）では床が 65 %、音源・TF24 の高さ（1.2 m）が約 77 %、3 m 以上は 100 %。

**壁反射で浮かび上がるホール**: ホールの線は `Hallbase`（既定 0.10）でごく薄い。代わりに、シミュレーションの 5 枚目のカラーバッファ
（`sel_hit`: xyz = 最後に壁・床・天井で反射した位置、w = 反射エネルギー）を `geo_hits` で **反射面に沿った短い線（ストローク）** として描く。

- `hits_vertex.glsl` の `surfaceTangent()` が反射点にいちばん近い面（床・天井・8 枚の壁）を判定する
  （壁の向きと順番はシミュレーションの `wallNormal()` と同じ）。
- 壁: 壁に沿った水平のストローク（八角形の輪郭をなぞる）。床・天井: ホール中心まわりの円周方向（床に広がる波紋）。
- 長さは `Wallstroke × (0.4 + 0.6 × エネルギー)`。中央が明るく両端が透明。床・天井は `Floorglow`（0.3）倍に抑え、輪郭は壁が担う。
- 反射エネルギーは帯域レベルと原音の音量に比例し、`Wallhold` 秒で減衰する。

- 床・天井を真横に近い角度から見ると（低い視点）、ストロークが 1 本の線に重なって光の帯になる。視線と面の法線のなす角の |cos| が
  `Grazefade`（0.35）を下回ると床・天井のストロークを弱める（壁はそのまま: 壁を真横から見た線は八角形の輪郭そのもの）。

**残光はワールド空間で持つ**: 長い残光（`Wallhold` 1.2 s）はシミュレーションの反射エネルギーの減衰で表現し、ストロークは壁の上に留まる。
画面空間のフィードバック（`Wallafterglow`）は 0.5 / フレームと短くした。以前の 0.94 ではカメラが周回する間に各ストロークが画面上で
引きずられ、線ではなくぼやけた楕円になっていた。ストロークは別の `render_hits` で描き、**ブルームの後** に足すので細い線のまま:

```
[render_hits] ─► [Composite: hits_max (Maximum)] ─► [Null: hits_trail] ─┐
                  ▲ [Level: hits_decay (Wallafterglow)] ◄─ [Feedback: fb_hits] ◄┘
[trail] ─► bloom ─► [Composite: bloom_plus_hits (Add, + hits_trail)] ─► grade
  ─► [音源マーカー: render_marks] ─► HUD ─► OUT
```

**音源マーカーの暗い縁取り**: 音源マーカー（`geo_src`）だけは別の `render_marks` で描き、grade の後で
`画像 − Markeroutline × 6 × blur(マーカー, 3 px) + マーカー` として重ねる（引き算は 8-bit で 0 に止める）。
束の明るい芯の中でも、マーカーのまわりが細く暗く抜けて位置が読める。

音が鳴っている間は反射している壁面の輪郭だけが浮かび上がり、音が止むとゆっくり暗闇に消える。

**マイクロ・データ HUD**: `grade` の後（残像の後）に Text TOP を 4 つ重ねる。`cook_driver` が毎フレーム `td/scripts/hud.py` を呼んで文字を更新する。

| 位置 | 内容 |
|---|---|
| 左上 | `TF24 / C-C INTENSITY` とトラック名 |
| 右上 | 再生時刻 `T 0012345.0 MS`（画面に出ている CSV 行の時刻）とフレーム番号 / 終了フレーム |
| 左下 | 最も強い帯域のインテンシティ方位角・仰角（TF24 の規約: 方位角は前 0°・右 90° の時計回り、仰角は上が +）、帯域とレベル |
| 右下 | 生きている粒子の数（`sel_pos` の α > 0.5 の画素数。6 フレームごとに更新） |

| パラメータ | 既定値 | 働き |
|---|---|---|
| `Fog` | `0.85` | 距離フォグの強さ。ホールの奥側の要素が `1 − 0.85 = 15 %` まで暗くなる |
| `Hallbase` | `0.10` | ホールの線の基本の明るさ（旧 0.07。空間の基準線として、ミニマルさを崩さない範囲でわずかに見やすく） |
| `Gridbase` | `0.06` | 1 m 床グリッドの明るさ（旧 `Hallbase × 0.5` = 0.035）。低い視点で床面の傾きと奥行きが一目で分かる |
| `Flowgain` | `2.3` | **空間を流れる粒子（点・ストリーク）だけ** の明るさの倍率（`Loudrise` を 0.15 s にして暗くなった分を補う）。`points_vertex` / `streaks_vertex` の α に掛ける（`uFlow`）。壁のストロークには効かない |
| `Wallglow` | `0.6` | 壁のストロークの明るさ |
| `Wallhold` | `1.2` | 反射エネルギーが消えるまでの時間 [s]。ストロークの残光の本体（ワールド空間なので壁の上に留まる） |
| `Wallstroke` | `0.6` | ストロークの長さ [m]（反射エネルギーが最大のとき） |
| `Floorglow` | `0.3` | 床・天井のストロークの明るさ（壁 = 1 に対する倍率） |
| `Wallafterglow` | `0.5` | ストロークの画面空間の残光（1 フレームあたりの残り率）。大きくするとカメラの動きでストロークがにじむ |
| `Grazefade` | `0.35` | 床・天井のストロークを弱め始める角度（視線と面の法線の \|cos\|）。低い視点で天井の縁が光の帯になるのを防ぐ |
| `Markeroutline` | `0.8` | 音源マーカーまわりの暗い縁取りの強さ（0 で無し） |
| `Heightfog` | `0.35` | 高さフォグの強さ（床での暗さ） |
| `Heightfogh` | `3.0` | 高さフォグがなくなる高さ [m] |
| `Markers` | `0.6` | 音源・TF24 マーカーと照準ラインの明るさ |
| `Sourceglow` | `1.0` | 音源マーカーだけの明るさ・強調度（TF24・ホールのバランスは変えない）。初見の鑑賞者向けに強めるなら 1.5、目立たせたくなければ 0.5 |
| `Hud` / `Hudbright` / `Hudsize` | On / `0.2` / `11` | HUD の表示・明るさ・文字サイズ（px）。フォントは Menlo（等幅） |

### 5-4. 粒子（点）— GLSL MAT

| 項目 | 値 |
|---|---|
| SOP | `Sphere SOP` 半径 **0.008**、Rows 3 / Cols 4。**大きさは SOP の半径で決める**（Geometry COMP の Scale はインスタンス位置まで縮めてしまうため使わない） |
| Instancing | On、Instance OP = `sel_pos`、Translate X / Y / Z = `r` / `g` / `b`（1 画素 = 1 粒子） |
| Material | GLSL MAT `mat_points`: Vertex = `points_vertex`、Pixel = `particle_pixel`、Sampler `sCol` = `sel_col` |
| 合成 | Blending On、Source = `One`、Destination = `One`（シェーダーが α を掛けた色を出す加算合成）、Depth Test Off、Write Depth Off |

頂点シェーダーは `TDInstanceID()` から粒子の画素を求め、`sel_col` のアルファを読む。死んだ粒子（α = 0）はクリップ範囲外に飛ばして描かない。

### 5-5. 風の筋（ストリームライン）— GLSL MAT

| 項目 | 値 |
|---|---|
| SOP | `Line SOP` Point A = `(0, 0, 0)`（頭）、Point B = `(0, 0, −1)`（尾） |
| Instancing | geo_points と同じ（`sel_pos` の `r g b`） |
| Material | GLSL MAT `mat_streaks`: Vertex = `streaks_vertex`、Pixel = `particle_pixel`、Sampler `sCol` = `sel_col`、`sStreak` = `sel_streak` |

頂点シェーダーが、粒子の位置から **速度の逆方向** に `速度 × Streak 秒`（6.5 m/s で 26 cm）だけ尾を伸ばし、
尾に向かってアルファを 0 まで下げる。インスタンスの Rotate / Scale は使わない（パラメータ名の版差を避けるため）。

### 5-6. カメラ（自動周回 / 手動操作 / プリセット）

`/project1/tf24` 自身のカスタムパラメータ（Camera ページ）で、`render` が使うカメラを切り替える。

| パラメータ | 型 / 既定値 | 内容 |
|---|---|---|
| `Cammode` | Menu / **`Orbit`** | `Orbit`（自動周回）/ `Manual`（手動操作）/ `Preset`（下表 A〜C） |
| `Orbitspeed` | Float / `6.0` | 周回の平均角速度（deg/s）。負の値で逆回り |
| `Orbitradius` | Float / `30.0` | TF24 からの水平距離（m、中間の高さでの値） |
| `Orbitheight` | Float / `11.0` | カメラの高さ Y の中心（m） |
| `Orbitbob` | Float / `6.0` | 高さの上下の振れ幅（± m）。既定で **5 m（低い斜め視点）〜 17 m（八角形全体の俯瞰）** を往復 |
| `Orbitlowdwell` | Float / `1.6` | 高さの重み `w = ((1 + cos φ)/2)^Orbitlowdwell`（1 = 俯瞰、0 = 低い視点）。1 で単純な cos、大きいほど**低い視点に長く留まる**（既定で周期の約 35 % が 6.5 m 以下） |
| `Orbitdepth` | Float / `6.0` | 高さに連動した寄り・引き（± m）。**低い視点で寄り（25 m）、俯瞰で引く（37 m）**。手前の粒子・壁とフォグで沈んだ奥との距離比が大きくなり、遠近の視差が強く出る |
| `Orbitlowfov` | Float / `80.0` | 低い視点での水平画角（deg）。高さに合わせて `Camfov`（俯瞰）との間を滑らかに変える。寄りながら画角を広げるので、床グリッドと壁の立ち上がりのパースが強く出て、ホールは見切れない |
| `Orbitlowangle` | Float / `45.0` | 最初の低い視点での周回角（deg）。0 = 音源 → TF24 軸上の TF24 側、45 = **斜め前方**（音が向かってくる側から、音源と TF24 を斜めに見る） |
| `Orbitbreath` | Float / `1.0` | 上に足す小さな距離の呼吸（± m）。高さの 1 周期に 2 回、中間の高さで最も近づく |
| `Orbitperiod` | Float / `40.0` | 上下の周期の目安（s）。周回（60 s）とずらして、同じ構図が繰り返されにくくする |
| `Orbitfit` | Menu / **`fit`** | `fit`: 周期を **曲の長さ ÷ n**（n = `Orbitperiod` に最も近い整数回、1 以上）にする。どの曲も俯瞰で始まり俯瞰で終わり、ループでも高さが途切れない（34 s の曲なら 1 往復、3 分の曲なら 4 往復）/ `free`: `Orbitperiod` のまま |
| `Orbitease` | Float / `0.35` | 斜め 45° 付近での滞在。角速度を `1 + Orbitease·cos(4·角度)` 倍にし、音源 → TF24 軸の真正面・真横（1.35 倍）を素早く通過し、斜め 45°（0.65 倍）をゆっくり回り込む。0 で等速 |
| `Orbitdrift` | Float / `0.6` | 浮遊ドリフトの強さ（m）。カメラ位置に周期 17〜37 s のゆっくりした揺らぎ（各軸 ±`Orbitdrift` 以内）を足し、注視点にもその 40 % を足す。0 で機械的な円運動 |
| `Orbitlead` | Float / `0.2` | 注視点を TF24 から音源の方へ寄せる割合（0 = TF24、1 = 音源） |
| `Orbitaim` | Float / `1.5` | 注視点の高さ（m） |
| `Orbitclock` | Menu / **`timeline`** | `timeline`: 周回・上下をタイムラインの時刻で決める（曲の同じ場面は毎回同じ構図。録画どうしを比べられる）/ `absolute`: 実時間（タイムライン停止中も回り続ける） |
| `Camfov` | Float / `60.0` | 全カメラ（周回・手動・プリセット）の水平画角（deg） |

`render` の Camera パラメータは `['cam_orbit', 'cam_manual', 'cam'][parent().par.Cammode.menuIndex]` で連動する。
自動回転の式と手動操作が同じカメラ上で競合しないよう、モードごとに別のカメラを持つ。

```
[Null COMP: orbit_pivot] ──(3D 親子)──► [Camera COMP: cam_orbit]  Look At = orbit_target
  Translate = (Micx, 0, Micz)              Translate = (drift_x,
  Rotate Y  = s + (Orbitease/4)·sin(4s)                 Orbitheight + Orbitbob·(2w − 1) + drift_y,
    s = Orbitspeed·(t − P/2) + Orbitlowangle            Orbitradius + Orbitdepth·(2w − 1)
                                                          + Orbitbreath·cos(2φ) + drift_z)
                                           φ = 2π·t / P、w = ((1 + cos φ)/2)^Orbitlowdwell
                                           FOV = Camfov + (Orbitlowfov − Camfov)·(1 − w)
                                           P = 曲の長さ ÷ n（Orbitfit = fit）または Orbitperiod
  （t = タイムラインの秒 or absTime の秒。Orbitclock で選ぶ）
  drift_* = Orbitdrift · (0.6·sin(2π t / T1 + p1) + 0.4·sin(2π t / T2 + p2))   T = 17〜37 s（軸ごとに別）
[Null COMP: orbit_target]  Translate = Mic + Orbitlead·(Src − Mic) + 0.4·drift、高さ Orbitaim（既定 (0, 1.5, −1.6)）

[Camera COMP: cam_manual]  Translate (21.2, 11, 21.2)（周回円上 45°、中心の高さ）← Look At も式もない
[Container COMP: manual_view]  Background TOP = OUT, 1280 × 720  ← ここをマウスで操作
```

#### 自動周回（`Orbit`）

`orbit_pivot`（TF24 の真下、床の高さ）が Y 軸回りに回り、その子の `cam_orbit` がピボットのローカル +Z 方向
位置を回る。高さ・距離・画角はひとつの重み `w`（1 = 俯瞰、0 = 低い視点）で連動し、**俯瞰（17 m・37 m・60°）から始まり、
回り込みながら降りて、周期の半分で低い斜め前方の視点（5 m・25 m・80°）に長く留まり、再び回り込みながら上昇して俯瞰に戻る**。
`cam_orbit` は TF24 から少し音源寄り（`Orbitlead`）の点を注視し、音源 → TF24 の組を画面中央に置く。既定値では平均 60 秒で 1 周する。

立体感を出すための 4 つの動き（すべてタイムラインの時刻だけで決まるので、録画は毎回同じになる）:

- **高さの往復**（5 ↔ 17 m、曲の長さに合わせた周期）: 低い斜め視点では床・壁の立ち上がりと音の上下の広がりが、俯瞰では八角形全体の配置が見える。
  `Orbitlowdwell` で低い視点に長く留まり、その瞬間の周回角は `Orbitlowangle`（斜め前方 45°）にそろう。
- **高さに連動した寄り・引きと画角**（25 m・80° ↔ 37 m・60°）: 低いときほど寄って広角にする（ドリーズームの逆）。手前の床グリッド・壁と
  奥の壁の見かけの大きさの差（遠近）が強まり、カメラが動くと手前の粒子が速く、奥の粒子がゆっくり流れる（視差）。
- **斜め 45° での滞在**（`Orbitease`）: 奥行きが最も読める 4 つのクォータービューで遅く、音源 → TF24 軸の真正面・真横（前後が重なって平たく見える）を速く通過する。平均の周回速度は変わらない。
- **浮遊ドリフト**（`Orbitdrift`）: 互いに割り切れない周期 17〜37 s のサイン波の和。1 フレームの移動は 15 cm 未満で、揺れ（フレームごとの速度変化）は 1 mm 未満。

既定値（低い視点 5 m・25 m・80° ↔ 俯瞰 17 m・37 m・60°）は、上の動きのどの組み合わせでも
ホールの 16 頂点（床と天井の八角形）が 16:9 画面の 88 % 以内（実際は最大 87 %）に収まり、音源と TF24 が画面の中央半分（|NDC| ≤ 0.5）に入る構図
（`tests/test_td_assets.py::test_default_cameras_frame_hall` で 10 分ぶん 0.25 s ごとに、その瞬間の画角で検査。
`test_low_view_is_close_wide_and_front_oblique` が低い視点の高さ・寄り・画角・斜め前方の角度と滞在時間を、
`test_orbit_lingers_at_quarter_views_and_moves_smoothly` が 45° での減速と動きの滑らかさを検査）。

| 見え方を変えたい | 調整 |
|---|---|
| 立体感をもっと強く / 落ち着かせたい | `Orbitdepth`（6 → 7 / 2）と `Orbitlowfov`（80 → 85 / 65）を一緒に動かす・`Orbitbob`（6 → 7 / 3）・`Orbitdrift`（0.6 → 1.0 / 0）。`Orbitdepth` だけを上げると低い視点でホールが見切れる |
| 低い視点にもっと長く / 短く | `Orbitlowdwell` を上げる（1.6 → 2.2）/ 1 にする（単純な cos） |
| 低い視点の向き | `Orbitlowangle`（45 = 斜め前方、0 = TF24 の真後ろから音源を見る、90 = 真横） |
| 斜めでもっと止まる / 等速に戻す | `Orbitease` を上げる（0.35 → 0.6）/ 0 にする |
| もっと寄りたい（粒子を大きく） | `Orbitradius` を下げる（30 → 22）。ホールの端は画面外に出る |
| 平面図っぽく見下ろす | `Orbitheight` を上げる（11 → 25） |
| 高さを変えずに一定の構図 | `Orbitbob` を 0 にする |
| 壁の内側から | `Viewmode` を `interior` にする（§5-7） |

#### 手動操作（`Manual`）

1. `Cammode` を `Manual` にする。
2. `manual_view`（Container COMP）のノード右下の **＋（Viewer Active）** をオンにする（構築時にオン。
   大きく表示したい場合はノードを右クリック → *View…* でフローティングウィンドウにする）。
3. `manual_view` の中でドラッグする。

| 操作 | 動き |
|---|---|
| 左ドラッグ | 注視点の周りを回る（横 = 方位、縦 = 仰角。仰角は ±89° で止まる） |
| 中ドラッグ | パン（カメラと注視点を一緒に平行移動） |
| 右ドラッグ | ズーム（上へドラッグで注視点に近づく） |

注視点は最初は TF24（距離 31 m）。ドラッグの結果は `cam_manual` の Translate / Rotate に **定数として** 書き込まれるので、
Parameter ウィンドウで数値を直接打ち込んでもよい（式を入れると操作で上書きされる）。

> **カメラノード自体のビューアではなく `manual_view` を使う理由**: Camera COMP のノードビューアは独自の 3D ビューポート
> （グリッドと軸が出る）で、そこでのドラッグは **そのビューの視点だけ** を動かし、`cam_manual` のパラメータ（＝ `render` の画）は変わらない。
> `manual_view` のマウス入力を `cook_driver`（毎フレーム）が `td/scripts/manual_nav.py` に渡してカメラに反映している。

#### プリセット（`Preset`）

固定構図。`scene` の `Camera` メニュー（Overview / Section / Plan）で `cam` の Translate と、Look At 先の `Null COMP: target` の位置を切り替える。
どれもホール全体が 16:9 画面の 93 % 以内に収まり、音源と TF24 が画面の中央半分に入る（`test_preset_cameras_frame_hall`）。

| プリセット | 見せたいもの | Translate | 注視点（target） | FOV |
|---|---|---|---|---|
| A. 全景（3/4） | ホール全体・波面の広がり | `(24.5, 16.8, 18.6)` | `(0.5, 2.5, −3)` | `Camfov` |
| B. 断面（側面） | **床反射**: 音源→床→TF24 | `(32.5, 6, −3)` | `(0.5, 3, −3)` | `Camfov` |
| C. 平面（真上） | **壁反射**: 八角形の各壁 | `(−0.5, 48, −3)` | `(0.5, 0, −3)`（画面左 = 音源、右 = TF24） | `Camfov` |

以前のプリセット（FOV 40°）はホールが画面からはみ出し（全景・平面で約 1.75 倍、断面で 1.18 倍）、
平面では音源が画面の下端に、断面では粒子が細い帯になっていた。

断面カメラ B はホールの外（X = 30）から見るので、手前の壁の稜線が重なる。気になる場合は `Near` を `20` 程度にして手前半分を切る（断面図のように見える）。

FOV: すべてのカメラで `Camfov`（既定 60°）。Near / Far = `0.1` / `200`。

### 5-7. 内側視点（`Viewmode` / `Interiorpose`）

ホールの中に立って、音が自分に迫り、壁で跳ね返る様子を見る視点。外側視点とは別のカメラ `cam_interior` を使い、
`td/scripts/view_cam.py` が毎フレーム位置・向き・画角を書き込む（`cook_driver` から呼ばれる。停止中もパラメータを変えれば反映される）。

| パラメータ（Camera ページ） | 既定値 | 内容 |
|---|---|---|
| `Viewmode` | **`exterior`** | `exterior`: 外側（`Cammode` のカメラ）/ `interior`: 内側 / `auto`: 外 → 中 → 外 |
| `Interiorpose` | **`tf24`** | `tf24`: TF24 の 4.2 m 後ろ・1.6 m 横から音源を見る（受聴点）/ `corner`: 壁際の低い位置（高さ 1.4 m）から音源と TF24 を斜めに見る / `drift`: ホール後方をゆっくり漂いながらパンする |
| `Interiorfov` | `85.0` | 内側視点だけの水平画角（deg） |
| `Interiordrift` | `1.0` | 揺れ・漂いの大きさの倍率（0 で静止） |
| `Autoin` / `Autoout` | `0.4` / `0.9` | `auto` でホールへ入り始める位置 / 外へ戻り終わる位置（曲の長さに対する割合） |
| `Autofade` | `6.0` | `auto` で出入りにかける時間 [s] |

`auto` の切り替えは **曲の長さに対する割合だけ** で決まる。音量や盛り上がりは検出していないので、サビの位置に合わせて `Autoin` / `Autoout` を動かす。
カメラは外側の軌道から内側の構図まで連続して飛ぶ（カットは入らない）。

目の位置は常に壁・床・天井から 0.6 m 以上内側に収める（`keep_inside`。小さいホールに変えても外へ出ない）。
`corner` と `drift` は、音源と TF24 の軸に対して `side` 方向（TF24 から音源を見て右）を基準に置く。

| パラメータ（Interior ページ） | 既定値 | 内容 |
|---|---|---|
| `Nearfade` | `1.5` | カメラからこの距離 [m] より近い要素を暗くする（1/3 = 0.5 m 以内は完全に消える） |
| `Interiorfog` | `0.4` | 内側での距離フォグ（外側の `Fog` 0.85 では奥の壁が消えるため） |
| `Interiorgain` | `0.9` | 粒子の明るさ（`Flowgain` への倍率） |
| `Interiorwalls` | `2.0` | 壁のストローク・ホールの線・床グリッドの明るさの倍率 |
| `Interiorrise` / `Interiorfall` | `0.34` / `0.25` | 露出の立ち上がり / 減衰 [s]（外側は `Loudrise` / `Loudfall`） |
| `Interiorweight` | `0.965` | 露出を原音の音量に従わせる割合（外側は `Loudweight`） |
| `Interiorhold` | `0.7` | 壁の反射の残光 [s]（外側は `Wallhold`） |

**外側に影響しない仕組み**: 視点で変わる値はすべて `外側の値 + VIEW × (内側の値 − 外側の値)` という式にしてある（`build_network.py` の `by_view()`）。
`VIEW` は `exterior` で 0 なので、上のどのパラメータを変えても外側の値は元の式と一致する（`tests/test_td_assets.py` で検査）。

内側だけのその他の処理:

- 近くの点は、6 m 先にあるときの見かけの大きさを超えない（`points_vertex.glsl` の `NEAR_SIZE`。目の前の粒子が大きな四角に見えるのを防ぐ）。
- 音源・TF24 マーカーにも近距離フェードが効くので、カメラに重なっても画面を塞がない。
- `Grazefade` は 0.28 に緩める（目が床から 1〜3 m と近く、外側の 0.35 では床の反射が消える）。
- HUD は 1.8 倍の明るさにする（背景の粒子が明るいため）。位置と大きさは同じ。

---

## 6. ポストエフェクト — 飽和しない残像

```
                                   ┌──────────────────────────────────────────┐
                                   ▼                                          │
[render] ─► [Composite TOP: trail_max (Maximum)] ─► [Null TOP: trail] ────────┤
                     ▲ input 2                                                │
[Feedback TOP: fb (Target = trail)] ─► [Level TOP: decay] ◄───────────────────┘
                                                   │
[trail] ─► [Bloom TOP（控えめ）] ─► [Level TOP: grade] ─► [Out TOP]
```

| オペレータ | 設定 | 意図 |
|---|---|---|
| `trail_max` | Composite TOP、Operation = **Maximum** | 加算ではなく **最大値**。残像が積み上がって 1.0 に張り付くのを防ぐ |
| `decay` | Level TOP、Brightness = `scene.par.Traildecay + 0.10 * op('CSV')['global_curl']`、Black Level `0.004` | 残響が強いほど軌跡が長く残る（既定 0.70〜0.80）。Black Level で尾の底を切り、残像を消し切る |
| `fb` | Feedback TOP、Target TOP = `trail` | |
| Bloom TOP | Threshold `0.8`、強さ `0.25`、半径は小 | 反射の `flash` だけが淡く滲む程度。白飛びさせない |
| `grade` | Level TOP、Gamma `0.9` | 最終調整 |

フィードバック系の TOP はすべて **16-bit float 以上**（Common ページ Pixel Format）にして、減衰のバンディングを防ぐ。
カメラが動くと残像が「流れ」になる。止めて使う場合は、Brightness を少し下げると線が締まる。

### 6-2. メリハリ（Dynamics ページ）— 無音は黒、音で光る

古い粒子がホールに溜まると、画面が常に灰色の霧になり、音に反応した粒子が埋もれる。
これを避けるため、粒子の寿命・明るさ・残像を音に合わせて変える。

```
[CTRL] ─► [Lag CHOP: emit_lag（上昇 Kicklag 秒 / 下降 0）]
   └──────────────┴─► [Constant CHOP: kick] ─► [Null: KICK]   kick_b = min(1, 2·max(0, emit_b − emit_lag_b))
[audio_in] ─► [Analyze CHOP: RMS] ─► [Constant: loud] ─► [Lag: 上昇 Loudrise / 下降 Loudfall] ─► [Null: LOUD]
                                     loud = clip(1 + 20·log10(RMS) / Loudrange, 0, 1)
```

| パラメータ | 既定値 | 働き |
|---|---|---|
| `Drag`（Motion） | `0.5` | 減速。粒子が壁付近で失速して消え、ホールに溜まらない |
| `Lifescale` | `0.7` | 帯域ごとの寿命（1k 7 s / 2k 5 s / 4k 2.5 s）に掛ける倍率 |
| `Levelfloor` | `0.35` | 帯域レベル `magnitude_visual` が 0 のときの明るさ（無音でも完全には消さない。旧 0.22 / 0.12） |
| `Levelgamma` | `1.8` | 帯域レベル → 明るさのカーブ。大きいほど小さな音は暗く、大きな音だけ光る |
| `Flashgain` | `5.0` | アタック（`kick`）で、**そのアタックで生まれた粒子だけ** を一瞬明るくする強さ（旧 3.7） |
| `Flashage` | `0.25` | アタックで光る粒子の年齢 [s]（`exp(−age / Flashage)`）。古い粒子は光らないので、ホール全体が一斉に点滅しない |
| `Kickspeed` | `0.6` | アタック時に生まれる粒子の初速の上乗せ（勢いよく飛び出す） |
| `Kicklag` | `0.15` | `kick` の減衰時間 [s]（`emission` との差が縮む速さ） |
| `Traildecay` | `0.70` | 残像の 1 フレームあたりの残り率（旧 0.82） |
| `Loudweight` | `0.95` | **スピーカーで鳴っている音（原音）の音量**で全体の明るさを変える割合（0 で無効。旧 0.9） |
| `Loudrange` | `18` | `loud` が 0 になる音量 [dBFS 下限]。-18 dBFS 以下で最暗、0 dBFS で最明（狭いほど音量差が明るさの差に大きく出る） |
| `Loudrise` / `Loudfall` | `0.15` / `0.35` | 全体の明るさが上がる / 下がる速さ [s]。キックで会場全体が 2 フレームで 7 倍に跳ね上がる（ストロボ）のを防ぎ、ふくらむように明るくする |
| `Openfloor` | `0.5` | **冒頭の持ち上げ**: 再生開始（とループ）から `Openhold` 秒の間、`Levelfloor` をこの値まで上げる |
| `Opengain` | `1.8` | 冒頭の持ち上げの間、全体の明るさ（露出）に掛ける倍率。**下限ではなく倍率**なので、拍の明暗の比はそのまま保たれる |
| `Openhold` / `Openfade` | `8` / `6` | 持ち上げを保つ時間と、smoothstep で音楽どおりの明るさに戻す時間 [s]（既定で 14 s で完全に戻る） |
| `Wallfloor` | `0.1` | 反射 1 回が壁に残す最低のエネルギー（0〜1）。静かな部分でも、音が反射している壁の輪郭が暗闇に消えすぎない |

> **ストロボ感の解消**: 以前は `kick` が生きている粒子すべての明るさを 1 フレームで最大 2.5 倍にし、全体の明るさも音量に 0.12 s で追従していたため、
> 拍のたびに画面全体の平均輝度が 1 フレームで 5〜9 倍に跳ね上がっていた（`movieout.2.mov` の 29 秒付近）。
> 今は光るのはアタックで生まれた粒子（音源から飛び出す束）だけで、全体の明るさは `Loudrise` で緩やかに上がる。

粒子の方向・発生は畳み込み後の CSV（TF24 で測った空間情報）で、全体の明るさは実際に聴こえる原音の音量で決める、という分担。
明るさを CSV だけで決めると、CSV が帯域・対数圧縮・ホール残響を含むため、聴こえる音量との相関が 0.35〜0.48 程度に留まる。

#### 数値チェック（`uv run tf24-av-check <動画>`）

録画した音声付き動画から、メリハリと音への追従性を測って合否を出す（ffmpeg が必要）。

```bash
uv run tf24-av-check td/movieout.1.mov --json output/reports/av_check.json
```

| 指標 | 意味 | 目標 |
|---|---|---|
| 発光率（中央値） | 輝度 > 20/255 の画素の割合 | ≤ 25 % |
| 明暗比 | 大音量 20 % のフレームの平均輝度 ÷ 小音量 20 % のフレームの平均輝度 | ≥ 2× |
| 音量追従 | 音量 [dB] と平均輝度の相関（±0.25 s の遅延で最大の値と、その遅延） | ≥ 0.5 |
| アタック追従 | 音量の立ち上がりと輝度の立ち上がりの相関（同上） | ≥ 0.2 |
| 白飛び（p95） | 輝度 ≥ 250 の画素の割合 | ≤ 2 % |
| ストロボ感（p99） | 1/30 秒での平均輝度の上昇倍率 `(L[t] + 1) / (L[t − 1/30 s] + 1)` の 99 パーセンタイル（fps によらない） | ≤ 2.5× |

実測（`forever_test`、60 fps 録画）:

| 指標 | 改善前（旧設定・30 fps 録画） | 改善後（既定値） |
|---|---|---|
| 発光率（中央値） | 40.8 %（小音量 42.3 % / 大音量 41.7 %） | **3.2 %**（小音量 2.0 % / 大音量 10.1 %） |
| 明暗比 | 0.97× | **3.45×** |
| 音量追従 | 0.05（遅延 +167 ms） | **0.48**（遅延 0 ms。目標 0.5 にわずかに届かない） |
| アタック追従 | 0.12（遅延 +133 ms） | **0.63**（遅延 0 ms） |
| 白飛び（p95） | 0.53 % | 0.01 % |

距離フォグ・壁反射・HUD を加えた後（§5-3b）: 発光率 1.5 %（小音量 1.3 % / 大音量 6.4 %）、明暗比 3.14×、音量追従 0.51、アタック追従 0.64（遅延 0 ms）、白飛び 0 %。すべて合格。

音源マーカー（リング＋脈動）を加えた後: 発光率 1.8〜2.5 %、明暗比 3.1〜3.2×、アタック追従 0.56〜0.59、白飛び 0 % で合格。
音量追従は 0.40〜0.43 で目標 0.5 を下回る。カメラの周回角を固定して音源マーカーの有無を比べると 0.40（あり）/ 0.42（なし）で、
差の大部分は **Orbit カメラの周回角**（`absTime` に連動し、録画ごとに画角が変わる）によるもの（前回の 0.51 も同じ設定のまま画角違い）。
音量追従を比べるときは、`orbit_pivot` の Rotate Y を一時的に `me.time.seconds * parent().par.Orbitspeed` にして同じ画角で録画する。

立体感のあるカメラ（高さ 5 ↔ 17 m・距離の呼吸・斜め 45° での滞在・浮遊ドリフト）にした後（ライティングは変えていない、既定値・60 fps）:

| 指標 | 前のカメラ（`Flowgain` 1.6） | 新しいカメラ |
|---|---|---|
| 平均輝度（中央値） | 1.62 | 1.60 |
| 発光率（中央値） | 1.57 % | 1.47 % |
| 明暗比 | 2.24× | 2.27× |
| 音量追従 | 0.41 | 0.41（目標 0.5 に届かない） |
| アタック追従 | 0.41 | 0.42 |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99） | 2.42× | **2.49×**（上限 2.5× ぎりぎり） |
| 画面端 2 % に明るい画素（輝度 > 40） | — | 0 %（全フレーム） |

ストロボ感の上位フレームは両方の録画で同じ拍（13.8 s、21.3 s、25.5 s、28.8 s など）に出ており、カメラの揺れではなく曲のアタックが原因。
低い視点で音源の束を正面寄りに見る場面ではアタックの光が少し大きく写るぶん、2.42× → 2.49× に上がった。
余裕が欲しい場合は `Flashgain` を下げる（4.0 → 3.7）。

冒頭の暖機・HUD の減光・壁ストロークのワールド空間残光と真横フェード・音源マーカーの縁取り・曲長に合わせたカメラ周期を入れた後（既定値・60 fps）:

| 指標 | 直す前（`movieout.3.mov` と同じ設定、60 fps） | 直した後 |
|---|---|---|
| 発光率（中央値） | 1.47 % | 1.13 % |
| 明暗比 | 2.27× | **2.13×** |
| 音量追従 | 0.41 | 0.40（目標 0.5 に届かない） |
| アタック追従 | 0.42 | 0.36 |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99、画面全体） | 2.49× | **2.30×** |
| ストロボ感（p99、HUD の行を除いた映像だけ） | 2.85× | — |
| 映像の平均輝度（HUD の行を除く、中央値） | 1.73 | **1.96** |
| 冒頭 0〜3 秒の見えている画素（HUD の行を除く） | 1.1 %（`movieout.3.mov` は 0.9 %） | **1.9 %** |
| HUD の文字の輝度 | 107 / 255 | 51 / 255 |

HUD を暗くしたことで、それまで明るい HUD が画面平均を底上げして隠していたキックごとのストロボ（映像だけで 2.85×）が表に出た。
原因は全体の明るさが原音の音量に従う `LOUD` の立ち上がり（`Loudrise` 0.06 s）で、キックのたびに会場全体が 2 フレームで約 7 倍になっていた
（`Flashgain` を 3.0 にしても 2.63× で、アタックの束は原因ではない）。`Loudrise` を 0.15 s にし、暗くなった分を `Flowgain` 2.3 で補った。
アタック追従は 0.42 → 0.36 に下がるが、拍は音源から飛び出す束で見える。

カメラ構図と拍のストロボ感を直した後（`Orbitclock = timeline` なので録画ごとの画角差はない）:

| 指標 | `movieout.2.mov`（直前・30 fps） | 直した後（既定値・60 fps） |
|---|---|---|
| 発光率（中央値） | 2.0 %（小音量 1.8 % / 大音量 7.4 %） | **0.75 %**（小音量 0.9 % / 大音量 2.5 %） |
| 明暗比 | 3.14× | **2.54×** |
| 音量追従 | 0.42 | **0.42**（目標 0.5 に届かない） |
| アタック追従 | 0.59 | **0.40** |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99） | **5.70×** | **2.32×** |

光らせ方を局所（音源から飛び出す束）に変えたぶん、アタック追従と明暗比は下がるが目標内。

暗部の底上げ・壁のストローク・高さフォグを加えた後（既定値・60 fps）:

| 指標 | 直す前（上の表の右列） | 底上げ後 |
|---|---|---|
| 平均輝度（中央値、0〜255） | 0.84（小音量 0.75 / 大音量 1.90） | **1.10**（小音量 1.01 / 大音量 2.04）= 約 1.3 倍 |
| 見えている画素（輝度 > 6） | 2.9 % | **4.2 %** |
| 発光率（中央値） | 0.75 % | 0.93 % |
| 明暗比 | 2.54× | **2.03×**（目標 2× ぎりぎり） |
| 音量追従 | 0.42 | 0.40（目標 0.5 に届かない） |
| アタック追従 | 0.40 | 0.40 |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99） | 2.32× | **1.99×** |

`Levelfloor` を 0.22 に上げると静かな部分が大きな部分より大きく明るくなり、明暗比が 1.95× まで下がった。
`Levelgamma` 1.8（中くらいの音を少し抑える）・`Flashgain` 4.0（アタックの束を明るく）・`Wallhold` 0.75 s（壁の光が静かな部分まで残りすぎない）で戻している。
さらに明るくしたい場合、明暗比が 2× を割らないよう `Levelfloor` と一緒に `Flashgain` を上げる。

空間を流れる粒子（点・ストリーク）だけを `Flowgain` 1.6 で明るくした後（壁のストローク側の設定は変えていない）:

| 指標 | 粒子を明るくする前 | `Flowgain` 1.6 |
|---|---|---|
| 平均輝度（中央値、0〜255） | 1.10（小音量 1.01 / 大音量 2.04） | **1.62**（小音量 1.42 / 大音量 3.19）= 約 1.5 倍 |
| 見えている画素（輝度 > 6） | 4.2 % | **7.0 %** |
| 発光率（中央値） | 0.93 % | 1.57 % |
| 明暗比 | 2.03× | **2.24×** |
| 音量追従 | 0.40 | 0.41（目標 0.5 に届かない） |
| アタック追従 | 0.40 | 0.41 |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99） | 1.99× | **2.42×**（目標 2.5× の手前） |

粒子は音に合わせて増減するので、明るくすると大音量側がより明るくなり明暗比は上がる。一方で拍の立ち上がりも強くなり、
ストロボ感は上限 2.5× に近づく。`Flowgain` をこれ以上上げる場合は `tf24-av-check` のストロボ感を必ず確認する（超えたら `Flashgain` を下げる）。

冒頭・静かな区間の底上げと、立体感を強めるカメラ（低い斜め前方で寄って広角、俯瞰で引く）・基準線の強調を加えた後（既定値・60 fps）:

| 指標 | 直す前 | 直した後 |
|---|---|---|
| 冒頭 0〜5 秒の平均輝度（0〜255、秒ごと） | 0.32 / 0.57 / 0.56 / 0.94 / 0.87 | **1.09 / 1.77 / 1.85 / 2.63 / 2.47**（約 3 倍） |
| 平均輝度（中央値） | 1.62 | **2.01** |
| 発光率（中央値） | 1.13 % | 1.91 % |
| 明暗比 | 2.13× | **2.02×**（目標 2× ぎりぎり） |
| 音量追従 | 0.40（未達） | **0.535（初めて目標 0.5 を達成）** |
| アタック追従 | 0.36 | 0.34 |
| 白飛び（p95） | 0 % | 0 % |
| ストロボ感（p99） | 2.30× | **2.06×** |

最初は冒頭の露出を「下限」（`max(露出, 0.45)`）で持ち上げたが、拍の暗い側まで持ち上がって冒頭 10 秒の明暗比が 1.40× に落ちた。
露出に掛ける「倍率」（`Opengain`）に変えて拍の比を保ち、`Flashgain` 5.0・`Loudweight` 0.95 で明暗比を 2× に戻している。
カメラの低い視点は広角（80°）なので、盛り上がりの束が画面に占める面積が小さくなり、大音量フレームの平均輝度が下がる（明暗比が下がる側に働く）。
`Wallfloor` は常に壁を光らせる成分なので、上げすぎると静かなフレームが明るくなって明暗比が下がる（0.2 で 1.88×）。
さらに明るくしたい場合は `Opengain` / `Levelfloor` と一緒に `Flashgain` を上げ、`tf24-av-check` で明暗比とストロボ感を確認する。

**内側視点の測定**（60 fps・全長 33.9 秒・既定値。外側は同じ構築での再測定）:

| 指標 | 目標 | 外側 | `tf24` | `corner` | `drift` | `auto` |
|---|---|---|---|---|---|---|
| 発光率（中央値） | ≤ 25 % | 1.91 % | 1.28 % | 1.75 % | 1.36 % | 1.75 % |
| 明暗比 | ≥ 2× | 2.01× | 2.17× | 2.15× | 2.13× | 2.09× |
| 音量追従 | ≥ 0.5 | 0.526 | 0.592 | 0.624 | 0.618 | 0.539 |
| アタック追従 | ≥ 0.2 | 0.338 | 0.265 | 0.280 | 0.266 | 0.296 |
| 白飛び（p95） | ≤ 2 % | 0 % | 0 % | 0 % | 0 % | 0 % |
| ストロボ感（p99） | ≤ 2.5× | 2.09× | 2.43× | 2.27× | 2.32× | 2.22× |

内側は粒子が画面全体を囲むので、キックのたびに画面全体が明るくなりやすい。外側と同じ露出では明暗比 1.90×・ストロボ感 3.00× で未達だった。
露出の立ち上がりを 0.34 s に延ばしてストロボ感を下げ、減衰を 0.25 s・壁の残光を 0.7 s に縮めて拍の間を暗くし、明暗比を戻している。
`tf24` のストロボ感は 2.43× で余裕が小さい。`Interiorgain` を 1.2 に上げると 2.61×（`Interiorrise` 0.32・`Interiorweight` 0.96 での測定）になり目標を超えるので、明るくするときは再計測する。

録画のコツ: Movie File Out TOP の Audio CHOP に `audio_in` を指定し、Audio Codec は **ALAC / PCM**（既定の MP3 は 44.1 kHz 以外を受け付けない）。
`project.realTime = False` にして再生すると、処理が重くてもフレームを落とさず 60 fps で書き出せる。

---

## 7. 調整ガイド（症状 → 調整するパラメータ）

| 症状 | 調整 |
|---|---|
| まだ塊っぽい・白い | `Spawnrate` を下げる（0.3 → 0.15）、シェーダーの `bandA` を下げる、点の大きさ（`geo_points` 内 Sphere SOP の半径）を `0.004` に |
| 粒子が少なく寂しい | `Spawnrate` を上げる（〜0.8）、または GLSL の解像度を 1024 × 256 に |
| 床反射が見えにくい | `Cammode` を Preset、`scene` の `Camera` を Section（カメラ B）に切り替える（Near で手前を切る）、`Restitution` を上げる（0.75 → 0.9） |
| 壁まで届かない | `Speed` を上げる（6.5 → 8）/ `Drag` を下げる（0.5 → 0.3）/ `Lifescale` を上げる（0.7 → 1.0）/ `Cone` を広げる（65 → 80°） |
| 壁に届くが反射が分からない | `Diffuse` を下げる（0.35 → 0.15、鏡面寄り）、`flash` の係数（シェーダー末尾の `0.5 * flash`）を上げる |
| 流体感が弱い | `Curlamp` を上げる（2.5 → 4）、`Curlfreq` を下げる（大きな渦）／上げる（細かい渦） |
| TF24 での曲がりが分からない | `Steerradius` を広げる（1.2 → 2.0）、`Steer` を上げる |
| 残像が長すぎる | `Traildecay` を下げる（0.70 → 0.6） |
| 画面が常に灰色の霧になる | `Drag` を上げる（0.5 → 0.8）、`Lifescale` を下げる（0.7 → 0.5）、`Traildecay` を下げる |
| 静かな部分が暗すぎる | `Levelfloor` を上げる（0.35 → 0.45）、`Wallfloor` を上げる（0.1 → 0.2）、`Loudweight` を下げる（0.9 → 0.6）、`Loudrange` を広げる（18 → 30）。明暗比を `tf24-av-check` で確認 |
| 音の流れ（粒子）が壁の輪郭に負ける / 勝ちすぎる | `Flowgain` を上げる / 下げる（1.6）。壁側（`Wallglow` など）はそのまま |
| ホールの輪郭が見えにくい | `Wallglow` を上げる（0.6 → 0.9）、`Wallafterglow` を上げる（0.94 → 0.96）、`Wallstroke` を延ばす（0.6 → 1.0） |
| 床側が暗すぎる / 上下の差が弱い | `Heightfog` を下げる / 上げる（0.35）、`Heightfogh` で効く高さを変える（3 m） |
| 冒頭が暗い / 明るすぎる | `Opengain`（1.8 → 2.2 / 1.4）・`Openfloor`（0.5）・`Openhold` / `Openfade`（8 / 6 s。曲の静かなイントロの長さに合わせる） |
| ビートが見えない | `Flashgain` を上げる（5.0 → 5.5）、`Flashage` を延ばす（0.25 → 0.4）、`Kickspeed` を上げる（0.6 → 1.0） |
| 拍で画面全体がチカチカする | `Loudrise` を延ばす（0.15 → 0.25。全体が暗くなるので `Flowgain` で補う）、`Flashage` を短く（0.25 → 0.15）。`tf24-av-check` のストロボ感で確認 |
| 音源マーカーの縁取りが黒い穴に見える | `Markeroutline` を下げる（0.8 → 0.4） |
| 内側視点で拍がチカチカする / 平坦すぎる | `Interiorrise` を延ばす / 縮める（0.34）。平坦なら `Interiorfall` を短く（0.25 → 0.2） |
| 内側視点で壁が見えにくい / 粒子に負ける | `Interiorwalls` を上げる（2.0 → 3.0）、`Interiorgain` を下げる、`Interiorfog` を下げる |
| 内側視点で目の前の粒子が邪魔 | `Nearfade` を上げる（1.5 → 2.5） |
| 音と放出がずれる | `Avoffset` を `-1`〜`-3`（§2） |

---

## 8. 次フェーズ（Python 側の拡張後に追加する構成）

以下は `tf24-td` パイプラインの拡張（提案中）と組み合わせると使える構成。

1. **シーンの自動読み込み**: パイプラインが `output/td_scene/<name>_scene.json`（部屋・音源・TF24 位置、TD 座標）を出力したら、
   `scene` COMP のカスタムパラメータを Execute DAT で自動設定する（§1-3 の手入力が不要になる）。
2. **反射イベントの可視化**: `output/td_scene/ir_reflections.csv`（到来時刻・方向・レベル・鏡像音源位置）を
   `DAT to CHOP` → `CHOP to TOP`（1 × K 画素、RGBA = 鏡像音源 xyz + レベル）にしてシェーダーの input 2 に渡し、
   **鏡像音源から TF24 に向かって粒子を放つ**（遅れ = 反射の行路差）。TF24 の周りには到来方向の「針」を
   ウニ状に描き、拍の後に反射の順番で光らせる。
3. **直接音 / 初期反射 / 残響の分離**: `level_direct_b` / `level_early_b` / `level_late_b`・`diffuseness_b` が CSV に加わったら、
   初期反射を `flash`、残響・拡散度を `Curlamp` と `decay` に割り当てる。

---

## 9. チェックリスト

- [ ] タイムライン 60 fps / End = CSV 行数 / Real Time On、`CSV['frame'] == me.time.frame - 1`
- [ ] `scene` の天井高 `Ceiling` と音源の高さ `Srcy` を実測値に更新（現在は仮の 8.0 m / 1.2 m）
- [ ] 構築レポートの issue が 0 件（残っていれば該当箇所を手で補う）
- [ ] GLSL TOP: 32-bit float、Color Buffers = 5、`pos_init` / `vel_init` / `hit_init` はすべて 0
- [ ] 点・筋の GLSL MAT が加算（One / One）・Depth Test Off
- [ ] 残像は Composite **Maximum** ＋ Level 減衰（加算にしない）
- [ ] 断面カメラで「音源 → 床 → TF24」、平面カメラで「壁での反射」が見える
- [ ] 無音でホールの線がほぼ見えず、音が鳴ると反射している壁だけがぼんやり浮かぶ
- [ ] 四隅の HUD が極小・低輝度で、時刻・方位角・粒子数が毎フレーム変わる
- [ ] `Viewmode` を `interior` にするとホール内部の視点になり、`exterior` に戻すと元の画に戻る
- [ ] `uv run tf24-av-check <録画>` が発光率・明暗比・白飛びで合格
