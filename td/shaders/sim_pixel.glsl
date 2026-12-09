// TF24 particle simulation — GLSL TOP pixel shader
//
// GLSL TOP settings (set by build_network.py):
//   # of Color Buffers = 5, Pixel Format = 32-bit float (RGBA), Output Resolution = Use Input
//   input 0: previous positions  (xyz = position [m, TD coords], w = 0 dead / 1 + age [s] alive)
//   input 1: previous velocities (xyz = velocity [m/s], w = reflection flash 0..1)
//   input 2: previous wall hits  (xyz = last reflection point [m], w = hit energy 0..1, decays over uWall.x s)
// Outputs:
//   fragColor[0] position, fragColor[1] velocity,
//   fragColor[2] colour (rgb white, a = alpha), fragColor[3] streak (xyz = unit dir, w = length [m]),
//   fragColor[4] wall hit (drawn by hits_vertex.glsl: the hall outline appears where sound reflects)
//
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform float uDt;
uniform float uFrame;
uniform float uTime;
uniform vec3  uSrc;
uniform vec3  uMic;
uniform vec4  uHall;     // x,y = hall centre (X, Z); z = half width R; w = diagonal wall distance (R + a) / sqrt(2)
uniform float uCeil;     // ceiling height [m]
uniform vec3  uEmit;     // emission   (1k, 2k, 4k)
uniform vec3  uMag;      // magnitude  (1k, 2k, 4k)
uniform vec3  uCurl;     // curl       (1k, 2k, 4k)
uniform vec3  uDir1k;    // propagation direction at TF24, TD coords, unit length
uniform vec3  uDir2k;
uniform vec3  uDir4k;
uniform vec4  uMotion;   // x speed [m/s], y drag [1/s], z restitution, w diffuse 0..1
uniform vec4  uField;    // x curl amplitude, y curl frequency [1/m], z steer radius [m], w steer strength
uniform vec4  uSpawn;    // x spawn rate [1/s], y cone half-angle [deg], z source radius [m], w streak time [s]
uniform vec4  uDyn;      // x life scale, y brightness floor at silence 0..1, z level gamma, w attack flash gain
uniform vec4  uKick;     // xyz attack kick 0..1 (1k, 2k, 4k: emission minus its lagged copy), w kick speed boost
uniform vec4  uOpen;     // x opening lift 1 -> 0 (first seconds of the timeline), y brightness floor and z exposure
                         // gain while lifted, w minimum wall-hit energy (quiet passages still trace the hall)
uniform vec2  uLoud;     // x loudness of the audio being played 0..1, y how much it drives exposure 0..1
uniform vec2  uFlash;    // x attack flash age [s]: only particles born within ~this time flash (no whole-hall strobe)
uniform vec2  uWall;     // x wall-hit hold time [s] (glow decay), y unused
uniform vec4  uWarm;     // x Prewarm on the first timeline frame (0 otherwise): dead particles start pre-aged, so
                         // playback (and every loop) opens on a filled hall instead of an empty one;
                         // yzw = the track's mean emission (1k, 2k, 4k): the first CSV rows are still ~0

layout(location = 0) out vec4 fragColor[TD_NUM_COLOR_BUFFERS];

// ---------- helpers ----------
uint pcg(uint v) {
    uint s = v * 747796405u + 2891336453u;
    uint w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u;
    return (w >> 22u) ^ w;
}

float rnd(uint seed) {
    return float(pcg(seed)) / 4294967295.0;
}

float pick(vec3 v, int b) {
    return (b == 0) ? v.x : ((b == 1) ? v.y : v.z);
}

// global exposure: follows the loudness of the audio being played; scaled up (not floored) during the opening
// lift, so the beat keeps the same loud / quiet ratio while the hall is already readable
float exposure() {
    return mix(1.0 - uLoud.y, 1.0, uLoud.x) * mix(1.0, uOpen.z, uOpen.x);
}

float potential(vec3 q, int k) {
    if (k == 0) return TDSimplexNoise(q);
    if (k == 1) return TDSimplexNoise(q + vec3(31.4, 17.7, 5.2));
    return TDSimplexNoise(q + vec3(-11.3, 47.1, 23.9));
}

// curl of a 3-component simplex potential (divergence-free flow)
vec3 curlNoise(vec3 q) {
    const float e = 0.1;
    vec3 dx = vec3(e, 0.0, 0.0);
    vec3 dy = vec3(0.0, e, 0.0);
    vec3 dz = vec3(0.0, 0.0, e);
    float dzdy = potential(q + dy, 2) - potential(q - dy, 2);
    float dydz = potential(q + dz, 1) - potential(q - dz, 1);
    float dxdz = potential(q + dz, 0) - potential(q - dz, 0);
    float dzdx = potential(q + dx, 2) - potential(q - dx, 2);
    float dydx = potential(q + dx, 1) - potential(q - dx, 1);
    float dxdy = potential(q + dy, 0) - potential(q - dy, 0);
    return vec3(dzdy - dydz, dxdz - dzdx, dydx - dxdy) / (2.0 * e);
}

// outward normals of the 8 vertical walls of the octagonal hall (XZ plane)
vec2 wallNormal(int i) {
    const float h = 0.70710678;
    if (i == 0) return vec2( 1.0, 0.0);
    if (i == 1) return vec2(-1.0, 0.0);
    if (i == 2) return vec2( 0.0, 1.0);
    if (i == 3) return vec2( 0.0,-1.0);
    if (i == 4) return vec2(  h,   h);
    if (i == 5) return vec2( -h,   h);
    if (i == 6) return vec2(  h,  -h);
    return vec2(-h, -h);
}

void main() {
    ivec2 px  = ivec2(gl_FragCoord.xy);
    ivec2 res = ivec2(uTDOutputInfo.res.zw);
    uint id = uint(px.y * res.x + px.x);
    uint N  = uint(res.x * res.y);

    // band by particle id: 25% 1k (skeleton), 50% 2k (lead), 25% 4k (accent)
    int band = (id < N / 4u) ? 0 : ((id < (N * 3u) / 4u) ? 1 : 2);
    vec3  dirB  = (band == 0) ? uDir1k : ((band == 1) ? uDir2k : uDir4k);
    float life  = ((band == 0) ? 7.0 : ((band == 1) ? 5.0 : 2.5)) * uDyn.x * mix(0.7, 1.3, rnd(id * 7u + 1u));
    float kick  = pick(uKick.xyz, band);
    float spdK  = (band == 0) ? 0.7 : ((band == 1) ? 1.0 : 1.4);
    float bandA = (band == 0) ? 0.35 : ((band == 1) ? 0.55 : 0.45);

    vec4 P = texelFetch(sTD2DInputs[0], px, 0);
    vec4 V = texelFetch(sTD2DInputs[1], px, 0);
    vec3 p = P.xyz;
    vec3 v = V.xyz;
    bool alive = P.w > 0.5;
    float age = alive ? P.w - 1.0 : 0.0;
    float flash = V.w;
    vec4 H = texelFetch(sTD2DInputs[2], px, 0);
    H.w *= exp(-uDt / max(uWall.x, 1e-3));   // the reflection glow fades out when sound stops
    uint seed = pcg(id ^ pcg(uint(uFrame) + 2654435769u));

    // ---------- spawn: dead particles respawn with probability ∝ emission ----------
    // warm start: with spawn rate q = emission * rate [1/s] and life L, the steady state has q L / (1 + q L) of the
    // particles alive at uniformly spread ages; revive that share now and fly them ballistically (drag, no curl)
    float qL = pick(uWarm.yzw, band) * uSpawn.x * life;
    bool warm = !alive && uWarm.x > 0.0;
    if (!alive) {
        float pSpawn = warm ? uWarm.x * qL / (1.0 + qL) : clamp(pick(uEmit, band) * uSpawn.x * uDt, 0.0, 1.0);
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
            v = d * uMotion.x * spdK * (0.6 + 0.8 * pick(uMag, band)) * (1.0 + uKick.w * kick);  // attacks fly faster
            if (warm) v = d * uMotion.x * spdK * (0.6 + 0.8 * pick(uWarm.yzw, band));
            age = 0.0;
            flash = 0.0;
            alive = true;
            if (warm) {   // pre-aged: where a particle born `age` seconds ago would be (the walls below mirror it back)
                age = rnd(seed + 67u) * life * 0.95;
                float dragK = max(uMotion.y, 1e-3);
                p += v * (1.0 - exp(-dragK * age)) / dragK;
                v *= exp(-dragK * age);
            }
        }
    }

    if (alive) {
        // curl noise: reverb swirl scales with curl_strength
        vec3 c = curlNoise(p * uField.y + vec3(0.0, 0.0, uTime * 0.15));
        v += c * uField.x * (0.15 + pick(uCurl, band)) * uDt;

        // steer toward the measured propagation direction near TF24
        float dm = length(p - uMic);
        float w = 1.0 - smoothstep(0.0, uField.z, dm);
        w = w * w * uField.w;
        float sp0 = length(v);
        if (sp0 > 1e-5 && w > 0.0) {
            float k = clamp(w * uDt * 8.0, 0.0, 1.0);
            v = normalize(mix(v / sp0, dirB, k)) * sp0;
        }

        // drag + integrate
        v *= exp(-uMotion.y * uDt);
        p += v * uDt;

        // specular reflection on the octagonal walls, floor and ceiling (+ diffuse scatter)
        float hit = 0.0;
        vec3 nrm = vec3(0.0);   // accumulated inward normal
        for (int i = 0; i < 8; i++) {
            vec2 n2 = wallNormal(i);
            float dist = (i < 4) ? uHall.z : uHall.w;
            float s = dot(p.xz - uHall.xy, n2) - dist;
            if (s > 0.0) {
                vec3 n3 = vec3(n2.x, 0.0, n2.y);
                p -= 2.0 * s * n3;                                  // mirror back inside
                float vn = dot(v, n3);
                if (vn > 0.0) v -= (1.0 + uMotion.z) * vn * n3;     // v_n -> -restitution * v_n
                nrm -= n3;
                hit = 1.0;
            }
        }
        if (p.y < 0.0)   { p.y = -p.y;              v.y =  abs(v.y) * uMotion.z; nrm.y += 1.0; hit = 1.0; }
        if (p.y > uCeil) { p.y = 2.0 * uCeil - p.y; v.y = -abs(v.y) * uMotion.z; nrm.y -= 1.0; hit = 1.0; }

        if (hit > 0.0) {
            float s = length(v);
            vec3 r = normalize(vec3(rnd(seed + 53u), rnd(seed + 59u), rnd(seed + 61u)) * 2.0 - 1.0 + 1e-4);
            v = normalize(mix(v / max(s, 1e-5), r, uMotion.w * 0.5)) * s;
            if (length(nrm) > 0.0) {
                vec3 n = normalize(nrm);
                if (dot(v, n) < 0.0) v = reflect(v, n);   // never scatter back into the wall
            }
            flash = 1.0;
            // remember the reflection point; energy follows the band level and what the speakers play
            float e = max((0.35 + 0.65 * pick(uMag, band)) * exposure(), uOpen.w);
            H = vec4(p, max(H.w, clamp(e, 0.0, 1.0)));
        }
        flash *= exp(-uDt / 0.35);
        age += uDt;
        if (age >= life) alive = false;
    }

    // ---------- appearance ----------
    float sp = length(v);
    float a = 0.0;
    if (alive) {
        float x = clamp(age / life, 0.0, 1.0);
        float fade = smoothstep(0.0, 0.08, x) * (1.0 - smoothstep(0.55, 1.0, x));
        float near = smoothstep(0.3, 1.5, length(p - uSrc));     // keep the source from blowing out
        float spdA = clamp(sp / (uMotion.x * 0.8), 0.0, 1.0);     // slow = faint
        // brightness follows the band level (silence -> uDyn.y) and flashes on attacks
        float lfloor = max(uDyn.y, uOpen.x * uOpen.y);
        float level = mix(lfloor, 1.0, pow(clamp(pick(uMag, band), 0.0, 1.0), uDyn.z));
        level *= exposure();   // global exposure follows what the speakers play (lifted at the opening)
        // the attack flash lights only the particles the attack just emitted (age ~ 0): the beat bursts out of
        // the source instead of the whole hall flashing at once
        float fresh = exp(-age / max(uFlash.x, 1e-3));
        a = near * fade * (bandA * (0.15 + 0.85 * spdA) + 0.5 * flash) * level * (1.0 + uDyn.w * kick * fresh);
    } else {
        v = vec3(0.0);
        flash = 0.0;
    }

    fragColor[0] = TDOutputSwizzle(vec4(p, alive ? 1.0 + age : 0.0));
    fragColor[1] = TDOutputSwizzle(vec4(v, flash));
    fragColor[2] = TDOutputSwizzle(vec4(vec3(1.0), clamp(a, 0.0, 1.0)));
    fragColor[3] = TDOutputSwizzle(vec4(sp > 1e-5 ? v / sp : vec3(0.0, 0.0, 1.0), alive ? sp * uSpawn.w : 0.0));
    fragColor[4] = TDOutputSwizzle(H);
}
