// TF24 wall-hit strokes — GLSL MAT vertex shader
//
// Each particle remembers where it last bounced off a wall / the floor / the ceiling (sim colour buffer 4:
// xyz = hit position, w = hit energy that decays over Wallhold seconds). Each hit is drawn as a short stroke
// lying ON the surface it hit, so the outline of the hall appears where sound is reflecting:
//   8 walls        -> horizontal stroke along the wall (traces the octagon)
//   floor, ceiling -> stroke along the circle around the hall centre (rings spreading on the floor)
// The strokes are rendered in their own pass (render_hits) with a longer afterglow than the particle trails.
// Geometry: Line SOP with 3 points from (-0.5, 0, 0) to (0.5, 0, 0) (bright middle, transparent ends),
// instanced once per particle from sel_hit. Samplers page: sHit = sel_hit.
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sHit;
uniform float uHitA;      // Wallglow: brightness of a fresh hit
uniform vec3  uStroke;    // x Wallstroke: stroke length [m] at full energy; y Floorglow: floor / ceiling weight (walls = 1);
                          // z Grazefade: floor / ceiling strokes fade out when seen closer to edge-on than this |cos|
uniform vec4  uHall;      // x,y = hall centre (X, Z); z = half width R; w = diagonal wall distance (R + a) / sqrt(2)
uniform float uCeil;      // ceiling height [m]

// distance fog: elements beyond the TF24 (seen from the camera) sink into the dark; height fog darkens the floor side.
// uFog.xyz = TF24 position, uFog.w = amount 0..1; uFogR = depth range [m] (hall half width);
// uFogH.x = height fog amount 0..1, uFogH.y = height [m] above which there is no height fog
uniform vec4  uFog;
uniform float uFogR;
uniform vec2  uFogH;
uniform vec2  uNear;      // interior view only: x = near fade distance [m] (dark below x / 3), y = interior weight 0..1

float fogFactor(vec4 worldPos) {
    vec3 eye = uTDMats[TDCameraIndex()].camInverse[3].xyz;   // camera position in world space
    float d  = distance(worldPos.xyz, eye);
    float dc = distance(uFog.xyz, eye);
    float t  = (d - dc) / max(uFogR, 1e-3);           // -1 near side of the hall, +1 far side
    float depth  = 1.0 - uFog.w * smoothstep(-0.6, 1.0, t);
    float height = 1.0 - uFogH.x * (1.0 - smoothstep(0.0, max(uFogH.y, 1e-3), worldPos.y));
    float near = smoothstep(uNear.x / 3.0, max(uNear.x, 1e-3), d);   // elements right in front of the eye
    return depth * height * mix(1.0, near, uNear.y);
}

vec2 wallNormal(int i) {   // same order as sim_pixel.glsl: 4 axis walls, then 4 diagonal walls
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

// unit tangent of the surface nearest to p (the one the particle bounced off); w = 1 wall, 0 floor / ceiling
vec4 surfaceTangent(vec3 p) {
    vec2 q = p.xz - uHall.xy;
    float best = p.y;                                     // floor
    vec3 tng = vec3(0.0);
    bool onFloor = true;
    if (uCeil - p.y < best) best = uCeil - p.y;           // ceiling
    for (int i = 0; i < 8; i++) {
        vec2 n = wallNormal(i);
        float gap = ((i < 4) ? uHall.z : uHall.w) - dot(q, n);
        if (gap < best) { best = gap; tng = vec3(-n.y, 0.0, n.x); onFloor = false; }
    }
    if (onFloor) {                                           // floor / ceiling: around the hall centre
        float r = length(q);
        tng = (r > 1e-3) ? vec3(-q.y, 0.0, q.x) / r : vec3(1.0, 0.0, 0.0);
    }
    return vec4(tng, onFloor ? 0.0 : 1.0);
}

out Vertex {
    vec4 color;
} oVert;

void main() {
    int id = TDInstanceID();
    ivec2 size = textureSize(sHit, 0);
    vec4 h = texelFetch(sHit, ivec2(id % size.x, id / size.x), 0);

    vec4 st = surfaceTangent(h.xyz);
    vec3 wp = h.xyz + st.xyz * (P.x * uStroke.x * (0.4 + 0.6 * h.w));
    gl_Position = TDWorldToProj(vec4(wp, 1.0));
    float a = uHitA * h.w * mix(uStroke.y, 1.0, st.w);   // the walls carry the octagon outline
    if (a <= 0.002) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);   // no recent hit: push outside the clip volume
    }
    // floor / ceiling seen nearly edge-on (low camera): every stroke would pile up on one line -> a bright band.
    // Fade them by how squarely the camera sees the plane (walls keep their strokes: they draw the outline).
    vec3 eye = uTDMats[TDCameraIndex()].camInverse[3].xyz;
    float facing = abs(normalize(eye - wp).y);
    a *= mix(smoothstep(0.25 * uStroke.z, uStroke.z, facing), 1.0, st.w);
    float taper = 1.0 - 2.0 * abs(P.x);           // 1 in the middle, 0 at both ends
    oVert.color = vec4(1.0, 1.0, 1.0, a * taper * fogFactor(vec4(wp, 1.0)));
}
