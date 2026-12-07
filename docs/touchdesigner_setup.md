# TouchDesigner（particlesGPU）構築手順書

TF24 パイプラインの出力を TouchDesigner で再生・可視化するための手順書。
例として `test_track` を使うが、`<name>` を差し替えれば任意の楽曲で同じ構成が使える。

| 入力ファイル | 仕様 |
|---|---|
| `data/processed/<name>_stereo.wav` | 48 kHz / 2ch / 確認用ダウンミックス（test_track: 701,420 samples = 14.613 s） |
| `output/td_timeline/<name>_td_60fps.csv` | 60 fps / 1行=1フレーム / 26列（test_track: 877 行 = frame 0〜876） |

CSV の列（`b` = `1k`, `2k`, `4k`）:

```
frame, time_s,
dir_x_b, dir_y_b, dir_z_b,            # 伝搬方向の単位ベクトル（TF24座標）
magnitude_visual_b,                   # 強度 0〜1（対数圧縮）
emission_b,                           # ビート連動の放出量 0〜1
direction_change_b,                   # 方向変化 0〜1（1.0 = 6°/frame）
curl_strength_b,                      # 乱流（方向変化＋残響）0〜1
global_activity, global_emission, global_curl
```

> **注意**: TouchDesigner のパラメータ表示名・内部名はビルドや Palette コンポーネントの版で異なることがある。
> 本書ではパラメータを **ラベル名** で示す。内部名が必要なときはパラメータにマウスを乗せて確認するか、
> パラメータ欄を右クリック → *Copy Parameter* で取得すること。
> `particlesGPU` のパラメータは特に版差が大きいため、「どの値をどこに割り当てるか」を基準に読むこと。

---

## 0. 前提とフォルダ構成

- TouchDesigner 2023 以降を想定（`Bloom TOP` を使うため）。
- `.toe` はリポジトリ内の `td/` に保存すると、相対パスが安定する。

```
tf24-td-visualizer/
├─ td/tf24_viewer.toe                  ← ここに保存
├─ data/processed/<name>_stereo.wav
└─ output/td_timeline/<name>_td_60fps.csv
```

以降のファイルパスは `.toe` からの相対パス（`../data/...`, `../output/...`）で記述する。
パイプラインを再実行して CSV / WAV を更新したら、各オペレータの **Reload / Reload File** をパルスすること。

---

## 1. プロジェクト初期設定と、音声・CSV の完全同期

### 1-1. 同期の考え方

**マスタークロックはタイムライン 1 本だけ** にする。音声も CSV も、どちらもタイムラインのフレーム番号から位置を決める。

| 対象 | 位置の決め方 |
|---|---|
| タイムライン | `me.time.frame`（**1 始まり**） |
| 音声 | `Audio File In CHOP` を *Locked to Timeline* → 時刻 `(frame − 1) / 60` 秒を再生 |
| CSV | 行インデックス `frame − 1`（CSV の `frame` 列は **0 始まり**） |

CSV の `frame = k` は「音声サンプル `k × 800` を中心とする STFT フレーム」＝ 時刻 `k / 60` 秒。
タイムライン `frame = k + 1` の時刻も `k / 60` 秒なので、**index = `me.time.frame - 1`** で1フレーム単位の誤差なく一致する。

### 1-2. タイムライン（Time COMP）設定

画面下部のタイムラインバー、または `/local/time` の Time COMP で設定する。

| 項目 | 値 |
|---|---|
| FPS（Rate） | `60` |
| Start | `1` |
| End | CSV のデータ行数（test_track: `877`） |
| Range Start / Range End | `1` / `877` |
| Real Time（タイムラインバー右の Real Time フラグ） | **On**（処理落ち時はフレームを飛ばし、音声の速度は変えない） |

`Edit > Preferences` ではなく **プロジェクトのタイムライン** で 60 に設定する。
End を自動で合わせたい場合は、Text DAT に次を書いて *Run Script* する:

```python
n = op('/project1/csv_table').numRows - 1   # ヘッダ行を除いたデータ行数
t = op('/local/time')
t.par.rate = 60
t.par.start = 1
t.par.end = n
t.par.rangestart = 1
t.par.rangeend = n
```

### 1-3. ネットワーク図（同期部）

```
[Audio File In CHOP: audio_in] ──► [Audio Device Out CHOP: audio_out]

[Table DAT: csv_table] ──► [DAT to CHOP: csv_chop] ──┐ (input 2: table)
                                                     ▼
[Constant CHOP: frame_index] ─────────────► [Lookup CHOP: csv_lookup] ──► [Null CHOP: CSV]
          (input 1: index)
```

### 1-4. 各オペレータのパラメータ

**Audio File In CHOP（`audio_in`）**

| ラベル | 値 |
|---|---|
| File | `../data/processed/test_track_stereo.wav` |
| Play Mode | **Locked to Timeline** |
| Repeat | `No Loop`（タイムラインがループしても音声側は時刻に追従する） |
| Volume | `1` |

**Audio Device Out CHOP（`audio_out`）**: 入力に `audio_in` を接続、Active = On、出力デバイスを選択。

**Table DAT（`csv_table`）**

| ラベル | 値 |
|---|---|
| File | `../output/td_timeline/test_track_td_60fps.csv` |
| Reload File | CSV 更新後にパルス |

拡張子 `.csv` のファイルはカンマ区切りの表として読み込まれる。1行目がヘッダ（列名）になる。

**DAT to CHOP（`csv_chop`）**

| ラベル | 値 |
|---|---|
| DAT | `csv_table` |
| Output | **Channel per Column** |
| First Row is | **Names** |
| First Column is | **Values**（`frame` 列もチャンネルとして残す。同期確認に使う） |

→ 26 チャンネル × 877 サンプルの CHOP になる。

**Constant CHOP（`frame_index`）**

| Name | Value（Python 式） |
|---|---|
| `index` | `me.time.frame - 1 + parent().par.Avoffset` |

`Avoffset` は後述の遅延補正用カスタムパラメータ（Base COMP に Int で追加、既定値 `0`）。不要なら `me.time.frame - 1` だけでよい。

**Lookup CHOP（`csv_lookup`）**

| ラベル | 値 |
|---|---|
| Input 1 | `frame_index`（インデックス） |
| Input 2 | `csv_chop`（参照テーブル） |
| Index Range | From `0` / To `op('csv_chop').numSamples - 1`（式で入力） |

Index Range を CSV の行数に合わせることで、`index` の整数値がそのまま CSV の行番号になる。
出力は `frame`, `time_s`, `dir_x_1k` … `global_curl` の 26 チャンネル × 1 サンプル。末尾に **Null CHOP `CSV`** を置き、以降はすべて `op('CSV')['列名']` で参照する。

### 1-5. 同期の確認方法

1. `CSV` の `frame` チャンネルが常に `me.time.frame - 1` と一致すること。
2. `CSV` の `time_s` が `me.time.seconds`（Time COMP の時刻）と一致すること。
3. 再生中に、2k の `emission_2k` の立ち上がり（約 1.8 秒周期）とキック音が一致して聞こえること。

音声デバイスの出力バッファにより、音が映像より **1〜3 フレーム遅れて** 聞こえることがある。
その場合は `Avoffset` を `-1`〜`-3` にして、CSV の参照位置を音声側に合わせる（音声は動かさない）。

> **代替: Info CHOP で音声の再生位置を使う方法**
> `Audio File In CHOP` に `Info CHOP` を接続すると、再生位置（index / サンプル位置系のチャンネル）が取れる。
> チャンネル名はビルドで異なるため、Info CHOP の出力を見て該当チャンネルを確認し、
> `index = floor(再生サンプル位置 / 800)`（48 kHz / 60 fps = 800 samples/frame）で CSV の行番号に変換する。
> ただし *Locked to Timeline* を使う限り、両者は同じクロック由来なので **タイムライン方式で十分**。

---

## 2. 座標系変換（TF24 → TouchDesigner）と CHOP 演算

### 2-1. 変換式

| | +X | +Y | +Z |
|---|---|---|---|
| TF24 | 前（front） | 右（right） | 上（up） |
| TouchDesigner | 右 | 上 | 後ろ（カメラ側） |

TouchDesigner の既定カメラは −Z 方向を向くので、**TF24 の「前」= TD の −Z**。

```
X_td =  y_right   (= dir_y_b)
Y_td =  z_up      (= dir_z_b)
Z_td = -x_front   (= -dir_x_b)
```

行列で書くと（行列式 −1: TF24 の左手系 → TD の右手系への変換）:

```
[X]   [ 0  1  0] [x_front]
[Y] = [ 0  0  1] [y_right]
[Z]   [-1  0  0] [z_up   ]
```

確認: 前 `(1,0,0)` → `(0,0,−1)`（画面奥）、右 `(0,1,0)` → `(1,0,0)`、上 `(0,0,1)` → `(0,1,0)`。

> test_track の 2k 平均方向は TF24 で `(-0.93, 0.02, 0.30)` → TD で `(0.02, 0.30, 0.93)`。
> 前方の音源から来た音が **測定点を通過してカメラ側（+Z）へ、やや上向きに** 伝搬していることを表す。
> インテンシティの符号は伝搬方向そのものなので、**絶対に反転しない**こと（変換は上記の軸入れ替えのみ）。

### 2-2. 外力ベクトルの作り方（方法A: Constant CHOP に式を書く・推奨）

**Constant CHOP（`force_2k`）**

| Name | Value（Python 式） |
|---|---|
| `fx` | `op('CSV')['dir_y_2k'] * op('CSV')['magnitude_visual_2k']` |
| `fy` | `op('CSV')['dir_z_2k'] * op('CSV')['magnitude_visual_2k']` |
| `fz` | `-op('CSV')['dir_x_2k'] * op('CSV')['magnitude_visual_2k']` |

→ **Math CHOP（`force_2k_scale`）** で全体のスケールを掛ける:

| ページ / ラベル | 値 |
|---|---|
| Mult-Add / Multiply | `2.0`（外力の強さ。目安 0.5〜4） |

→ **Null CHOP（`F2K`）** で確定。

### 2-3. 外力ベクトルの作り方（方法B: CHOP だけで組む）

```
[CSV] ─► [Select CHOP: sel_dir]  ─► [Expression CHOP: to_td] ─► [Math CHOP: mul_mag] ─► [Math CHOP: scale] ─► [Null: F2K]
                                                                        ▲ input 2
[CSV] ─► [Select CHOP: sel_mag] ─────────────────────────────────────────┘
```

- **Select CHOP `sel_dir`**: Channel Names = `dir_y_2k dir_z_2k dir_x_2k`、Rename From = `dir_y_2k dir_z_2k dir_x_2k`、Rename To = `fx fy fz`（**この順で並べ替える**のがポイント）。
- **Expression CHOP `to_td`**: `fz` だけ符号を反転する。式（チャンネルごとに評価される）:

  ```python
  -me.inputVal if me.chanIndex == 2 else me.inputVal
  ```

- **Select CHOP `sel_mag`**: Channel Names = `magnitude_visual_2k`。
- **Math CHOP `mul_mag`**: Input 1 = `to_td`, Input 2 = `sel_mag`、OP ページの *Combine CHOPs* = **Multiply**。
  入力2 が1チャンネルしかない場合に全チャンネルへ掛かるかはビルドの照合設定に依存するので、
  出力の `fx fy fz` が意図通りかを必ず確認する。合わない場合は方法 A を使う。
- **Math CHOP `scale`**: Mult-Add / Multiply = `2.0`。

---

## 3. particlesGPU へのパラメータマッピング

`particlesGPU` は Palette（*Palette Browser* の Tools / Techniques 系フォルダ）からドラッグして配置する。
パラメータへは **Python 式で CHOP を参照** する（Export より可読性が高く、版差に強い）。

### 3-1. 制御用 CHOP を1つにまとめる（2k 最小構成）

**Constant CHOP（`ctrl_2k`）** → Null CHOP `CTRL2K`

| Name | Value（Python 式） | 意図 |
|---|---|---|
| `fx` | `op('F2K')['fx']` | 外力 X |
| `fy` | `op('F2K')['fy']` | 外力 Y |
| `fz` | `op('F2K')['fz']` | 外力 Z |
| `birth` | `300 + 5000 * op('CSV')['emission_2k']` | ビートで一気に放出、無音時もうっすら残す |
| `turb` | `0.05 + 1.2 * op('CSV')['curl_strength_2k']` | 残響で渦を巻く |
| `drag` | `0.15 + 0.6 * (1 - op('CSV')['emission_2k'])` | ビート直後は滑空、間では減速して漂う |

### 3-2. particlesGPU 側の割り当て（目安）

| particlesGPU のパラメータ（ラベル例） | 式 | 目安レンジ |
|---|---|---|
| **External Force** X / Y / Z | `op('CTRL2K')['fx']` / `['fy']` / `['fz']` | 各 −2〜+2 |
| **Birth Rate**（Particles per second 等） | `op('CTRL2K')['birth']` | 300〜5300 /s |
| **Turbulence**（Amplitude / Strength） | `op('CTRL2K')['turb']` | 0.05〜1.25 |
| **Drag** | `op('CTRL2K')['drag']` | 0.15〜0.75 |
| Life（寿命, 固定） | `2.0` 秒 | 1.5〜3 |
| Max Particles（固定） | `200000` | GPU に応じて |

- Birth Rate が「フレームあたり」の版なら `birth / 60` にする。
- `emission_2k` は 0.15 秒程度で減衰する鋭い山なので、Birth Rate に **Lag/Filter を入れない**（ビート感が鈍る）。
- `direction_change_2k`（0〜1）は、Turbulence の周期（Period / Frequency）や色のフラッシュに使うと方向転換の瞬間が強調できる:
  例 `Turbulence Period = 1.0 - 0.5 * op('CSV')['direction_change_2k']`。
- 発生位置（Emitter / Birth Position）は原点 `(0,0,0)`（＝測定点）。音源側から湧き出させたい場合は
  `-1.5 * 方向ベクトル`（例: X = `-1.5 * op('CSV')['dir_y_2k']`）を発生中心にすると「音が流れ込んで通り抜ける」見え方になる。

ここまでで 2k の拍に合わせてパーティクルが +Z（カメラ側）へ噴き出し、拍間で減速して残響の渦を巻けば成功。

### 3-3. 発展構成 A: 3 系統に分ける（推奨）

帯域ごとに particlesGPU を1つずつ持つ。**Base COMP にまとめて複製**すると管理が楽。

```
/project1
 ├─ CSV（Null CHOP, 共通）
 ├─ band_1k  (Base COMP, custom par: Band = "1k")
 │    ├─ ctrl (Constant CHOP) → CTRL (Null)
 │    └─ particlesGPU1
 ├─ band_2k  (Base COMP, Band = "2k")
 └─ band_4k  (Base COMP, Band = "4k")
```

各 Base COMP にカスタムパラメータ `Band`（Str）と `Forcescale`, `Birthmin`, `Birthmax`, `Turbmax`（Float）を追加し、`ctrl` の式を帯域非依存にする:

| Name | Value（Python 式） |
|---|---|
| `fx` | `op('/project1/CSV')['dir_y_' + parent().par.Band] * op('/project1/CSV')['magnitude_visual_' + parent().par.Band] * parent().par.Forcescale` |
| `fy` | `op('/project1/CSV')['dir_z_' + parent().par.Band] * op('/project1/CSV')['magnitude_visual_' + parent().par.Band] * parent().par.Forcescale` |
| `fz` | `-op('/project1/CSV')['dir_x_' + parent().par.Band] * op('/project1/CSV')['magnitude_visual_' + parent().par.Band] * parent().par.Forcescale` |
| `birth` | `parent().par.Birthmin + parent().par.Birthmax * op('/project1/CSV')['emission_' + parent().par.Band]` |
| `turb` | `0.05 + parent().par.Turbmax * op('/project1/CSV')['curl_strength_' + parent().par.Band]` |
| `drag` | `0.15 + 0.6 * (1 - op('/project1/CSV')['emission_' + parent().par.Band])` |

帯域ごとのキャラクター（目安）:

| 帯域 | 役割 | Forcescale | Birthmin / Birthmax | Turbmax | Life | サイズ | 色（例） |
|---|---|---|---|---|---|---|---|
| `1k` | 骨格: ゆっくり大きく流れる | 1.0 | 200 / 1500 | 0.6 | 3.5 s | 大 | 深い青 `(0.25, 0.45, 1.0)` |
| `2k` | 主役: ビートで噴き出す | 2.0 | 300 / 5000 | 1.2 | 2.0 s | 中 | 琥珀 `(1.0, 0.55, 0.2)` |
| `4k` | アクセント: 細かい火花 | 3.0 | 100 / 4000 | 1.8 | 0.8 s | 小 | 白緑 `(0.8, 1.0, 0.85)` |

- 4k は残響の尾（曲の終わり）で仰角が下がっていく動きを持つ。余韻として下へ沈む火花になる（意図通り）。
- 各系統の出力 TOP を `Composite TOP`（Operation: **Add**）で重ねる。

### 3-4. 発展構成 B: 1 系統に合成する（軽量）

GPU 負荷を抑えたい場合は、gain（1k 0.70 / 2k 1.00 / 4k 0.65）で重み付けして1つの外力にまとめる。

| Name | Value（Python 式） |
|---|---|
| `fx` | `sum(w * op('CSV')['dir_y_' + b] * op('CSV')['magnitude_visual_' + b] for b, w in (('1k', 0.7), ('2k', 1.0), ('4k', 0.65))) / 2.35 * 2.0` |
| `fy` | 同上で `dir_z_` |
| `fz` | 同上で `-dir_x_`（`sum(-w * op('CSV')['dir_x_' + b] * ...)`） |
| `birth` | `300 + 5000 * op('CSV')['global_emission']` |
| `turb` | `0.05 + 1.2 * op('CSV')['global_curl']` |
| `drag` | `0.15 + 0.6 * (1 - op('CSV')['global_activity'])` |

色は「その瞬間に最も強い帯域」で切り替えると帯域感が残る（例: `emission_1k/2k/4k` の最大の帯域の色を `Color` に入れる）。

---

## 4. ポストエフェクトとカメラの基本ルック

### 4-1. ネットワーク図

```
                       ┌──────────────────────────────────────────────┐
                       ▼                                              │
[particlesGPU / Render TOP] ─► [Composite TOP: comp (Add)] ─► [Null TOP: trail] ─► [Bloom TOP] ─► [Level TOP: grade] ─► [Out TOP / Window COMP]
                                     ▲ input 2                        │
[Feedback TOP: fb] ─► [Level TOP: decay] ─► [Transform TOP: drift] ───┘
   (Target TOP = trail)
```

- **Feedback TOP `fb`**: *Target TOP* = `trail`。前フレームの結果を取り出す。
- **Level TOP `decay`**: Opacity（または Brightness）= `0.88 + 0.08 * op('CSV')['global_curl']`
  → 残響が強いほど軌跡が長く残る（0.88〜0.96）。
- **Transform TOP `drift`**: Scale = `1.004`（軌跡がわずかに外へ広がり、流体のように流れる）。
  回転を加えるなら Rotate = `0.15 * op('CSV')['global_curl']`（度）で渦感を強調。
- **Composite TOP `comp`**: Operation = **Add**、Input 1 = 現フレームのパーティクル、Input 2 = `drift`。
- **Bloom TOP**: Threshold ≈ `0.35`、Size/Radius は中程度から。強さ（Intensity 系）を
  `0.6 + 0.8 * op('CSV')['global_emission']` にするとビートで発光が膨らむ。
- **Level TOP `grade`**: Gamma `0.9`、Black Level 少し上げて黒浮きを防ぐなど最終調整。
- `Feedback TOP` を使う TOP は **32-bit float（RGBA）** にしておくと減衰時のバンディングが出にくい（各 TOP の Common ページ *Pixel Format*）。

### 4-2. 自前でレンダリングする場合（Point Sprite MAT / Line MAT）

particlesGPU の内部レンダーではなく、自分のカメラ・マテリアルで描きたい場合の構成:

```
[Geometry COMP: parts]（particlesGPU の位置出力をインスタンス or ポイントとして描画）
   └─ Material: [Point Sprite MAT: sprite]
[Camera COMP: cam] ─┐
[Geometry COMP]  ───┼─► [Render TOP: render] ─► 4-1 の comp へ
（Light 不要: 加算発光）┘
```

particlesGPU が位置データをどの形式（TOP / SOP / POP）で出すかは版で異なる。出力コネクタを確認し、
位置を Geometry COMP のインスタンシング（Instance ページで Translate X/Y/Z に割り当て）に使う。

**Point Sprite MAT `sprite`**

| ラベル | 値 |
|---|---|
| Color Map | 中心が明るい丸（`Ramp TOP` Type=Radial、白→透明） |
| Point Scale / Size | 帯域別に 1k 大・2k 中・4k 小 |
| Common / Blending | **On**、Source = `One`、Destination = `One`（加算合成） |
| Common / Depth Test | **Off**（重なりを全て光らせる） |
| Common / Write Depth | Off |

**Line MAT**（軌跡を線で描く場合）: 同様に加算合成・Depth Test Off。線幅は 1〜2 px、`Feedback TOP` と組み合わせると光の筋になる。

### 4-3. Camera COMP の初期値

測定点（原点）を少し離れた斜め上から見て、**音が奥（−Z: 前方の音源側）から手前（+Z）へ通り抜ける** 流れが横から見える配置。

| ラベル | 値 |
|---|---|
| Translate | `(4, 1.5, 4)` |
| Rotate | `(-15, 45, 0)`（原点を向く） |
| FOV | `45`〜`50` |
| Near / Far | `0.1` / `100` |

- Rotate の代わりに *Look At* に原点の Null COMP を指定してもよい。
- **リスナー視点**（TF24 が置かれた位置からの視界）にしたい場合: Translate `(0, 0, 1.5)`、Rotate `(0, 0, 0)`。
  音が奥から自分に向かって飛んでくる没入型の見え方になる（パーティクルが画面手前で抜けるので Near を小さく）。
- ゆっくりした回り込み: Rotate Y = `45 + 10 * sin(absTime.seconds * 0.1)` 程度。

---

## 5. チェックリスト

- [ ] タイムライン 60 fps / End = CSV 行数 / Real Time On
- [ ] `Audio File In CHOP` = Locked to Timeline、`<name>_stereo.wav`
- [ ] `CSV['frame'] == me.time.frame - 1` が常に成立
- [ ] キックと `emission_2k` の山が一致（ずれたら `Avoffset` で −1〜−3）
- [ ] 外力は `(dir_y, dir_z, -dir_x) × magnitude_visual × scale`（符号反転なし）
- [ ] パイプライン再実行後は Table DAT / Audio File In を Reload
