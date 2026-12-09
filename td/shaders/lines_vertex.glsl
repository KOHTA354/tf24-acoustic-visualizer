// TF24 architecture / marker lines — GLSL MAT vertex shader (shared by every line Geometry COMP)
//
// uLine.x = alpha of the lines (the hall base is kept at 5-10 %: the outline should mostly come from wall hits),
// uLine.y = how much distance fog applies (0 = none, 1 = full; HUD-like markers use less).
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform vec4 uLine;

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
    vec4 worldSpacePos = TDDeform(P);
    gl_Position = TDWorldToProj(worldSpacePos);
    float fog = mix(1.0, fogFactor(worldSpacePos), uLine.y);
    oVert.color = vec4(1.0, 1.0, 1.0, uLine.x * fog);
}
