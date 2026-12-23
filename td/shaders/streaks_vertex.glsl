// TF24 wind streaks — GLSL MAT vertex shader
//
// Geometry: Line SOP from (0,0,0) [head] to (0,0,-1) [tail], instanced once per particle.
// Geometry COMP instancing: Instance OP = sel_pos (Translate = r, g, b).
// Samplers page: sCol = sel_col (a = alpha), sStreak = sel_streak (xyz = unit velocity, w = length [m]).
// The tail is drawn behind the particle along its velocity and fades to transparent.
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sCol;
uniform sampler2D sStreak;
uniform float uFlow;      // Flowgain: brightness of the sound-flow streaks (wall strokes are not affected)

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

out Vertex {
    vec4 color;
} oVert;

void main() {
    int id = TDInstanceID();
    ivec2 size = textureSize(sCol, 0);
    ivec2 tc = ivec2(id % size.x, id / size.x);
    vec4 c = texelFetch(sCol, tc, 0);
    vec4 s = texelFetch(sStreak, tc, 0);

    vec4 base = TDDeform(vec3(0.0));                 // particle position (instance translate)
    vec3 wp = base.xyz + s.xyz * (P.z * s.w);        // P.z: 0 at head, -1 at tail
    gl_Position = TDWorldToProj(vec4(wp, 1.0));
    if (c.a <= 0.0 || s.w <= 0.0) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    }
    oVert.color = vec4(c.rgb, c.a * uFlow * clamp(1.0 + P.z, 0.0, 1.0) * fogFactor(vec4(wp, 1.0)));
}
