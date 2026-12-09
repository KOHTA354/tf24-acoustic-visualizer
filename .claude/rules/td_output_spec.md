# TouchDesigner 出力仕様

## フレーム同期
- サンプリング周波数: 48000 Hz（入力WAVが異なる場合は48kHzへリサンプルまたはエラー通知）
- STFT `hop_length = 800`（60fps = 16.667ms と完全同期。`--fps 30` 指定時は `1600`）
- FFT長は `2048`（窓関数 Hann）とし、帯域ビン積分を行う。
- 畳み込み後の音声長と出力CSVのフレーム数が一致すること。
- IR の直接音到達遅延（全チャンネルのエネルギー和 `Σ ir²` が最大のサンプル位置。実測 IR で 960 samples = 20 ms）を自動検出し、
  畳み込み後の信号の先頭からその分をトリミングしてから WAV 書き出し・STFT を行う。これで CSV のフレーム k（中心 = 原音サンプル `k·hop`）が
  原音の同じ時刻に揃い、`Avoffset = 0` で原音のアタックと粒子の発生が同じフレームになる。

## 入出力ファイルパス
- 入力楽曲: `data/raw/music/<name>.wav`（`--generate-dummy` オプション時は10秒のテスト音源を自動生成）
- 畳み込み出力: `data/processed/<name>_24ch.wav` および確認用ステレオ `data/processed/<name>_stereo.wav`
- タイムラインCSV: `output/td_timeline/<name>_td_60fps.csv`

## CSV列構成
- 時間軸: `frame`, `time_s`
- 帯域別（`b` = `1k`, `2k`, `4k`）:
  - `dir_x_b`, `dir_y_b`, `dir_z_b`（長さ1.0の単位ベクトル。低強度時は前フレーム方向を保持、初期値 `[-1, 0, 0]`。下記「方向ベクトル」参照）
  - `magnitude_visual_b`（対数圧縮 $\alpha$: 1k=9, 2k=12, 4k=16、99パーセンタイル基準で0〜1にclip）
  - `emission_b`（ビート連動。下記「emission」参照、0〜1）
  - `direction_change_b`（出力方向ベクトルの前フレームとの角度差 / 6°、0〜1 clip。6° = 1フレーム最大回転角なので、最大回転時にちょうど 1.0）
  - `curl_strength_b`（方向変化と残響から算出する乱流強度。下記「curl_strength」参照、0〜1）
- 全帯域集約:
  - `global_activity` = gain 重み付き平均（magnitude_visual）
  - `global_emission` = 帯域最大（emission）
  - `global_curl` = gain 重み付き平均（curl_strength）

## 特徴量の算出式（アート表現優先）
記号: `v_raw` = 帯域ビン積分ベクトル、`v` = `EMA_λ(v_raw)`（λ: 1k=0.92, 2k=0.86, 4k=0.76）、
`EMA_a(x)[t] = a·EMA[t-1] + (1-a)·x[t]`、`pXX(·)` = 曲全体の XX パーセンタイル（参照値として使用）。

### ソフトゲート
- `level_db = 10·log10(|v| / p99(|v|))`
- `gate = smoothstep((level_db − (−30 − 6)) / 12)`（-30dB ± 6dB）
- `gate > 0` のフレームのみ方向を更新（それ以外は前フレーム方向を保持）

### emission（強弱＋立ち上がりでビート連動）
- `L = log1p(α·|v_raw| / p99(|v_raw|)) / log1p(α)`（平滑化**前**の帯域レベル）
- `flux = clip(max(EMA_0.5(L) − EMA_0.9(L), 0) / p99(flux), 0, 1)`
- `onset[t] = max(flux[t], onset[t-1] · exp(−1 / (fps · 0.15)))`（約0.15秒で減衰）
- `emission = gain · gate · clip(0.6 · magnitude_visual^1.5 + 0.9 · onset, 0, 1)`
  - gain: 1k=0.70, 2k=1.00, 4k=0.65

### curl_strength（方向変化＋残響の渦）
- `dc_n = clip(direction_change / p95(direction_change | gate > 0.5), 0, 1)`
- `rev = clip(max(EMA_0.9(L) − EMA_0.5(L), 0) / p95(·), 0, 1)`（レベル減衰区間 = 残響）
- `curl_raw = EMA_λ(gate · (0.5 · dc_n + 0.5 · rev))`
- `curl_strength = clip(curl_raw / p98(curl_raw), 0, 1) ^ 1.3`（ビートの合間の残響で際立たせる）

### 方向ベクトル（揺らぎ誇張＋時間補間）
1. `u = v / |v|`（平滑化**後**のベクトル成分から算出。角度の平均はしない）
2. 平均方向 `m = normalize(EMA_0.995(u))`（約3秒で追従）
3. 揺らぎ誇張: `u' = normalize((u·m)m + k·(u − (u·m)m))`、k: 1k=3.0, 2k=4.0, 4k=3.0
   - 平均方向側の成分を保つため伝搬方向の符号は反転しない
4. 時間補間: 前フレーム方向から `u'` へ大円上で `min(0.4 · θ, 6°)` だけ回転（θ = 両者の角度差）
