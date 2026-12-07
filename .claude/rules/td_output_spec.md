# TouchDesigner 出力仕様

## フレーム同期
- サンプリング周波数: 48000 Hz（入力WAVが異なる場合は48kHzへリサンプルまたはエラー通知）
- STFT `hop_length = 800`（60fps = 16.667ms と完全同期。`--fps 30` 指定時は `1600`）
- FFT長は `2048`（窓関数 Hann）とし、帯域ビン積分を行う。
- 畳み込み後の音声長と出力CSVのフレーム数が一致すること。

## 入出力ファイルパス
- 入力楽曲: `data/raw/music/<name>.wav`（`--generate-dummy` オプション時は10秒のテスト音源を自動生成）
- 畳み込み出力: `data/processed/<name>_24ch.wav` および確認用ステレオ `data/processed/<name>_stereo.wav`
- タイムラインCSV: `output/td_timeline/<name>_td_60fps.csv`

## CSV列構成
- 時間軸: `frame`, `time_s`
- 帯域別（`b` = `1k`, `2k`, `4k`）:
  - `dir_x_b`, `dir_y_b`, `dir_z_b`（長さ1.0の単位ベクトル。低強度時は前フレーム方向を保持、初期値 `[-1, 0, 0]`）
  - `magnitude_visual_b`（対数圧縮 $\alpha$: 1k=9, 2k=12, 4k=16、99パーセンタイル基準で0〜1にclip）
  - `emission_b`（ソフトゲート -40dB±6dB × gain [1k:0.70, 2k:1.00, 4k:0.65]）
  - `direction_change_b`（前フレームとの角度差 / 90°、0〜1 clip）
  - `curl_strength_b`（方向変化とゲートから算出する乱流強度、0〜1）
- 全帯域集約: `global_activity`, `global_emission`, `global_curl`
