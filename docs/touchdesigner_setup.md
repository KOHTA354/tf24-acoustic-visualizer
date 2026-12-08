# TouchDesigner 構築手順書 — 部屋ワイヤーフレーム × 白い流体パーティクル

TF24 パイプラインの出力を、**黒背景・白い微細粒子・建築ワイヤーフレーム** のルックで可視化する手順書。
粒子が **音源から放たれ、床・壁で反射し、TF24 を通過して空間に拡散していく** 様子を見せる。

| 入力ファイル | 仕様 |
|---|---|
| `data/processed/<name>_stereo.wav` | 48 kHz / 2ch（test_track: 14.613 s） |
| `output/td_timeline/<name>_td_60fps.csv` | 60 fps / 1行=1フレーム / 26列（test_track: 877 行） |

> **注意**: パラメータは **ラベル名** で示す。内部名・表示名はビルドで異なることがあるので、
> 見つからない場合はパラメータにマウスを乗せて確認すること。GLSL は TouchDesigner 2023 以降（Vulkan / GLSL 4.60）を想定。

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
| Motion | `Drag` | Float | `0.1`（1/s） |
| Motion | `Restitution` | Float | `0.75`（反発係数） |
| Motion | `Diffuse` | Float | `0.35`（反射時の拡散 0〜1） |
| Field | `Curlamp` | Float | `2.5` |
| Field | `Curlfreq` | Float | `0.35`（1/m） |
| Field | `Steerradius` | Float | `1.2`（m） |
| Field | `Steer` | Float | `1.0` |
| Spawn | `Spawnrate` | Float | `3.0`（1/s） |
| Spawn | `Cone` | Float | `65`（度） |
| Spawn | `Srcradius` | Float | `0.15`（m） |
| Spawn | `Streak` | Float | `0.04`（s） |
| Sync | `Avoffset` | Int | `0` |

XYZ 型は内部名が `Srcx`, `Srcy`, `Srcz` のように展開される。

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
| タイムライン | FPS `60` / Start `1` / End = CSV 行数（test_track: `877`）/ **Real Time On** |
| Audio File In CHOP | File = `../data/processed/test_track_stereo.wav`、Play Mode = **Locked to Timeline** |
| Table DAT | File = `../output/td_timeline/test_track_td_60fps.csv` |
| DAT to CHOP | Output = **Channel per Column** / First Row is = **Names** / First Column is = **Values** |
| Constant CHOP `frame_index` | `index` = `me.time.frame - 1 + op('/project1/scene').par.Avoffset` |
| Lookup CHOP | Index Range = `0` 〜 `op('csv_chop').numSamples - 1` |

確認: `op('CSV')['frame']` が常に `me.time.frame - 1` と一致すること。音が映像より遅れて聞こえる場合は `Avoffset` を `-1`〜`-3` にする。
（パスは `.toe` を `td/` に保存した場合の相対パス。パイプライン再実行後は Table DAT / Audio File In を Reload。）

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
                                                                                      ▼
                                                             [GLSL TOP: sim]（Color Buffers = 4）
                                                                   │
              ┌────────────────────┬────────────────────┬──────────┴─────────┐
              ▼                    ▼                    ▼                    ▼
   [Render Select TOP:    [Render Select TOP:   [Render Select TOP:   [Render Select TOP:
      sel_pos  (0)]          sel_vel (1)]          sel_col (2)]          sel_streak (3)]
```

| オペレータ | 設定 |
|---|---|
| `pos_init` | Constant TOP、解像度 **512 × 256**（= 131,072 粒子）、Pixel Format **32-bit float (RGBA)**、Color = `(0, 0, 0)`、**Alpha = `1000`**（年齢が寿命を超えた＝未使用の状態で開始） |
| `vel_init` | 同じ解像度・フォーマット、RGBA = `(0, 0, 0, 0)` |
| `fb_pos` / `fb_vel` | Target TOP = `sel_pos` / `sel_vel`。リセットしたいときは **Reset** をパルス |
| `sim` | GLSL TOP。Output Resolution = Use Input、Pixel Format = **32-bit float (RGBA)**、**# of Color Buffers = 4**、Pixel Shader = 下の `sim_pixel` Text DAT |
| `sel_*` | Render Select TOP。TOP = `sim`、Color Buffer Index = `0` / `1` / `2` / `3` |

GPU が厳しい場合は解像度を **512 × 128**（65,536 粒子）に下げる（シェーダーの変更は不要）。

### 4-2. Uniform（GLSL TOP の Vectors ページ）

| Uniform Name | 値（x, y, z, w） |
|---|---|
| `uTime` | `me.time.seconds` |
| `uDt` | `1/60` |
| `uFrame` | `me.time.frame` |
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

（`scene.par.X` は `op('scene').par.X` の略記。実際には `op('scene').par.Speed` のように書く。）

### 4-3. シェーダー（Text DAT `sim_pixel`）

```glsl
// TF24 particle simulation — GLSL TOP (4 color buffers, 32-bit float RGBA)
// in0: pos (xyz = position [m, TD coords], w = age [s])
// in1: vel (xyz = velocity [m/s], w = reflection flash 0..1)

uniform float uTime;
uniform float uDt;
uniform float uFrame;
uniform vec3  uSrc;
uniform vec3  uMic;
uniform vec4  uHall;     // x,y = hall center (X, Z), z = half width R, w = diagonal wall distance (R+a)/sqrt2
uniform float uCeil;     // ceiling height [m]
uniform vec3  uEmit;     // emission   (1k, 2k, 4k)
uniform vec3  uMag;      // magnitude  (1k, 2k, 4k)
uniform vec3  uCurl;     // curl       (1k, 2k, 4k)
uniform vec3  uDir1k;    // propagation direction at TF24, TD coords, unit
uniform vec3  uDir2k;
uniform vec3  uDir4k;
uniform vec4  uMotion;   // x speed [m/s], y drag [1/s], z restitution, w diffuse
uniform vec4  uField;    // x curl amp, y curl freq [1/m], z steer radius [m], w steer
uniform vec4  uSpawn;    // x spawn rate [1/s], y cone half-angle [deg], z source radius [m], w streak time [s]

layout(location = 0) out vec4 oPos;
layout(location = 1) out vec4 oVel;
layout(location = 2) out vec4 oCol;
layout(location = 3) out vec4 oStreak;

// ---------- random ----------
uint pcg(uint v) {
    uint s = v * 747796405u + 2891336453u;
    uint w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u;
    return (w >> 22u) ^ w;
}
float rnd(uint seed) { return float(pcg(seed)) / 4294967295.0; }

// ---------- octagonal hall: 8 vertical walls (outward normals in XZ) ----------
const vec2 WALL_N[8] = vec2[8](
    vec2( 1.0, 0.0), vec2(-1.0, 0.0), vec2(0.0, 1.0), vec2(0.0, -1.0),
    vec2( 0.70710678,  0.70710678), vec2(-0.70710678,  0.70710678),
    vec2( 0.70710678, -0.70710678), vec2(-0.70710678, -0.70710678));

// ---------- curl noise (curl of a 3-component simplex potential) ----------
float pot(vec3 q, int k) {
    if (k == 0) return TDSimplexNoise(q);
    if (k == 1) return TDSimplexNoise(q + vec3(31.4, 17.7, 5.2));
    return TDSimplexNoise(q + vec3(-11.3, 47.1, 23.9));
}
vec3 curlNoise(vec3 q) {
    const float e = 0.1;
    vec3 dx = vec3(e, 0.0, 0.0), dy = vec3(0.0, e, 0.0), dz = vec3(0.0, 0.0, e);
    float dzdy = pot(q + dy, 2) - pot(q - dy, 2);
    float dydz = pot(q + dz, 1) - pot(q - dz, 1);
    float dxdz = pot(q + dz, 0) - pot(q - dz, 0);
    float dzdx = pot(q + dx, 2) - pot(q - dx, 2);
    float dydx = pot(q + dx, 1) - pot(q - dx, 1);
    float dxdy = pot(q + dy, 0) - pot(q - dy, 0);
    return vec3(dzdy - dydz, dxdz - dzdx, dydx - dxdy) / (2.0 * e);
}

void main() {
    ivec2 px  = ivec2(gl_FragCoord.xy);
    ivec2 res = ivec2(uTDOutputInfo.res.zw);
    uint id = uint(px.y * res.x + px.x);
    uint N  = uint(res.x * res.y);

    // band by particle id: 25% 1k (skeleton), 50% 2k (lead), 25% 4k (accent)
    int band = (id < N / 4u) ? 0 : ((id < (N * 3u) / 4u) ? 1 : 2);
    vec3  dirB  = (band == 0) ? uDir1k : ((band == 1) ? uDir2k : uDir4k);
    float life  = ((band == 0) ? 7.0 : ((band == 1) ? 5.0 : 2.5)) * mix(0.7, 1.3, rnd(id * 7u + 1u));
    float spdK  = (band == 0) ? 0.7 : ((band == 1) ? 1.0 : 1.4);
    float bandA = (band == 0) ? 0.35 : ((band == 1) ? 0.55 : 0.45);

    vec4 P = texelFetch(sTD2DInputs[0], px, 0);
    vec4 V = texelFetch(sTD2DInputs[1], px, 0);
    vec3 p = P.xyz;
    vec3 v = V.xyz;
    float age   = P.w;
    float flash = V.w;
    uint seed = pcg(id ^ pcg(uint(uFrame) + 0x9e3779b9u));

    bool alive = age < life;

    // ---------- spawn: dead particles respawn with probability ∝ emission ----------
    if (!alive) {
        float pSpawn = clamp(uEmit[band] * uSpawn.x * uDt, 0.0, 1.0);
        if (rnd(seed) < pSpawn) {
            vec3 axis = normalize(uMic - uSrc);
            vec3 t1 = normalize(abs(axis.y) < 0.99 ? cross(axis, vec3(0.0, 1.0, 0.0)) : cross(axis, vec3(1.0, 0.0, 0.0)));
            vec3 t2 = cross(axis, t1);
            float ct = mix(1.0, cos(radians(uSpawn.y)), rnd(seed + 11u));
            float st = sqrt(max(0.0, 1.0 - ct * ct));
            float ph = 6.2831853 * rnd(seed + 23u);
            vec3 d = normalize(axis * ct + (t1 * cos(ph) + t2 * sin(ph)) * st);
            vec3 j = vec3(rnd(seed + 31u), rnd(seed + 37u), rnd(seed + 41u)) * 2.0 - 1.0;
            p = uSrc + j * uSpawn.z;
            v = d * uMotion.x * spdK * (0.6 + 0.8 * uMag[band]);
            age = 0.0;
            flash = 0.0;
            alive = true;
        }
    }

    float hit = 0.0;
    if (alive) {
        // curl noise: reverb swirl scales with curl_strength
        vec3 c = curlNoise(p * uField.y + vec3(0.0, 0.0, uTime * 0.15));
        v += c * uField.x * (0.15 + uCurl[band]) * uDt;

        // steer toward the measured propagation direction near TF24
        float dm = length(p - uMic);
        float w = 1.0 - smoothstep(0.0, uField.z, dm);
        w = w * w * uField.w;
        float sp = length(v);
        if (sp > 1e-5 && w > 0.0) {
            float k = clamp(w * uDt * 8.0, 0.0, 1.0);
            v = normalize(mix(v / sp, dirB, k)) * sp;
        }

        // drag + integrate
        v *= exp(-uMotion.y * uDt);
        p += v * uDt;

        // specular reflection on the octagonal walls, floor and ceiling (+ diffuse scatter)
        vec3 nrm = vec3(0.0);   // accumulated inward normal
        for (int i = 0; i < 8; i++) {
            float dist = (i < 4) ? uHall.z : uHall.w;
            float s = dot(p.xz - uHall.xy, WALL_N[i]) - dist;
            if (s > 0.0) {
                vec3 n3 = vec3(WALL_N[i].x, 0.0, WALL_N[i].y);
                p -= 2.0 * s * n3;                                     // mirror back inside
                float vn = dot(v, n3);
                if (vn > 0.0) v -= (1.0 + uMotion.z) * vn * n3;        // v_n -> -restitution * v_n
                nrm -= n3;
                hit = 1.0;
            }
        }
        if (p.y < 0.0)   { p.y = -p.y;               v.y =  abs(v.y) * uMotion.z; nrm.y += 1.0; hit = 1.0; }
        if (p.y > uCeil) { p.y = 2.0 * uCeil - p.y;  v.y = -abs(v.y) * uMotion.z; nrm.y -= 1.0; hit = 1.0; }
        if (hit > 0.0) {
            float s = length(v);
            vec3 r = normalize(vec3(rnd(seed + 53u), rnd(seed + 59u), rnd(seed + 61u)) * 2.0 - 1.0 + 1e-4);
            v = normalize(mix(v / max(s, 1e-5), r, uMotion.w * 0.5)) * s;
            vec3 n = normalize(nrm);
            if (dot(v, n) < 0.0) v = reflect(v, n);   // never scatter back into the wall
            flash = 1.0;
        }
        flash *= exp(-uDt / 0.35);
        age += uDt;
    }

    // ---------- appearance ----------
    float sp = length(v);
    float a = 0.0;
    if (alive) {
        float x = clamp(age / life, 0.0, 1.0);
        float fade = smoothstep(0.0, 0.08, x) * (1.0 - smoothstep(0.55, 1.0, x));
        float near = smoothstep(0.3, 1.5, length(p - uSrc));     // keep the source from blowing out
        float spdA = clamp(sp / (uMotion.x * 0.8), 0.0, 1.0);     // slow = faint
        a = near * fade * (bandA * (0.15 + 0.85 * spdA) + 0.5 * flash);
    }

    oPos    = TDOutputSwizzle(vec4(p, age));
    oVel    = TDOutputSwizzle(vec4(v, flash));
    oCol    = TDOutputSwizzle(vec4(vec3(1.0), clamp(a, 0.0, 1.0)));
    oStreak = TDOutputSwizzle(vec4(sp > 1e-5 ? v / sp : vec3(0.0, 0.0, 1.0), alive ? sp * uSpawn.w : 0.0));
}
```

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
[Geometry COMP: geo_room]     Script SOP（八角柱の稜線） + Wireframe MAT
[Geometry COMP: geo_floor]    Script SOP（八角形に収めた 1 m グリッド）+ Wireframe MAT（薄く）
[Geometry COMP: geo_markers]  音源・TF24・直接音/床反射の経路 + Wireframe / Constant MAT
[Geometry COMP: geo_points]   Sphere SOP（極小）を sel_pos でインスタンス + Constant MAT（加算）
[Geometry COMP: geo_streaks]  Line SOP を sel_pos / sel_streak でインスタンス + Constant MAT（加算）
[Camera COMP: cam] + [Null COMP: target]
                    ▼
[Render TOP: render]  1920×1080, Antialias 8x, Pixel Format 16-bit float, 背景 黒(α=1)
```

### 5-2. 部屋（建築ワイヤーフレーム）

八角形は標準の SOP では作りにくいので、`Script SOP` で `scene` の値から稜線を生成する。
寸法を変えるとホールの形・グリッド・シェーダーの反射面がすべて連動する。

**geo_room / hall_sop**（Script SOP。Callbacks DAT に以下を書く）:

```python
# hall_sop_callbacks — octagonal hall wireframe (floor + ceiling outlines + 8 vertical edges)
def octagon(sc):
    cx, cz = sc.par.Hallcx.eval(), sc.par.Hallcz.eval()
    R, a = sc.par.Hallr.eval(), sc.par.Halla.eval()
    uv = [(-a, -R), (a, -R), (R, -a), (R, a), (a, R), (-a, R), (-R, a), (-R, -a)]
    return [(cx + u, cz + w) for u, w in uv]

def line(scriptOp, pts, closed):
    poly = scriptOp.appendPoly(len(pts), closed=closed, addPoints=True)
    for i, p in enumerate(pts):
        poly[i].point.P = p

def onCook(scriptOp):
    scriptOp.clear()
    sc = op('/project1/scene')
    H = sc.par.Ceiling.eval()
    ring = octagon(sc)
    line(scriptOp, [(x, 0.0, z) for x, z in ring], True)   # floor outline
    line(scriptOp, [(x, H, z) for x, z in ring], True)     # ceiling outline
    for x, z in ring:                                       # vertical edges
        line(scriptOp, [(x, 0.0, z), (x, H, z)], False)
    return
```

`Wireframe MAT`: Color `(1, 1, 1)`、Alpha `0.35`、線幅 `1`、Blending On。

**geo_floor / floor_grid_sop**（Script SOP）: 1 m 間隔の格子を八角形の内側だけに引く。
ホール中心からの局所座標 `(u, w)` で、八角形の内側は `|u| ≤ R`, `|w| ≤ R`, `|u| + |w| ≤ R + a`。

```python
# floor_grid_sop_callbacks — 1 m grid clipped to the octagon
def onCook(scriptOp):
    scriptOp.clear()
    sc = op('/project1/scene')
    cx, cz = sc.par.Hallcx.eval(), sc.par.Hallcz.eval()
    R, a = sc.par.Hallr.eval(), sc.par.Halla.eval()
    g = -int(R)
    while g <= int(R):
        half = min(R, R + a - abs(g))
        for p0, p1 in (((cx + g, 0, cz - half), (cx + g, 0, cz + half)),
                       ((cx - half, 0, cz + g), (cx + half, 0, cz + g))):
            poly = scriptOp.appendPoly(2, closed=False, addPoints=True)
            poly[0].point.P = p0
            poly[1].point.P = p1
        g += 1
    return
```

→ `Wireframe MAT` Alpha `0.08`。床反射の「床」が読める最小限の濃さにする。
（`scene` の値を変えたら Script SOP を再クックさせる。自動にしたい場合は Script SOP の Setup で `scene` のパラメータを参照させる。）

### 5-3. マーカー（音源・TF24・経路）

| 要素 | 構成 | 値 |
|---|---|---|
| 音源 | `Sphere SOP` 半径 `0.12`、Rows 6 / Cols 8、Wireframe MAT α `0.8` | Translate = `Src`、Uniform Scale = `1 + 1.5 * op('CTRL')['emit2k']`（拍で脈動） |
| TF24 | `Sphere SOP` 半径 `0.10`、**Rows 5 / Cols 8**（緯度 ±45°・0° の3リング × 8 方位 ≒ 実機の 24ch 配置） | Translate = `Mic` |
| 実測ベクトル | `Line SOP`: Point 1 = `Mic`、Point 2 = `Mic + 1.2 × dir2k` | Constant MAT α `0.9`。今この瞬間の伝搬方向を示す針 |
| 直接音の経路 | `Line SOP`: `Src` → `Mic` | α `0.15` |
| 床反射の経路 | `Add SOP` で3点の開いたポリライン `Src` → `Q` → `Mic` | α `0.15` |

床反射点 `Q` は、音源を床で鏡映した点 `S' = (Sx, −Sy, Sz)` と `Mic` を結ぶ線が Y=0 と交わる点:

```
t = Sy / (Sy + My)
Q = S' + (Mic − S') × t        → Q = (Sx + (Mx − Sx)·t, 0, Sz + (Mz − Sz)·t)
```

現在の値（音源・TF24 とも高さ 1.2 m）では `t = 0.5`、`Q = (0, 0, −4.0)`（音源と TF24 のちょうど中間の床）。
音源の高さが分かれば `Q` は自動で移動する（Add SOP の点を上式の Python 式で書いておく）。

### 5-4. 粒子（点）

**geo_points**:

| ページ / ラベル | 値 |
|---|---|
| SOP | `Sphere SOP` 半径 `1`、Rows `3` / Cols `4`（極小なので低ポリで十分） |
| Instance / Instancing | On |
| Instance OP | `sel_pos`、Translate X / Y / Z = `r` / `g` / `b` |
| Uniform Scale（Xform ページ） | `0.008`（直径 1.6 cm ≒ 全景カメラ（約 29 m）で約1ピクセル） |
| Instance Color（Instance 2 ページ） | Color OP = `sel_col`、R / G / B / A = `r` / `g` / `b` / `a` |
| Material | `Constant MAT`: Color `(1, 1, 1)`、**Blending On**（Source Color = `Source Alpha`、Destination Color = `One`）、**Depth Test Off**、**Write Depth Off** |

### 5-5. 風の筋（ストリームライン）

**geo_streaks**: 各粒子の後ろに、速度に比例した長さの細い線を描く。

| ページ / ラベル | 値 |
|---|---|
| SOP | `Line SOP` Point 1 = `(0, 0, 0)`、Point 2 = `(0, 0, -1)`、Divisions `1` |
| Instance OP | `sel_pos`（Translate = `r g b`） |
| Rotate To（Instance ページ） | Rotate To OP = `sel_streak`、X / Y / Z = `r` / `g` / `b`（**+Z 軸を速度方向へ向ける**） |
| Scale Z | `sel_streak` の `a`（= 速度 × `Streak` 秒。6.5 m/s で 26 cm） |
| Instance Color | `sel_col` の `r g b a` |
| Material | `Constant MAT`（geo_points と同じ加算設定）。線幅を変えたい場合は `Line MAT` |

`Line SOP` の Point 2 を **−Z** にしているのは、Rotate To で +Z を進行方向に向けたとき、線が粒子の **後方** に伸びるようにするため。

### 5-6. カメラ（Camera COMP）

`Null COMP: target` をホールの中心 `(0.5, 4, 0)` に置き、Camera の **Look At = target** にすると、Translate を変えるだけで構図を切り替えられる。

| プリセット | 見せたいもの | Translate | Rotate（Look At を使わない場合） | FOV |
|---|---|---|---|---|
| A. 全景（3/4） | ホール全体・波面の広がり | `(20, 14, 18)` | `(-20.6, 47.3, 0)` | `40` |
| B. 断面（側面） | **床反射**: 音源→床→TF24 | `(30, 4, -2)` | `(0, 90, 0)`（画面右 = 前方） | `40` |
| C. 平面（真上） | **壁反射**: 八角形の各壁 | `(0.5, 40, 0)` | `(-90, 0, 0)`（画面上 = 前方） | `40` |

断面カメラ B はホールの外（X = 30）から見るので、手前の壁の稜線が重なる。気になる場合は `Near` を `20` 程度にして手前半分を切る（断面図のように見える）。

Near / Far = `0.1` / `100`。カメラワークは `Switch CHOP` などでプリセット間を補間するとよい。
ゆっくり回り込むなら Rotate Y = `50.4 + 8 * sin(absTime.seconds * 0.05)`。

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
| `decay` | Level TOP、Brightness = `0.82 + 0.10 * op('CSV')['global_curl']`、Black Level `0.004` | 残響が強いほど軌跡が長く残る（0.82〜0.92）。Black Level で尾の底を切り、残像を消し切る |
| `fb` | Feedback TOP、Target TOP = `trail` | |
| Bloom TOP | Threshold `0.8`、強さ `0.25`、半径は小 | 反射の `flash` だけが淡く滲む程度。白飛びさせない |
| `grade` | Level TOP、Gamma `0.9` | 最終調整 |

フィードバック系の TOP はすべて **16-bit float 以上**（Common ページ Pixel Format）にして、減衰のバンディングを防ぐ。
カメラが動くと残像が「流れ」になる。止めて使う場合は、Brightness を少し下げると線が締まる。

---

## 7. 調整ガイド（症状 → 調整するパラメータ）

| 症状 | 調整 |
|---|---|
| まだ塊っぽい・白い | `Spawnrate` を下げる（3 → 1.5）、シェーダーの `bandA` を下げる、点の Uniform Scale を `0.004` に |
| 粒子が少なく寂しい | `Spawnrate` を上げる（〜6）、または GLSL の解像度を 1024 × 256 に |
| 床反射が見えにくい | カメラ B に切り替える（Near で手前を切る）、`Restitution` を上げる（0.75 → 0.9） |
| 壁まで届かない | `Speed` を上げる（6.5 → 8）/ `Drag` を下げる（0.1 → 0.05）/ 寿命（シェーダー内 `life`）を延ばす / `Cone` を広げる（65 → 80°） |
| 壁に届くが反射が分からない | `Diffuse` を下げる（0.35 → 0.15、鏡面寄り）、`flash` の係数（シェーダー末尾の `0.5 * flash`）を上げる |
| 流体感が弱い | `Curlamp` を上げる（2.5 → 4）、`Curlfreq` を下げる（大きな渦）／上げる（細かい渦） |
| TF24 での曲がりが分からない | `Steerradius` を広げる（1.2 → 2.0）、`Steer` を上げる |
| 残像が長すぎる | `decay` の Brightness を下げる |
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
- [ ] GLSL TOP: 32-bit float、Color Buffers = 4、`pos_init` の Alpha = 1000
- [ ] 点・筋の Constant MAT が加算（Src Alpha / One）・Depth Test Off
- [ ] 残像は Composite **Maximum** ＋ Level 減衰（加算にしない）
- [ ] 断面カメラで「音源 → 床 → TF24」、平面カメラで「壁での反射」が見える
