// TF24 particles as tiny points — GLSL MAT vertex shader
//
// Geometry COMP instancing: Instance OP = sel_pos (Translate = r, g, b), one instance per particle.
// Samplers page: sCol = sel_col (rgb colour, a alpha written by sim_pixel.glsl).
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sCol;
uniform float uFlow;      // Flowgain: brightness of the sound-flow particles (wall strokes are not affected)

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

const float NEAR_SIZE = 6.0;

out Vertex {
    vec4 color;
} oVert;

void main() {
    int id = TDInstanceID();
    ivec2 size = textureSize(sCol, 0);
    vec4 c = texelFetch(sCol, ivec2(id % size.x, id / size.x), 0);

    vec4 worldSpacePos = TDDeform(P);         // instance translate = particle position
    // interior view: closer than NEAR_SIZE m a dot keeps the size it has at that distance (no large squares in view)
    vec4 centre = TDDeform(vec3(0.0));
    float dc = distance(centre.xyz, uTDMats[TDCameraIndex()].camInverse[3].xyz);
    worldSpacePos.xyz = mix(centre.xyz, worldSpacePos.xyz, mix(1.0, min(1.0, dc / NEAR_SIZE), uNear.y));
    gl_Position = TDWorldToProj(worldSpacePos);
    if (c.a <= 0.0) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // dead particle: push outside the clip volume
    }
    oVert.color = vec4(c.rgb, c.a * uFlow * fogFactor(worldSpacePos));
}
