// TF24 architecture / marker lines — GLSL MAT vertex shader (shared by every line Geometry COMP)
//
// uLine.x = alpha of the lines (the hall base is kept at 5-10 %: the outline should mostly come from wall hits),
// uLine.y = how much distance fog applies (0 = none, 1 = full; HUD-like markers use less).
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform vec4 uLine;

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
    vec4 worldSpacePos = TDDeform(P);
    gl_Position = TDWorldToProj(worldSpacePos);
    float fog = mix(1.0, fogFactor(worldSpacePos), max(uLine.y, uNear.y));   // inside, markers fade near the eye too
    oVert.color = vec4(1.0, 1.0, 1.0, uLine.x * fog);
}
