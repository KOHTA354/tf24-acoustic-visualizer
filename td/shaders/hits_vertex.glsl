// TF24 wall-hit glow — GLSL MAT vertex shader
//
// Each particle remembers where it last bounced off a wall / the floor / the ceiling (sim colour buffer 4:
// xyz = hit position, w = hit energy that decays over Wallhold seconds). Drawing those points faintly makes
// the outline of the hall appear only where sound is currently reflecting, and vanish when it stops.
// Geometry COMP instancing: Instance OP = sel_hit (Translate = r, g, b). Samplers page: sHit = sel_hit.
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sHit;
uniform float uHitA;      // Wallglow: brightness of a fresh hit

// distance fog: elements beyond the TF24 (seen from the camera) sink into the dark.
// uFog.xyz = TF24 position, uFog.w = amount 0..1; uFogR = depth range [m] (hall half width)
uniform vec4  uFog;
uniform float uFogR;

float fogFactor(vec4 worldPos) {
    vec3 eye = uTDMats[TDCameraIndex()].camInverse[3].xyz;   // camera position in world space
    float d  = distance(worldPos.xyz, eye);
    float dc = distance(uFog.xyz, eye);
    float t  = (d - dc) / max(uFogR, 1e-3);           // -1 near side of the hall, +1 far side
    return 1.0 - uFog.w * smoothstep(-0.6, 1.0, t);
}

out Vertex {
    vec4 color;
} oVert;

void main() {
    int id = TDInstanceID();
    ivec2 size = textureSize(sHit, 0);
    vec4 h = texelFetch(sHit, ivec2(id % size.x, id / size.x), 0);

    vec4 worldSpacePos = TDDeform(P);          // instance translate = last hit position
    gl_Position = TDWorldToProj(worldSpacePos);
    float a = uHitA * h.w;
    if (a <= 0.002) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);   // no recent hit: push outside the clip volume
    }
    oVert.color = vec4(1.0, 1.0, 1.0, a * fogFactor(worldSpacePos));
}
