// TF24 wind streaks — GLSL MAT vertex shader
//
// Geometry: Line SOP from (0,0,0) [head] to (0,0,-1) [tail], instanced once per particle.
// Geometry COMP instancing: Instance OP = sel_pos (Translate = r, g, b).
// Samplers page: sCol = sel_col (a = alpha), sStreak = sel_streak (xyz = unit velocity, w = length [m]).
// The tail is drawn behind the particle along its velocity and fades to transparent.
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sCol;
uniform sampler2D sStreak;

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
    oVert.color = vec4(c.rgb, c.a * clamp(1.0 + P.z, 0.0, 1.0));
}
