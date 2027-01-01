// Small procedural noise for surfaces, as GLSL to paste into a shader (vertex or fragment).
//   grain(vec3)      white noise per cell, 0..1
//   cloud(vec3)      smooth value noise, 0..1
//   swell(vec3, k)   slope of a gently uneven surface, about `k` waves per unit
export const NOISE = `
  float grain(vec3 i) { i = fract(i * .1031); i += dot(i, i.zyx + 31.32); return fract((i.x + i.y) * i.z); }
  float cloud(vec3 p) {
    vec3 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
    vec4 a = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    i.z += 1.;
    vec4 b = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    a = mix(a, b, f.z); a.xy = mix(a.xz, a.yw, f.x);
    return mix(a.x, a.y, f.y);
  }
  // Slope of a surface built from a few waves about \`k\` per millimetre.
  vec3 swell(vec3 p, float k) {
    vec3 a = vec3(.62, .55, -.56), b = vec3(-.71, .38, .59), c = vec3(.17, -.93, .33), d = vec3(-.35, -.27, -.9), e = vec3(.88, -.2, .43);
    p += 1.7 / k * sin(p.zxy * k * .37 + 1.1);
    return (a * cos(dot(a, p) * k) + b * cos(dot(b, p) * k * 1.27 + 2.) + c * cos(dot(c, p) * k * .83 + 4.1) + d * cos(dot(d, p) * k * 1.61 + .6) + e * cos(dot(e, p) * k * 1.09 + 3.3)) * .45;
  }`;
