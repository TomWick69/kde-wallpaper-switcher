#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 dimColor;
    vec4 borderColor;
    vec2 itemSize;
    vec2 imgSize;
    float skewOffset;
    float borderWidth;
    float dimAlpha;
    float bgAlpha;
    float imgOpacity;
};
layout(binding = 1) uniform sampler2D img;

void main() {
    vec2 px = qt_TexCoord0 * itemSize;
    float t = qt_TexCoord0.y;
    float invSlopeLen = inversesqrt(itemSize.y * itemSize.y + skewOffset * skewOffset);
    float dLeft = (px.x - skewOffset * (1.0 - t)) * itemSize.y * invSlopeLen;
    float dRight = ((itemSize.x - skewOffset * t) - px.x) * itemSize.y * invSlopeLen;
    float d = min(min(dLeft, dRight), min(px.y, itemSize.y - px.y));

    float outerA = smoothstep(-0.6, 0.6, d);
    if (outerA <= 0.0001) {
        fragColor = vec4(0.0);
        return;
    }

    vec4 body = vec4(dimColor.rgb, bgAlpha);
    if (imgOpacity > 0.001 && imgSize.x > 0.5 && imgSize.y > 0.5) {
        float boxAspect = itemSize.x / max(1.0, itemSize.y);
        float imgAspect = imgSize.x / imgSize.y;
        vec2 uvScale = imgAspect > boxAspect
            ? vec2(boxAspect / imgAspect, 1.0)
            : vec2(1.0, imgAspect / boxAspect);
        vec2 imgUv = (qt_TexCoord0 - 0.5) * uvScale + 0.5;
        vec3 texRgb = texture(img, imgUv).rgb;
        vec3 blended = mix(dimColor.rgb, texRgb, imgOpacity);
        body = vec4(mix(blended, dimColor.rgb, dimAlpha), 1.0);
    }

    float innerA = smoothstep(borderWidth - 0.6, borderWidth + 0.6, d);
    float strokeMix = 1.0 - innerA;
    vec3 overRgb = mix(body.rgb, borderColor.rgb, borderColor.a);
    float overA = borderColor.a + body.a * (1.0 - borderColor.a);
    vec3 finalRgb = mix(body.rgb, overRgb, strokeMix);
    float finalA = mix(body.a, overA, strokeMix) * outerA;
    fragColor = vec4(finalRgb * finalA, finalA) * qt_Opacity;
}
