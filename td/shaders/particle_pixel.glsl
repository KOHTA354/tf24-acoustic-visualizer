// TF24 particles / streaks — shared GLSL MAT pixel shader
//
// Writes premultiplied colour; the MAT blends additively (Source = One, Destination = One).
// No #version line: TouchDesigner adds it (Vulkan / MoltenVK on macOS).

in Vertex {
    vec4 color;
} iVert;

layout(location = 0) out vec4 oFragColor[TD_NUM_COLOR_BUFFERS];

void main() {
    TDCheckDiscard();
    vec4 c = iVert.color;
    if (c.a <= 0.001) {
        discard;
    }
    oFragColor[0] = TDOutputSwizzle(vec4(c.rgb * c.a, c.a));
    for (int i = 1; i < TD_NUM_COLOR_BUFFERS; i++) {
        oFragColor[i] = vec4(0.0);
    }
}
