// TF24 particles as tiny points — GLSL MAT vertex shader
//
// Geometry COMP instancing: Instance OP = sel_pos (Translate = r, g, b), one instance per particle.
// Samplers page: sCol = sel_col (rgb colour, a alpha written by sim_pixel.glsl).
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

uniform sampler2D sCol;

out Vertex {
    vec4 color;
} oVert;

void main() {
    int id = TDInstanceID();
    ivec2 size = textureSize(sCol, 0);
    vec4 c = texelFetch(sCol, ivec2(id % size.x, id / size.x), 0);

    vec4 worldSpacePos = TDDeform(P);         // instance translate = particle position
    gl_Position = TDWorldToProj(worldSpacePos);
    if (c.a <= 0.0) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // dead particle: push outside the clip volume
    }
    oVert.color = c;
}
