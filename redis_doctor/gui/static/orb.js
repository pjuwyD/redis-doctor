"use strict";

// The health orb. Its colour follows <html data-tone>, its speed <body class="busy">.
(function orb() {
  const cv = document.getElementById("orb"), gl = cv.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: "low-power" });
  const noGl = () => document.documentElement.classList.add("no-gl");
  if (!gl) return noGl();
  const FS = `precision highp float; uniform float t; uniform vec2 res, m; uniform vec3 a, b, c;
    float h(vec3 p){ p = fract(p * .3183 + .1); p *= 17.; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
    float n(vec3 x){ vec3 i = floor(x), f = fract(x); f = f * f * (3. - 2. * f);
      return mix(mix(mix(h(i), h(i + vec3(1,0,0)), f.x), mix(h(i + vec3(0,1,0)), h(i + vec3(1,1,0)), f.x), f.y), mix(mix(h(i + vec3(0,0,1)), h(i + vec3(1,0,1)), f.x), mix(h(i + vec3(0,1,1)), h(i + vec3(1,1,1)), f.x), f.y), f.z); }
    float f(vec3 p){ float v = 0., k = .5; for (int i = 0; i < 4; i++) { v += k * n(p); p = p * 2.03 + 7.1; k *= .5; } return v; }
    void main(){
      vec2 p = gl_FragCoord.xy / res * 2. - 1.; float r = length(p), R = .5, ang = atan(p.y, p.x);
      R += .012 * sin(ang * 3. + t * .9) + .008 * sin(ang * 5. - t * 1.3);
      float inside = smoothstep(R + .006, R - .006, r);
      float z = sqrt(max(0., 1. - r * r / (R * R))); vec3 s = vec3(p / R, z);
      float cs = cos(t * .16), sn = sin(t * .16); vec3 q = vec3(s.x * cs + s.z * sn, s.y, -s.x * sn + s.z * cs);
      float w = f(q * 1.5 + t * .1), v = f(q * 1.9 + vec3(w * 3.2, -w * 2.4, w * 2.) + t * .07);
      vec3 col = mix(c, b, smoothstep(.28, .52, v)); col = mix(col, a, smoothstep(.44, .68, v + .18 * (w - .5)));
      col *= .18 + 1.5 * smoothstep(.22, .7, v);
      float rim = pow(1. - z, 2.6); col += rim * mix(a, b, .5 + .5 * sin(ang * 2. + t * .4)) * 1.1;
      vec3 l = normalize(vec3(m * .9 + vec2(-.25, .4), .75)); col *= .55 + .65 * max(dot(s, l), 0.); col += pow(max(dot(reflect(-l, s), vec3(0., 0., 1.)), 0.), 34.) * .75;
      float g = exp(-max(r - R, 0.) * 6.5) * .5 * smoothstep(1., .55, r); vec3 gc = mix(a, c, .5 + .5 * sin(ang + t * .35));
      gl_FragColor = vec4(mix(gc * g, min(col, 1.), inside), mix(g, 1., inside)); }`;
  const sh = (type, src) => { const o = gl.createShader(type); gl.shaderSource(o, src); gl.compileShader(o); return o; };
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, "attribute vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }"));
  gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return noGl();
  gl.useProgram(pr);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.bindAttribLocation(pr, 0, "p"); gl.vertexAttribPointer(gl.getAttribLocation(pr, "p"), 2, gl.FLOAT, false, 0, 0);
  const U = Object.fromEntries(["t", "res", "m", "a", "b", "c"].map(k => [k, gl.getUniformLocation(pr, k)]));
  const PAL = { ok: [.80, 1, .20, .10, .85, .72, .42, .24, 1], warn: [1, .78, .20, 1, .42, .12, .62, .10, .42], danger: [1, .36, .30, .92, .06, .30, .36, .04, .48] };
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let cur = [...PAL.ok], t = 20, speed = 1, last = 0, seen = true, raf = 0, mouse = [0, 0], aim = [0, 0];
  addEventListener("pointermove", e => { aim = [e.clientX / innerWidth * 2 - 1, 1 - e.clientY / innerHeight * 2]; }, { passive: true });
  // 30 fps is plenty, and nothing is drawn while the orb is off screen or the tab is hidden
  function frame(now) {
    raf = 0;
    if (!seen || document.hidden) return;
    if (!calm) raf = requestAnimationFrame(frame);
    if (!calm && now - last < 32) return;
    const dt = Math.min(.1, (now - last) / 1000), k = calm ? 1 : .06, to = PAL[document.documentElement.dataset.tone] || PAL.ok;
    last = now;
    speed += ((document.body.classList.contains("busy") ? 4 : 1) - speed) * .05;
    if (!calm) t += dt * speed;
    cur = cur.map((v, i) => v + (to[i] - v) * k);
    mouse = mouse.map((v, i) => v + (aim[i] - v) * .08);
    const px = Math.round(cv.clientWidth * Math.min(devicePixelRatio, 1.5));
    if (cv.width !== px) { cv.width = cv.height = px; gl.viewport(0, 0, px, px); }
    gl.uniform1f(U.t, t); gl.uniform2f(U.res, px, px); gl.uniform2f(U.m, ...mouse);
    gl.uniform3f(U.a, ...cur.slice(0, 3)); gl.uniform3f(U.b, ...cur.slice(3, 6)); gl.uniform3f(U.c, ...cur.slice(6));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  const wake = () => { raf ||= requestAnimationFrame(frame); };
  new IntersectionObserver(es => { seen = es[es.length - 1].isIntersecting; if (seen) wake(); }).observe(cv);
  document.addEventListener("visibilitychange", wake);
  if (calm) { new MutationObserver(wake).observe(document.documentElement, { attributeFilter: ["data-tone"] }); addEventListener("resize", wake); }
  cv.addEventListener("webglcontextlost", noGl);
})();
