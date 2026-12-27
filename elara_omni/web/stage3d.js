/* Real WebGL2 glTF 2.0 Skinned-Mesh 3D Renderer for ELARA (艾菈菈).
 * Zero external dependencies, 100% offline & strict-CSP compliant.
 * Loads /static/elara.glb with full 41-bone skeletal animation, cursor gaze,
 * interactive moods (wave / happy / thinking / focus / idle), and 360° drag orbit.
 */
(function (createRenderer) {
  "use strict";

  window.mountElara3DStage = function (stageCanvas, stageWrap, opts) {
    if (!stageCanvas || !stageWrap) return null;
    opts = opts || {};
    var bytesPromise = null;
    var activeUrl = String(opts.modelUrl || stageWrap.dataset.elaraModel || "/static/elara.glb");
    stageWrap.dataset.elaraModel = activeUrl;
    stageWrap.dataset.elaraDirectOrbit = "1";
    var backend = {
      readModel: function () {
        if (bytesPromise) return bytesPromise;
        var url = String(stageWrap.dataset.elaraModel || activeUrl);
        bytesPromise = fetch(url).then(function (r) {
          if (!r.ok) throw new Error("3D model HTTP " + r.status);
          return r.arrayBuffer();
        }).catch(function (err) {
          bytesPromise = null;
          throw err;
        });
        return bytesPromise;
      },
      show: function (st) {
        stageWrap.dataset.elaraRender = st;
        if (typeof opts.onState === "function") opts.onState(st);
      },
      discardBytes: function () {
        bytesPromise = null;
      },
    };
    var inst = createRenderer(stageCanvas, stageWrap, stageWrap, backend);
    if (!inst) {
      backend.show("fallback");
      return null;
    }
    if (opts.cameraPreset) inst.setCameraPreset(opts.cameraPreset);
    if (opts.lightPreset) inst.setLightPreset(opts.lightPreset);
    inst.setShowRing(opts.showRing !== false);
    inst.resume();
    return inst;
  };

  var canvas = document.getElementById("elara-3d-canvas");
  if (!canvas) return;
  var dock = document.querySelector(".elara-dock");
  var wrap = document.getElementById("elara-figure");
  if (!dock || !wrap) return;
  var retryButton = document.getElementById("elara-retry");
  var orbitButton = document.getElementById("elara-orbit");
  var renderer = null;
  var modelBytes = null;
  var restoreTimer = 0;
  var contextLost = false;
  var attempted = false;

  function show(state) {
    if (wrap.dataset.elaraRender === state) return;
    wrap.dataset.elaraRender = state;
    if (retryButton) retryButton.hidden = state !== "fallback";
    if (orbitButton) orbitButton.disabled = state !== "ready";
    dock.dispatchEvent(new Event("elara:layout"));
  }

  function readModel() {
    if (modelBytes) return modelBytes;
    var url = wrap.dataset.elaraModel;
    var fetchFresh = function () {
      return fetch(url, { signal: AbortSignal.timeout(15000) }).then(function (response) {
        if (!response.ok) throw new Error("ELARA model HTTP " + response.status);
        if (window.caches && typeof window.caches.open === "function") {
          var copy = response.clone();
          window.caches
            .open("devhub-elara-glb-v1")
            .then(function (cache) { return cache.put(url, copy); })
            .catch(function () {});
        }
        return response.arrayBuffer();
      });
    };
    if (window.caches && typeof window.caches.open === "function") {
      modelBytes = window.caches
        .open("devhub-elara-glb-v1")
        .then(function (cache) { return cache.match(url); })
        .then(function (hit) { return hit ? hit.arrayBuffer() : fetchFresh(); })
        .catch(fetchFresh)
        .catch(function (error) {
          modelBytes = null;
          throw error;
        });
    } else {
      modelBytes = fetchFresh().catch(function (error) {
        modelBytes = null;
        throw error;
      });
    }
    return modelBytes;
  }

  function start() {
    attempted = true;
    var backend = {readModel: readModel, show: show, discardBytes: function () { modelBytes = null; }};
    renderer = createRenderer(canvas, dock, wrap, backend);
    window.elara3D = renderer;
    if (renderer) renderer.resume();
    else show("fallback");
  }

  function startIfVisible() {
    if (!attempted && !document.hidden && !dock.classList.contains("is-minimized")) start();
  }

  function onContextLost(event) {
    event.preventDefault();
    contextLost = true;
    if (renderer) renderer.dispose();
    renderer = null;
    window.elara3D = null;
    show("recovering");
    clearTimeout(restoreTimer);
    restoreTimer = setTimeout(function () { show("fallback"); }, 1800);
  }

  function onContextRestored() {
    clearTimeout(restoreTimer);
    contextLost = false;
    show("loading");
    attempted = false;
    startIfVisible();
  }

  function watchContext() {
    canvas.addEventListener("webglcontextlost", onContextLost);
    canvas.addEventListener("webglcontextrestored", onContextRestored);
  }

  if (retryButton) {
    retryButton.addEventListener("click", function () {
      wrap.focus({ preventScroll: true });
      if (renderer) {
        renderer.retry();
        return;
      }
      if (contextLost) {
        canvas.removeEventListener("webglcontextlost", onContextLost);
        canvas.removeEventListener("webglcontextrestored", onContextRestored);
        var fresh = canvas.cloneNode(false);
        canvas.replaceWith(fresh);
        canvas = fresh;
        contextLost = false;
        watchContext();
      }
      clearTimeout(restoreTimer);
      show("loading");
      start();
    });
  }
  if (orbitButton) {
    orbitButton.addEventListener("click", function () {
      if (renderer) renderer.turn();
    });
  }
  watchContext();
  dock.addEventListener("elara:visibility", startIfVisible);
  document.addEventListener("visibilitychange", startIfVisible);
  startIfVisible();
})(function (canvas, dock, wrap, backend) {
  "use strict";

  var gl = canvas.getContext("webgl2", {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
    powerPreference: "high-performance",
  });
  if (!gl) return null;

  /* ── Minimal Column-Major Mat4 Utilities ── */
  function mat4Create() {
    var m = new Float32Array(16);
    m[0] = m[5] = m[10] = m[15] = 1;
    return m;
  }

  function mat4Mul(out, a, b) {
    var a00 = a[0], a01 = a[1], a02 = a[2], a03 = a[3];
    var a10 = a[4], a11 = a[5], a12 = a[6], a13 = a[7];
    var a20 = a[8], a21 = a[9], a22 = a[10], a23 = a[11];
    var a30 = a[12], a31 = a[13], a32 = a[14], a33 = a[15];
    for (var c = 0; c < 4; c++) {
      var o = c * 4;
      var b0 = b[o], b1 = b[o + 1], b2 = b[o + 2], b3 = b[o + 3];
      out[o] = a00 * b0 + a10 * b1 + a20 * b2 + a30 * b3;
      out[o + 1] = a01 * b0 + a11 * b1 + a21 * b2 + a31 * b3;
      out[o + 2] = a02 * b0 + a12 * b1 + a22 * b2 + a32 * b3;
      out[o + 3] = a03 * b0 + a13 * b1 + a23 * b2 + a33 * b3;
    }
    return out;
  }

  function mat4Perspective(out, fovy, aspect, near, far) {
    var f = 1.0 / Math.tan(fovy * 0.5);
    var nf = 1.0 / (near - far);
    out.fill(0);
    out[0] = f / aspect;
    out[5] = f;
    out[10] = (far + near) * nf;
    out[11] = -1;
    out[14] = 2 * far * near * nf;
    return out;
  }

  function mat4LookAt(out, eye, target, up) {
    var zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
    var zl = Math.hypot(zx, zy, zz) || 1;
    zx /= zl; zy /= zl; zz /= zl;
    var xx = up[1] * zz - up[2] * zy;
    var xy = up[2] * zx - up[0] * zz;
    var xz = up[0] * zy - up[1] * zx;
    var xl = Math.hypot(xx, xy, xz) || 1;
    xx /= xl; xy /= xl; xz /= xl;
    var yx = zy * xz - zz * xy;
    var yy = zz * xx - zx * xz;
    var yz = zx * xy - zy * xx;
    out[0] = xx; out[1] = yx; out[2] = zx; out[3] = 0;
    out[4] = xy; out[5] = yy; out[6] = zy; out[7] = 0;
    out[8] = xz; out[9] = yz; out[10] = zz; out[11] = 0;
    out[12] = -(xx * eye[0] + xy * eye[1] + xz * eye[2]);
    out[13] = -(yx * eye[0] + yy * eye[1] + yz * eye[2]);
    out[14] = -(zx * eye[0] + zy * eye[1] + zz * eye[2]);
    out[15] = 1;
    return out;
  }

  function mat4FromEulerXYZ(out, rx, ry, rz) {
    var cx = Math.cos(rx), sx = Math.sin(rx);
    var cy = Math.cos(ry), sy = Math.sin(ry);
    var cz = Math.cos(rz), sz = Math.sin(rz);
    // R = Rz * Ry * Rx
    out[0] = cy * cz;
    out[1] = cy * sz;
    out[2] = -sy;
    out[3] = 0;
    out[4] = sx * sy * cz - cx * sz;
    out[5] = sx * sy * sz + cx * cz;
    out[6] = sx * cy;
    out[7] = 0;
    out[8] = cx * sy * cz + sx * sz;
    out[9] = cx * sy * sz - sx * cz;
    out[10] = cx * cy;
    out[11] = 0;
    out[12] = 0; out[13] = 0; out[14] = 0; out[15] = 1;
    return out;
  }

  function mat4FromTRS(t, r, s) {
    var out = mat4Create();
    if (r) {
      var x = r[0], y = r[1], z = r[2], w = r[3];
      var x2 = x + x, y2 = y + y, z2 = z + z;
      var xx = x * x2, xy = x * y2, xz = x * z2;
      var yy = y * y2, yz = y * z2, zz = z * z2;
      var wx = w * x2, wy = w * y2, wz = w * z2;
      var sx = s ? s[0] : 1, sy = s ? s[1] : 1, sz = s ? s[2] : 1;
      out[0] = (1 - (yy + zz)) * sx;
      out[1] = (xy + wz) * sx;
      out[2] = (xz - wy) * sx;
      out[4] = (xy - wz) * sy;
      out[5] = (1 - (xx + zz)) * sy;
      out[6] = (yz + wx) * sy;
      out[8] = (xz + wy) * sz;
      out[9] = (yz - wx) * sz;
      out[10] = (1 - (xx + yy)) * sz;
    } else if (s) {
      out[0] = s[0]; out[5] = s[1]; out[10] = s[2];
    }
    if (t) {
      out[12] = t[0]; out[13] = t[1]; out[14] = t[2];
    }
    return out;
  }

  /* Rotate matrix `m` in-place around its own world pivot (m[12..14]) by char-space Euler (rx,ry,rz) */
  var _tmpR = mat4Create();
  var _tmpM = mat4Create();
  function rotateAroundPivot(m, rx, ry, rz, tx, ty, tz) {
    var px = m[12], py = m[13], pz = m[14];
    m[12] = 0; m[13] = 0; m[14] = 0;
    mat4FromEulerXYZ(_tmpR, rx, ry, rz);
    mat4Mul(_tmpM, _tmpR, m);
    m.set(_tmpM);
    m[12] = px + (tx || 0);
    m[13] = py + (ty || 0);
    m[14] = pz + (tz || 0);
  }

  /* ── Shaders (Skinned PBR + Normal Map + Holographic Floor Ring) ── */
  var SKIN_VS = `#version 300 es
  precision highp float;
  layout(location = 0) in vec3 aPos;
  layout(location = 1) in vec3 aNorm;
  layout(location = 2) in vec2 aUV;
  layout(location = 3) in uvec4 aJoints;
  layout(location = 4) in vec4 aWeights;

  uniform mat4 uJoints[48];
  uniform mat4 uModel;
  uniform mat4 uViewProj;

  out vec3 vWorldPos;
  out vec3 vNormal;
  out vec2 vUV;

  void main() {
    float wSum = aWeights.x + aWeights.y + aWeights.z + aWeights.w;
    vec4 w = wSum > 0.0001 ? aWeights / wSum : vec4(1.0, 0.0, 0.0, 0.0);
    mat4 skin =
      w.x * uJoints[aJoints.x] +
      w.y * uJoints[aJoints.y] +
      w.z * uJoints[aJoints.z] +
      w.w * uJoints[aJoints.w];

    mat4 worldMat = uModel * skin;
    vec4 worldPos = worldMat * vec4(aPos, 1.0);
    vWorldPos = worldPos.xyz;
    vNormal = normalize(mat3(worldMat) * aNorm);
    vUV = aUV;
    gl_Position = uViewProj * worldPos;
  }`;

  var SKIN_FS = `#version 300 es
  precision highp float;
  in vec3 vWorldPos;
  in vec3 vNormal;
  in vec2 vUV;

  uniform sampler2D uBaseMap;
  uniform sampler2D uNormalMap;
  uniform vec3 uCamPos;
  uniform float uMoodGlow;
  uniform float uLightMode;

  out vec4 fragColor;

  vec3 perturbNormal(vec3 N, vec3 pos, vec2 uv) {
    vec3 mapN = texture(uNormalMap, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.65;
    vec3 dp1 = dFdx(pos);
    vec3 dp2 = dFdy(pos);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
    vec3 dp2perp = cross(dp2, N);
    vec3 dp1perp = cross(N, dp1);
    vec3 T = dp2perp * duv1.x + dp1perp * duv2.x;
    vec3 B = dp2perp * duv1.y + dp1perp * duv2.y;
    float invMax = inversesqrt(max(dot(T, T), dot(B, B)) + 1e-8);
    mat3 TBN = mat3(T * invMax, B * invMax, N);
    return normalize(TBN * mapN);
  }

  void main() {
    vec4 baseTex = texture(uBaseMap, vUV);
    vec3 albedo = pow(baseTex.rgb, vec3(2.2));
    vec3 N = normalize(vNormal);
    if (!gl_FrontFacing) N = -N;
    N = perturbNormal(N, vWorldPos, vUV);

    vec3 V = normalize(uCamPos - vWorldPos);

    // Balanced anime studio 3-point lighting (crisp detail, zero blown-out whites)
    vec3 keyDir = normalize(vec3(0.38, 0.65, 0.90));
    vec3 fillDir = normalize(vec3(-0.72, 0.28, 0.62));
    vec3 rimDir = normalize(vec3(-0.30, 0.52, -0.82));

    float keyWrap = clamp(dot(N, keyDir) * 0.48 + 0.56, 0.0, 1.0);
    float fillDiff = clamp(dot(N, fillDir) * 0.40 + 0.50, 0.0, 1.0);

    vec3 hemi = mix(vec3(0.34, 0.32, 0.44), vec3(0.60, 0.62, 0.72), N.y * 0.5 + 0.5);

    vec3 H = normalize(keyDir + V);
    float spec = pow(max(dot(N, H), 0.0), 34.0) * 0.16;

    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.0);
    float rimMask = smoothstep(-0.05, 0.85, max(dot(N, rimDir), 0.0) + 0.38);
    vec3 rimCol = mix(vec3(0.38, 0.86, 1.0), vec3(0.72, 0.54, 1.0), uMoodGlow);
    vec3 keyCol = vec3(1.00, 0.98, 0.96);
    vec3 fillCol = vec3(0.74, 0.78, 0.96);
    float rimStr = 0.30;
    if (uLightMode > 0.5 && uLightMode < 1.5) {
      // Cyber Neon studio lighting
      keyCol = vec3(0.86, 0.92, 1.05);
      fillCol = vec3(0.54, 0.38, 0.98);
      rimCol = mix(vec3(0.18, 0.95, 1.0), vec3(0.95, 0.32, 0.88), uMoodGlow);
      rimStr = 0.55;
    } else if (uLightMode >= 1.5) {
      // Warm golden hour studio lighting
      keyCol = vec3(1.08, 0.95, 0.82);
      fillCol = vec3(0.96, 0.82, 0.74);
      rimCol = vec3(1.0, 0.76, 0.44);
      rimStr = 0.38;
    }

    vec3 light =
      hemi * 0.52
      + keyCol * keyWrap * 0.72
      + fillCol * fillDiff * 0.24;

    vec3 color = albedo * light + vec3(0.94, 0.96, 1.0) * spec + rimCol * fresnel * rimMask * rimStr;

    // Gentle vibrancy + balanced filmic roll-off
    float luma = dot(color, vec3(0.2126, 0.7152, 0.0722));
    color = mix(vec3(luma), color, 1.12);
    color = color / (vec3(1.0) + color * 0.38) * 1.10;
    color = pow(clamp(color, 0.0, 1.0), vec3(1.0 / 2.2));
    fragColor = vec4(color, 1.0);
  }`;

  var RING_VS = `#version 300 es
  precision highp float;
  layout(location = 0) in vec2 aQuad;
  uniform mat4 uViewProj;
  out vec2 vLocal;
  void main() {
    vLocal = aQuad;
    vec4 wp = vec4(aQuad.x * 0.34, 0.003, aQuad.y * 0.34, 1.0);
    gl_Position = uViewProj * wp;
  }`;

  var RING_FS = `#version 300 es
  precision highp float;
  in vec2 vLocal;
  uniform float uTime;
  out vec4 fragColor;
  void main() {
    float r = length(vLocal);
    if (r > 1.0) discard;
    float outer = smoothstep(0.055, 0.0, abs(r - 0.86));
    float inner = smoothstep(0.032, 0.0, abs(r - 0.64));
    float angle = atan(vLocal.y, vLocal.x);
    float dash = 0.55 + 0.45 * sin(angle * 6.0 - uTime * 2.0);
    float shadow = smoothstep(0.75, 0.0, r) * 0.28;
    vec3 ringCol = mix(vec3(0.36, 0.88, 0.96), vec3(0.66, 0.52, 0.98), 0.5 + 0.5 * sin(angle + uTime));
    float a = clamp(outer * 0.55 + inner * dash * 0.32 + shadow, 0.0, 0.72);
    vec3 col = mix(vec3(0.06, 0.05, 0.14), ringCol, clamp((outer + inner * dash) * 1.4, 0.0, 1.0));
    fragColor = vec4(col * a, a);
  }`;

  function compileShader(type, src) {
    var s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      console.error("ELARA shader error:", gl.getShaderInfoLog(s));
      return null;
    }
    return s;
  }

  function createProgram(vsSrc, fsSrc) {
    var vs = compileShader(gl.VERTEX_SHADER, vsSrc);
    var fs = compileShader(gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    var p = gl.createProgram();
    gl.attachShader(p, vs);
    gl.attachShader(p, fs);
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      console.error("ELARA link error:", gl.getProgramInfoLog(p));
      return null;
    }
    return p;
  }

  var skinProg = createProgram(SKIN_VS, SKIN_FS);
  var ringProg = createProgram(RING_VS, RING_FS);
  if (!skinProg || !ringProg) return null;

  /* Floor Ring Geometry */
  var ringVao = gl.createVertexArray();
  gl.bindVertexArray(ringVao);
  var ringBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, ringBuf);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 1, -1, -1, 1, 1, -1, 1, 1, -1, 1]),
    gl.STATIC_DRAW
  );
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(null);

  /* ── Interaction State ── */
  var poseKey = "hub-elara-frame-v1-pose";
  var pose = { yaw: 0, pitch: 0.04 };
  try {
    var savedPose = JSON.parse(sessionStorage.getItem(poseKey) || "null");
    if (savedPose && Number.isFinite(savedPose.yaw) && Number.isFinite(savedPose.pitch)) {
      pose.yaw = savedPose.yaw % (2 * Math.PI);
      pose.pitch = Math.max(-0.32, Math.min(0.42, savedPose.pitch));
    }
  } catch (_) {}
  var state = {
    mood: "idle",
    moodStarted: 0,
    yaw: pose.yaw,
    targetYaw: pose.yaw,
    pitch: pose.pitch,
    cameraPreset: "full",
    lightPreset: "mist",
    camDistCur: 2.42,
    targetYCur: 0.56,
    targetPitch: pose.pitch,
    pointerX: 0,
    pointerY: 0,
    dragging: false,
    dragMoved: false,
    lastX: 0,
    lastY: 0,
    time: 0,
    showRing: wrap.dataset.elaraHideRing !== "1",
    desktopMode: wrap.dataset.elaraDesktop === "1",
  };

  var eventScope = new AbortController();

  window.addEventListener(
    "pointermove",
    function (ev) {
      if (state.dragging) {
        var dx = ev.clientX - state.lastX;
        var dy = ev.clientY - state.lastY;
        if (Math.abs(dx) + Math.abs(dy) > 3) state.dragMoved = true;
        state.lastX = ev.clientX;
        state.lastY = ev.clientY;
        state.targetYaw += dx * 0.014;
        state.targetPitch = Math.max(-0.32, Math.min(0.42, state.targetPitch + dy * 0.008));
        return;
      }
      var rect = canvas.getBoundingClientRect();
      if (!rect.width) return;
      state.pointerX = Math.max(-1, Math.min(1, (ev.clientX - (rect.left + rect.width / 2)) / 360));
      state.pointerY = Math.max(-1, Math.min(1, (ev.clientY - (rect.top + rect.height / 2)) / 340));
    },
    { passive: true, signal: eventScope.signal }
  );

  canvas.addEventListener("pointerdown", function (ev) {
    var allowDirectDrag = Boolean(wrap && wrap.dataset && wrap.dataset.elaraDirectOrbit === "1");
    if (ev.button !== 0 || (!allowDirectDrag && !ev.shiftKey) || !ev.isPrimary) return;
    state.dragging = true;
    state.dragMoved = false;
    state.lastX = ev.clientX;
    state.lastY = ev.clientY;
    canvas.setPointerCapture(ev.pointerId);
  }, { signal: eventScope.signal });

  function savePose() {
    state.yaw = state.targetYaw % (2 * Math.PI);
    state.targetYaw = state.yaw;
    state.pitch = state.targetPitch;
    if (state.desktopMode) return;
    try {
      sessionStorage.setItem(poseKey, JSON.stringify({yaw: state.yaw, pitch: state.pitch}));
    } catch (_) {}
  }

  function endDrag(ev) {
    if (!state.dragging) return;
    state.dragging = false;
    if (state.dragMoved) savePose();
    try {
      canvas.releasePointerCapture(ev.pointerId);
    } catch (_) {}
  }
  canvas.addEventListener("pointerup", endDrag, { signal: eventScope.signal });
  canvas.addEventListener("pointercancel", endDrag, { signal: eventScope.signal });

  /* Prevent click trigger in elara.js when user was dragging to orbit */
  wrap.addEventListener("pointerdown", function (ev) {
    if (!ev.shiftKey) state.dragMoved = false;
  }, { signal: eventScope.signal });
  wrap.addEventListener("click", function (ev) {
    if (!state.dragMoved) return;
    ev.stopImmediatePropagation();
    state.dragMoved = false;
  }, { capture: true, signal: eventScope.signal });

  /* ── GLB Loader ── */
  var model = null;

  function sliceAccessor(gltf, binBytes, accIdx) {
    var acc = gltf.accessors[accIdx];
    var bv = gltf.bufferViews[acc.bufferView];
    var offset = (bv.byteOffset || 0) + (acc.byteOffset || 0);
    var compCount =
      acc.type === "SCALAR" ? 1 : acc.type === "VEC2" ? 2 : acc.type === "VEC3" ? 3 : acc.type === "VEC4" ? 4 : 16;
    var count = acc.count * compCount;
    var ct = acc.componentType;
    if (ct === 5126) return new Float32Array(binBytes.buffer, binBytes.byteOffset + offset, count);
    if (ct === 5125) return new Uint32Array(binBytes.buffer, binBytes.byteOffset + offset, count);
    if (ct === 5123) return new Uint16Array(binBytes.buffer, binBytes.byteOffset + offset, count);
    if (ct === 5121) return new Uint8Array(binBytes.buffer, binBytes.byteOffset + offset, count);
    return new Float32Array(binBytes.buffer, binBytes.byteOffset + offset, count);
  }

  function uploadTexture(bitmap) {
    var tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
    var aniso =
      gl.getExtension("EXT_texture_filter_anisotropic") ||
      gl.getExtension("WEBKIT_EXT_texture_filter_anisotropic");
    if (aniso) {
      gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 4);
    }
    bitmap.close();
    return tex;
  }

  function loadGLB() {
    return backend.readModel()
      .then(function (buf) {
        if (eventScope.signal.aborted) return null;
        var dv = new DataView(buf);
        if (dv.getUint32(0, true) !== 0x46546c67) throw new Error("Not a valid GLB");
        var jLen = dv.getUint32(12, true);
        var jsonStr = new TextDecoder("utf-8").decode(new Uint8Array(buf, 20, jLen));
        var gltf = JSON.parse(jsonStr);
        var binOff = 20 + jLen + 8;
        var binLen = dv.getUint32(20 + jLen, true);
        var binBytes = new Uint8Array(buf, binOff, binLen);

        var imgPromises = (gltf.images || []).map(function (img) {
          var bv = gltf.bufferViews[img.bufferView];
          var slice = binBytes.subarray(bv.byteOffset || 0, (bv.byteOffset || 0) + bv.byteLength);
          var blob = new Blob([slice], { type: img.mimeType || "image/png" });
          return createImageBitmap(blob);
        });

        return Promise.all(imgPromises).then(function (bitmaps) {
          if (eventScope.signal.aborted) {
            bitmaps.forEach(function (bitmap) { bitmap.close(); });
            return null;
          }
          var textures = bitmaps.map(uploadTexture);
          var prim = gltf.meshes[0].primitives[0];
          var attrs = prim.attributes;

          var vao = gl.createVertexArray();
          gl.bindVertexArray(vao);

          function bindAttr(loc, data, size, type, isInt) {
            var b = gl.createBuffer();
            gl.bindBuffer(gl.ARRAY_BUFFER, b);
            gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
            gl.enableVertexAttribArray(loc);
            if (isInt) {
              gl.vertexAttribIPointer(loc, size, type, 0, 0);
            } else {
              gl.vertexAttribPointer(loc, size, type, false, 0, 0);
            }
          }

          function makeSolidTexture(r, g, b, a) {
            var tex = gl.createTexture();
            gl.bindTexture(gl.TEXTURE_2D, tex);
            gl.texImage2D(
              gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE,
              new Uint8Array([r, g, b, a])
            );
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
            return tex;
          }

          var posData = sliceAccessor(gltf, binBytes, attrs.POSITION);
          var vertCount = Math.floor(posData.length / 3);
          bindAttr(0, posData, 3, gl.FLOAT, false);
          var normData = attrs.NORMAL !== undefined
            ? sliceAccessor(gltf, binBytes, attrs.NORMAL)
            : new Float32Array(vertCount * 3).fill(0.577);
          bindAttr(1, normData, 3, gl.FLOAT, false);
          var uvData = attrs.TEXCOORD_0 !== undefined
            ? sliceAccessor(gltf, binBytes, attrs.TEXCOORD_0)
            : new Float32Array(vertCount * 2);
          bindAttr(2, uvData, 2, gl.FLOAT, false);
          if (attrs.JOINTS_0 !== undefined && attrs.WEIGHTS_0 !== undefined) {
            var jointsData = sliceAccessor(gltf, binBytes, attrs.JOINTS_0);
            var jType = jointsData instanceof Uint16Array ? gl.UNSIGNED_SHORT : gl.UNSIGNED_BYTE;
            bindAttr(3, jointsData, 4, jType, true);
            bindAttr(4, sliceAccessor(gltf, binBytes, attrs.WEIGHTS_0), 4, gl.FLOAT, false);
          } else {
            bindAttr(3, new Uint8Array(vertCount * 4), 4, gl.UNSIGNED_BYTE, true);
            var wFallback = new Float32Array(vertCount * 4);
            for (var wi = 0; wi < vertCount; wi++) wFallback[wi * 4] = 1.0;
            bindAttr(4, wFallback, 4, gl.FLOAT, false);
          }

          var idxData = sliceAccessor(gltf, binBytes, prim.indices);
          var ibo = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idxData, gl.STATIC_DRAW);
          gl.bindVertexArray(null);

          var nodes = (gltf.nodes || []).map(function (n) {
            var local = n.matrix
              ? new Float32Array(n.matrix)
              : mat4FromTRS(n.translation, n.rotation, n.scale);
            return {
              name: n.name || "",
              children: n.children || [],
              local: local,
              world: mat4Create(),
            };
          });

          var skin = gltf.skins && gltf.skins[0] ? gltf.skins[0] : null;
          var ibmList = [];
          var jointIndices = [];
          if (skin && skin.inverseBindMatrices !== undefined) {
            var ibmRaw = sliceAccessor(gltf, binBytes, skin.inverseBindMatrices);
            var maxJ = Math.min(48, skin.joints.length);
            for (var i = 0; i < maxJ; i++) {
              jointIndices.push(skin.joints[i]);
              ibmList.push(new Float32Array(ibmRaw.buffer, ibmRaw.byteOffset + i * 64, 16));
            }
          }
          var jointMats = new Float32Array(48 * 16);
          for (var ji = 0; ji < 48; ji++) {
            jointMats[ji * 16] = 1;
            jointMats[ji * 16 + 5] = 1;
            jointMats[ji * 16 + 10] = 1;
            jointMats[ji * 16 + 15] = 1;
          }

          var baseTex = textures[0] || makeSolidTexture(230, 236, 250, 255);
          var normalTex = textures[1] || makeSolidTexture(128, 128, 255, 255);

          return {
            vao: vao,
            indexCount: idxData.length,
            indexType: idxData instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT,
            baseTex: baseTex,
            normalTex: normalTex,
            roots: (gltf.scenes && gltf.scenes[0] && gltf.scenes[0].nodes) || [],
            nodes: nodes,
            joints: jointIndices,
            ibm: ibmList,
            jointMats: jointMats,
          };
        });
      });
  }

  /* ── Skeletal Animation (Character space: +X Front, +Y Up, +Z Right) ── */
  var boneAnim = {};
  var smoothBone = {};
  function setBone(name, rx, ry, rz, tx, ty, tz) {
    boneAnim[name] = [rx || 0, ry || 0, rz || 0, tx || 0, ty || 0, tz || 0];
  }

  function blendBones(dt) {
    var alpha = Math.min(1, 1 - Math.exp(-13.5 * Math.max(0.001, dt)));
    var names = Object.keys(boneAnim);
    var prevNames = Object.keys(smoothBone);
    var all = {};
    for (var i = 0; i < names.length; i++) all[names[i]] = true;
    for (var j = 0; j < prevNames.length; j++) all[prevNames[j]] = true;
    var keys = Object.keys(all);
    for (var k = 0; k < keys.length; k++) {
      var bn = keys[k];
      var tgt = boneAnim[bn] || [0, 0, 0, 0, 0, 0];
      var cur = smoothBone[bn];
      if (!cur) {
        smoothBone[bn] = tgt.slice();
      } else {
        for (var c = 0; c < 6; c++) {
          cur[c] += (tgt[c] - cur[c]) * alpha;
        }
      }
    }
  }

  function computeAnimations(t) {
    boneAnim = {};
    var mood = state.mood;
    var mt = t - state.moodStarted;
    var breathe = Math.sin(t * 2.2);
    var sway = Math.sin(t * 1.05);
    var slowDrift = Math.sin(t * 0.55);

    // Living anime idle baseline: gentle weight shift, soft knees, breathing, natural elbows
    var hipY = breathe * 0.0045 - 0.006;
    var hipSwayX = sway * 0.022;
    var spineZ = breathe * 0.022 - 0.015;
    var spineY = slowDrift * 0.045;
    // +ry turns nose (+X) toward -Z (screen right); -rz pitches nose downward (-Y)
    var headYaw = state.pointerX * 0.30 + Math.sin(t * 0.85) * 0.045;
    var headPitch = -state.pointerY * 0.16 + breathe * 0.02;
    var headTilt = -state.pointerX * 0.065 + slowDrift * 0.04;

    var lArmX = 0.06 + sway * 0.018;
    var lArmY = 0;
    var lArmZ = 0.03 + 0.025 * Math.cos(t * 1.05);
    var lForeX = 0.04;
    var lForeY = 0;
    var lForeZ = 0.12 + breathe * 0.02;

    var rArmX = -0.06 + sway * 0.018;
    var rArmY = 0;
    var rArmZ = 0.03 - 0.025 * Math.cos(t * 1.05);
    var rForeX = -0.04;
    var rForeY = 0;
    var rForeZ = 0.12 + breathe * 0.02;
    var rHandX = 0;
    var rHandY = 0;
    var rHandZ = 0;

    var lThighX = sway * 0.015, lThighZ = 0.035 + breathe * 0.01, lCalfZ = -0.07 - breathe * 0.015, lFootZ = 0.035;
    var rThighX = sway * 0.015, rThighZ = 0.035 - breathe * 0.01, rCalfZ = -0.07 + breathe * 0.015, rFootZ = 0.035;

    if (mood === "walk") {
      // Natural lively bipedal walk along desktop (+rz swings downward legs/arms forward toward +X)
      var wp = t * 6.0;
      var ws = Math.sin(wp);
      var wc = Math.cos(wp);
      hipY = Math.abs(ws) * 0.024 - 0.01;
      hipSwayX = wc * 0.028;
      spineZ = -0.05 + Math.abs(ws) * 0.015;
      spineY = ws * 0.09;
      lThighZ = ws * 0.44;
      lCalfZ = -Math.max(0, -wc) * 0.56 - 0.06;
      lFootZ = Math.max(0, wc) * 0.14;
      rThighZ = -ws * 0.44;
      rCalfZ = -Math.max(0, wc) * 0.56 - 0.06;
      rFootZ = Math.max(0, -wc) * 0.14;
      lArmX = 0.08;
      lArmZ = -ws * 0.34;
      lForeZ = 0.22 + Math.max(0, -ws) * 0.18;
      rArmX = -0.08;
      rArmZ = ws * 0.34;
      rForeZ = 0.22 + Math.max(0, ws) * 0.18;
      headYaw = state.pointerX * 0.16;
      headPitch = -0.02 + Math.abs(ws) * 0.03;
    } else if (mood === "run") {
      // Energetic playful jog/run across the desktop
      var rp = t * 9.8;
      var rs = Math.sin(rp);
      var rc = Math.cos(rp);
      hipY = Math.abs(rs) * 0.048 - 0.018;
      hipSwayX = rc * 0.04;
      spineZ = -0.14 + Math.abs(rs) * 0.025;
      spineY = rs * 0.14;
      lThighZ = rs * 0.70;
      lCalfZ = -Math.max(0, -rc) * 1.02 - 0.12;
      lFootZ = Math.max(0, rc) * 0.22;
      rThighZ = -rs * 0.70;
      rCalfZ = -Math.max(0, rc) * 1.02 - 0.12;
      rFootZ = Math.max(0, -rc) * 0.22;
      lArmX = 0.16;
      lArmZ = -rs * 0.62;
      lForeZ = 0.72;
      rArmX = -0.16;
      rArmZ = rs * 0.62;
      rForeZ = 0.72;
      headYaw = state.pointerX * 0.12;
      headPitch = 0.04 + Math.abs(rs) * 0.04;
    } else if (mood === "sit") {
      // Cute sitting pose on top of the Windows taskbar with gently swinging feet
      var swing = Math.sin(t * 2.6);
      hipY = -0.22 + breathe * 0.005;
      spineZ = 0.04 + breathe * 0.018;
      lThighZ = 1.32;
      lThighX = 0.08;
      lCalfZ = -1.32 + swing * 0.18;
      lFootZ = -0.15 + swing * 0.08;
      rThighZ = 1.32;
      rThighX = -0.08;
      rCalfZ = -1.32 - swing * 0.18;
      rFootZ = -0.15 - swing * 0.08;
      lArmX = 0.16;
      lArmZ = 0.28;
      lForeZ = 0.35;
      rArmX = -0.16;
      rArmZ = 0.28;
      rForeZ = 0.35;
      headTilt += Math.sin(t * 1.1) * 0.08;
    } else if (mood === "stretch") {
      // Relaxed overhead stretch
      var sEnv = Math.min(1, mt * 2.6);
      var sWave = Math.sin(mt * 2.4);
      hipY = 0.015 * sEnv;
      spineZ = 0.08 * sEnv;
      lArmX = sEnv * (2.25 + sWave * 0.10);
      lArmZ = sEnv * 0.18;
      lForeX = sEnv * 0.22;
      rArmX = -sEnv * (2.25 - sWave * 0.10);
      rArmZ = sEnv * 0.18;
      rForeX = -sEnv * 0.22;
      headPitch += sEnv * 0.16;
      headTilt += sEnv * sWave * 0.12;
    } else if (mood === "dangle") {
      // Playful carried pose while being dragged across the desktop
      var kick = Math.sin(t * 9.0);
      hipY = 0.04;
      hipSwayX = Math.sin(t * 4.5) * 0.08;
      lThighZ = 0.18 + kick * 0.26;
      lCalfZ = -0.48 - Math.max(0, -kick) * 0.22;
      rThighZ = 0.18 - kick * 0.26;
      rCalfZ = -0.48 - Math.max(0, kick) * 0.22;
      lArmX = 0.78 + Math.sin(t * 6.5) * 0.14;
      rArmX = -0.78 - Math.sin(t * 6.5) * 0.14;
      headTilt += Math.sin(t * 4.5) * 0.14;
    } else if (mood === "peek") {
      // Curious side-lean greeting
      hipSwayX = 0.06;
      spineZ = -0.04;
      headTilt += 0.24;
      headPitch += 0.04;
      rArmX = -0.45;
      rForeZ = 0.65;
    } else if (mood === "dance") {
      // Rhythmic anime step-touch & alternating hand-pop dance
      var dp = t * 6.4;
      var ds = Math.sin(dp);
      var beat = Math.abs(Math.sin(dp));
      var half = Math.sin(dp * 0.5);
      hipY = -0.025 + beat * 0.036;
      hipSwayX = ds * 0.085;
      spineZ = -0.04 + beat * 0.03;
      spineY = ds * 0.22;
      lThighZ = Math.max(0, ds) * 0.42 + 0.06;
      lCalfZ = -Math.max(0, ds) * 0.78 - 0.12;
      lFootZ = 0.14;
      rThighZ = Math.max(0, -ds) * 0.42 + 0.06;
      rCalfZ = -Math.max(0, -ds) * 0.78 - 0.12;
      rFootZ = 0.14;
      lArmX = 0.75 + Math.max(0, half) * 0.85;
      lArmZ = 0.22 + ds * 0.25;
      lForeZ = 0.55 + beat * 0.35;
      rArmX = -(0.75 + Math.max(0, -half) * 0.85);
      rArmZ = 0.22 - ds * 0.25;
      rForeZ = 0.55 + beat * 0.35;
      headTilt = ds * 0.22;
      headYaw = -ds * 0.14;
      headPitch = 0.05 + beat * 0.06;
    } else if (mood === "spin") {
      // Joyful tiptoe ballerina twirl with floating open arms
      var spEnv = Math.min(1, mt * 3.5);
      var spBounce = Math.sin(mt * 5.0);
      hipY = 0.035 * spEnv + Math.abs(spBounce) * 0.02;
      spineZ = 0.05 * spEnv;
      lThighZ = 0.10 * spEnv;
      lCalfZ = -0.18 * spEnv;
      lFootZ = -0.28 * spEnv;
      rThighZ = -0.18 * spEnv;
      rCalfZ = -0.72 * spEnv;
      rFootZ = -0.35 * spEnv;
      lArmX = 1.25 * spEnv;
      lArmZ = 0.20 * spEnv;
      lForeZ = 0.25 * spEnv;
      rArmX = -1.25 * spEnv;
      rArmZ = 0.20 * spEnv;
      rForeZ = 0.25 * spEnv;
      headTilt = 0.16 * spEnv;
      headPitch = 0.08 * spEnv;
    } else if (mood === "bow") {
      // Graceful polite anime bow and rise
      var bPhase = Math.min(1, mt / 2.2);
      var bAmt = Math.sin(bPhase * Math.PI);
      hipY = -0.02 * bAmt;
      spineZ = -0.52 * bAmt;
      headPitch = -0.22 * bAmt;
      lThighZ = 0.08 * bAmt;
      lCalfZ = -0.16 * bAmt;
      rThighZ = 0.08 * bAmt;
      rCalfZ = -0.16 * bAmt;
      lArmX = 0.14 * bAmt;
      lArmZ = -0.18 * bAmt;
      lForeZ = 0.28 * bAmt;
      rArmX = -0.14 * bAmt;
      rArmZ = -0.18 * bAmt;
      rForeZ = 0.28 * bAmt;
    } else if (mood === "cheer") {
      // Energetic alternating fist-pump cheer ("加油加油!")
      var cp = mt * 7.8;
      var cs = Math.sin(cp);
      var cBounce = Math.abs(cs);
      hipY = -0.02 + cBounce * 0.045;
      hipSwayX = cs * 0.045;
      spineZ = 0.03 * cBounce;
      spineY = cs * 0.12;
      lThighZ = 0.18 * (1 - cBounce) + 0.04;
      lCalfZ = -0.34 * (1 - cBounce) - 0.06;
      rThighZ = 0.18 * (1 - cBounce) + 0.04;
      rCalfZ = -0.34 * (1 - cBounce) - 0.06;
      lArmX = 1.45 + Math.max(0, cs) * 0.72;
      lArmZ = 0.28;
      lForeZ = 0.42 + Math.max(0, -cs) * 0.52;
      rArmX = -(1.45 + Math.max(0, -cs) * 0.72);
      rArmZ = 0.28;
      rForeZ = 0.42 + Math.max(0, cs) * 0.52;
      headPitch = 0.10 + cBounce * 0.06;
      headTilt = cs * 0.14;
    } else if (mood === "sleep") {
      // Adorable seated sleepy head-nod doze
      var doze = (mt % 3.2) / 3.2;
      var droop = doze < 0.78 ? Math.pow(doze / 0.78, 1.8) : Math.max(0, 1 - (doze - 0.78) * 6.5);
      hipY = -0.22 + Math.sin(t * 1.3) * 0.006;
      spineZ = -0.08 - droop * 0.14;
      lThighZ = 1.32;
      lThighX = 0.08;
      lCalfZ = -1.32;
      rThighZ = 1.32;
      rThighX = -0.08;
      rCalfZ = -1.32;
      lArmX = 0.12;
      lArmZ = 0.34;
      lForeZ = 0.48;
      rArmX = -0.12;
      rArmZ = 0.34;
      rForeZ = 0.48;
      headPitch = -0.06 - droop * 0.36;
      headTilt = 0.14 + droop * 0.12;
      headYaw = 0.06;
    } else if (mood === "shy") {
      // Cute bashful pose: hands near cheeks, knees gently inward, soft sway
      var shEnv = Math.min(1, mt * 3.5);
      var shSway = Math.sin(mt * 2.8);
      hipY = -0.015 * shEnv;
      hipSwayX = shSway * 0.045 * shEnv;
      spineZ = -0.07 * shEnv;
      spineY = shSway * 0.10 * shEnv;
      lThighX = -0.07 * shEnv;
      rThighX = 0.07 * shEnv;
      lThighZ = 0.12 * shEnv;
      lCalfZ = -0.24 * shEnv;
      rThighZ = 0.12 * shEnv;
      rCalfZ = -0.24 * shEnv;
      lArmX = 0.25 * shEnv;
      lArmY = -0.85 * shEnv;
      lArmZ = 0.55 * shEnv;
      lForeZ = 1.25 * shEnv;
      rArmX = -0.25 * shEnv;
      rArmY = 0.85 * shEnv;
      rArmZ = 0.55 * shEnv;
      rForeZ = 1.25 * shEnv;
      headTilt = (0.24 + shSway * 0.08) * shEnv;
      headPitch = -0.12 * shEnv;
      headYaw = -0.14 * shEnv;
    } else if (mood === "salute") {
      // Crisp cheerful anime salute
      var saEnv = Math.min(1, mt * 4.5);
      hipY = 0.008 * saEnv;
      spineZ = 0.04 * saEnv;
      rArmX = -1.25 * saEnv;
      rArmY = 0.42 * saEnv;
      rArmZ = 0.42 * saEnv;
      rForeX = -0.95 * saEnv;
      rForeY = 0.55 * saEnv;
      rForeZ = 0.95 * saEnv;
      rHandZ = -0.18 * saEnv;
      lArmX = 0.32 * saEnv;
      lArmZ = -0.12 * saEnv;
      lForeZ = 0.52 * saEnv;
      headTilt = -0.08 * saEnv;
      headPitch = 0.05 * saEnv;
    } else if (mood === "carry") {
      // Cute effortful walk while cradling a desktop icon in both arms in front of chest
      var cp2 = t * 7.4;
      var cs2 = Math.sin(cp2);
      var cc2 = Math.cos(cp2);
      hipY = Math.abs(cs2) * 0.022 - 0.014;
      hipSwayX = cc2 * 0.042;
      spineZ = 0.07 + Math.abs(cs2) * 0.015;
      spineY = cs2 * 0.06;
      lThighZ = cs2 * 0.38 + 0.05;
      lCalfZ = -Math.max(0, -cc2) * 0.56 - 0.10;
      lFootZ = 0.08;
      rThighZ = -cs2 * 0.38 + 0.05;
      rCalfZ = -Math.max(0, cc2) * 0.56 - 0.10;
      rFootZ = 0.08;
      // Both arms held forward cradling the icon
      lArmX = 0.18;
      lArmY = -0.34;
      lArmZ = 0.88 + Math.abs(cs2) * 0.05;
      lForeZ = 0.78;
      rArmX = -0.18;
      rArmY = 0.34;
      rArmZ = 0.88 + Math.abs(cs2) * 0.05;
      rForeZ = 0.78;
      headPitch = 0.04 + Math.abs(cs2) * 0.03;
      headTilt = cc2 * 0.08;
    } else if (mood === "smash") {
      // Playful wind-up punch to shatter a desktop icon into sparkling shards
      var sm = Math.min(1, mt / 0.85);
      if (sm < 0.38) {
        var w = Math.sin((sm / 0.38) * Math.PI * 0.5);
        hipY = -0.045 * w;
        spineZ = -0.10 * w;
        spineY = -0.42 * w;
        lThighZ = 0.34 * w;
        lCalfZ = -0.62 * w;
        rThighZ = 0.22 * w;
        rCalfZ = -0.45 * w;
        rArmX = -0.45 * w;
        rArmZ = -0.65 * w;
        rForeZ = 1.15 * w;
        lArmX = 0.35 * w;
        lArmZ = 0.65 * w;
        lForeZ = 0.55 * w;
      } else if (sm < 0.68) {
        var p2 = (sm - 0.38) / 0.30;
        var strike = Math.sin(p2 * Math.PI);
        hipY = 0.02 * strike;
        spineZ = -0.18 * strike;
        spineY = 0.48 * strike;
        lThighZ = 0.44 * strike;
        lCalfZ = -0.52 * strike;
        rThighZ = -0.25 * strike;
        rCalfZ = -0.20 * strike;
        rArmX = -0.22 * strike;
        rArmZ = 1.52 * strike;
        rForeZ = 0.15 * strike;
        lArmX = 0.35 * strike;
        lArmZ = -0.55 * strike;
        lForeZ = 0.75 * strike;
        headYaw = -0.20 * strike;
        headPitch = 0.06 * strike;
      } else {
        var r2 = (sm - 0.68) / 0.32;
        var settle = 1 - r2;
        spineY = 0.18 * settle;
        rArmZ = 0.65 * settle;
        rForeZ = 0.35 * settle;
      }
    } else if (mood === "talk") {
      // Expressive talking gesture while ELARA speaks aloud
      var tp = t * 5.2;
      var ts = Math.sin(tp);
      var tc = Math.cos(tp * 0.7);
      hipY = breathe * 0.006;
      hipSwayX = tc * 0.026;
      spineZ = -0.03 + Math.abs(ts) * 0.015;
      spineY = tc * 0.06;
      rArmX = -0.28 - Math.max(0, ts) * 0.24;
      rArmY = 0.22;
      rArmZ = 0.34 + ts * 0.14;
      rForeZ = 0.72 + ts * 0.22;
      lArmX = 0.22 + Math.max(0, -ts) * 0.18;
      lArmY = -0.18;
      lArmZ = 0.24 - ts * 0.10;
      lForeZ = 0.58 - ts * 0.16;
      headPitch = 0.03 + ts * 0.07;
      headTilt = tc * 0.11;
    } else if (mood === "wave") {
      // Friendly anime wave: arm raised, palm facing forward (+X toward viewer), side-to-side wave
      var env = Math.min(1, mt * 4.5);
      var waveOsc = Math.sin(mt * 8.5);
      rArmX = -env * 1.35;
      rArmY = env * 0.25;
      rArmZ = env * 0.18;
      rForeX = -env * (0.85 + waveOsc * 0.24);
      rForeY = env * 0.70;
      rForeZ = env * 0.05;
      rHandX = -env * (0.15 + waveOsc * 0.20);
      rHandY = env * 0.75;
      rHandZ = env * waveOsc * 0.08;
      headTilt += env * 0.14;
      headYaw += env * 0.06 * waveOsc;
      spineZ -= env * 0.03;
      hipY += Math.abs(Math.sin(mt * 4.2)) * 0.012 * env;
    } else if (mood === "happy") {
      // Lively 3-phase anime jump: anticipation crouch -> parabolic tucked-knee leap -> cushioned landing
      var cycleDur = 0.96;
      var cycIdx = Math.floor(mt / cycleDur);
      var u = (mt % cycleDur) / cycleDur;
      var mirror = cycIdx % 2 === 0 ? 1 : -1;

      if (u < 0.22) {
        // Phase 1: Anticipation crouch (bend knees, lean slightly forward, arms swing down/back)
        var c = Math.sin((u / 0.22) * Math.PI * 0.5);
        hipY = -0.072 * c;
        hipSwayX = 0.03 * mirror * c;
        spineZ = -0.14 * c;
        spineY = 0.06 * mirror * c;
        lThighZ = 0.52 * c;
        lCalfZ = -0.92 * c;
        lFootZ = 0.36 * c;
        rThighZ = 0.52 * c;
        rCalfZ = -0.92 * c;
        rFootZ = 0.36 * c;
        lArmX = 0.18 * c;
        lArmZ = -0.38 * c;
        lForeZ = 0.45 * c;
        rArmX = -0.18 * c;
        rArmZ = -0.38 * c;
        rForeZ = 0.45 * c;
        headPitch = -0.08 * c;
        headTilt = -0.08 * mirror * c;
      } else if (u < 0.72) {
        // Phase 2: Airborne parabolic arc with asymmetric anime knee tuck & joyful arm follow-through
        var a = (u - 0.22) / 0.50;
        var arc = Math.sin(a * Math.PI); // 0 -> 1 -> 0 smooth parabola
        var armLag = Math.sin(Math.min(1, a * 1.15) * Math.PI);
        hipY = arc * 0.165 - 0.01;
        hipSwayX = Math.sin(a * Math.PI) * 0.055 * mirror;
        spineZ = 0.07 * arc;
        spineY = -0.11 * mirror * arc;

        // Asymmetric cute jump legs: lead knee tucks high, trailing leg kicks gently back
        var leadThigh = 0.62 * arc;
        var leadCalf = -1.28 * arc;
        var leadFoot = -0.35 * arc;
        var trailThigh = -0.22 * arc;
        var trailCalf = -0.68 * arc;
        var trailFoot = -0.42 * arc;
        if (mirror > 0) {
          lThighZ = leadThigh;
          lCalfZ = leadCalf;
          lFootZ = leadFoot;
          rThighZ = trailThigh;
          rCalfZ = trailCalf;
          rFootZ = trailFoot;
        } else {
          rThighZ = leadThigh;
          rCalfZ = leadCalf;
          rFootZ = leadFoot;
          lThighZ = trailThigh;
          lCalfZ = trailCalf;
          lFootZ = trailFoot;
        }
        lThighX = 0.10 * arc;
        rThighX = -0.10 * arc;

        // Celebratory open arms with natural bent-elbow follow-through
        lArmX = 1.65 * arc + 0.15;
        lArmY = -0.22 * arc;
        lArmZ = 0.25 * armLag;
        lForeX = 0.38 * armLag;
        lForeZ = 0.35 * arc;
        rArmX = -(1.65 * arc + 0.15);
        rArmY = 0.22 * arc;
        rArmZ = 0.25 * armLag;
        rForeX = -0.38 * armLag;
        rForeZ = 0.35 * arc;
        rHandZ = 0.22 * armLag;

        headPitch = 0.14 * arc;
        headTilt = 0.16 * mirror * arc;
        headYaw = 0.08 * mirror * arc;
      } else {
        // Phase 3: Cushioned elastic landing & springy recovery
        var l = (u - 0.72) / 0.28;
        var squish = Math.sin(l * Math.PI);
        hipY = -0.056 * squish;
        hipSwayX = -0.025 * mirror * squish;
        spineZ = -0.10 * squish;
        lThighZ = 0.42 * squish;
        lCalfZ = -0.76 * squish;
        lFootZ = 0.30 * squish;
        rThighZ = 0.42 * squish;
        rCalfZ = -0.76 * squish;
        rFootZ = 0.30 * squish;
        lArmX = 0.55 * (1 - l) + 0.10;
        lArmZ = 0.16 * squish;
        lForeZ = 0.30 * squish;
        rArmX = -(0.55 * (1 - l) + 0.10);
        rArmZ = 0.16 * squish;
        rForeZ = 0.30 * squish;
        headPitch = -0.06 * squish;
        headTilt = 0.07 * mirror * (1 - l);
      }
    } else if (mood === "thinking") {
      // Expressive curious/thinking pose: clear anime head tilt, right hand raised to chin, left arm folded
      var tEnv = Math.min(1, mt * 3.8);
      var ponder = Math.sin(mt * 2.2);
      headTilt += tEnv * (0.36 + ponder * 0.04);
      headPitch += tEnv * (0.05 + ponder * 0.04);
      headYaw += tEnv * 0.12;
      rArmX = -tEnv * 0.10;
      rArmY = tEnv * 0.95;
      rArmZ = tEnv * 0.28;
      rForeX = -tEnv * 0.32;
      rForeY = tEnv * 1.32;
      rForeZ = tEnv * (1.12 + ponder * 0.06);
      rHandX = tEnv * 0.12;
      rHandY = tEnv * 0.28;
      rHandZ = tEnv * 0.18;
      lArmX = tEnv * 0.12;
      lArmY = -tEnv * 0.85;
      lArmZ = tEnv * 0.18;
      lForeX = tEnv * 0.15;
      lForeY = -tEnv * 1.12;
      lForeZ = tEnv * 0.28;
      spineZ -= tEnv * 0.04;
      hipSwayX += tEnv * 0.025;
    } else if (mood === "focus") {
      // Attentive lean forward toward the panel
      spineZ += 0.05;
      headPitch -= 0.04;
      rArmY = 0.16;
      lArmY = -0.14;
    }

    setBone("Hip", hipSwayX, 0, 0, 0, hipY, 0);
    setBone("Spine01", 0, spineY * 0.5, spineZ * 0.5);
    setBone("Spine02", 0, spineY, spineZ);
    setBone("NeckTwist01", headTilt * 0.35, headYaw * 0.35, headPitch * 0.35);
    setBone("Head", headTilt * 0.65, headYaw * 0.65, headPitch * 0.65);
    setBone("L_Upperarm", lArmX, lArmY, lArmZ);
    setBone("L_Forearm", lForeX, lForeY, lForeZ);
    setBone("R_Upperarm", rArmX, rArmY, rArmZ);
    setBone("R_Forearm", rForeX, rForeY, rForeZ);
    setBone("R_Hand", rHandX, rHandY, rHandZ);
    setBone("L_Thigh", lThighX, 0, lThighZ);
    setBone("L_Calf", 0, 0, lCalfZ);
    setBone("L_Foot", 0, 0, lFootZ);
    setBone("R_Thigh", rThighX, 0, rThighZ);
    setBone("R_Calf", 0, 0, rCalfZ);
    setBone("R_Foot", 0, 0, rFootZ);
  }

  function updateSkeleton(m, dt) {
    blendBones(dt);
    function walk(idx, parentWorld) {
      var node = m.nodes[idx];
      mat4Mul(node.world, parentWorld, node.local);
      var a = smoothBone[node.name];
      if (a) {
        rotateAroundPivot(node.world, a[0], a[1], a[2], a[3], a[4], a[5]);
      }
      for (var i = 0; i < node.children.length; i++) {
        walk(node.children[i], node.world);
      }
    }
    var ident = mat4Create();
    for (var r = 0; r < m.roots.length; r++) {
      walk(m.roots[r], ident);
    }
    var tmp = mat4Create();
    for (var j = 0; j < m.joints.length; j++) {
      mat4Mul(tmp, m.nodes[m.joints[j]].world, m.ibm[j]);
      m.jointMats.set(tmp, j * 16);
    }
  }

  /* ── Render Loop ── */
  var uJointsLoc = gl.getUniformLocation(skinProg, "uJoints[0]");
  var uModelLoc = gl.getUniformLocation(skinProg, "uModel");
  var uViewProjLoc = gl.getUniformLocation(skinProg, "uViewProj");
  var uBaseMapLoc = gl.getUniformLocation(skinProg, "uBaseMap");
  var uNormalMapLoc = gl.getUniformLocation(skinProg, "uNormalMap");
  var uCamPosLoc = gl.getUniformLocation(skinProg, "uCamPos");
  var uMoodGlowLoc = gl.getUniformLocation(skinProg, "uMoodGlow");
  var uLightModeLoc = gl.getUniformLocation(skinProg, "uLightMode");

  var uRingVPLoc = gl.getUniformLocation(ringProg, "uViewProj");
  var uRingTimeLoc = gl.getUniformLocation(ringProg, "uTime");

  var projMat = mat4Create();
  var viewMat = mat4Create();
  var vpMat = mat4Create();
  var modelMat = mat4Create();
  var rotYMat = mat4Create();
  var centerMat = mat4Create();
  // Shift model slightly so Root (x=0.06, z=-0.01) sits at origin before Y-rotation
  centerMat[12] = -0.05;
  centerMat[13] = 0.0;
  centerMat[14] = 0.01;

  function resizeIfNeeded() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.max(1, Math.round(canvas.clientWidth * dpr));
    var h = Math.max(1, Math.round(canvas.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    gl.viewport(0, 0, w, h);
    return w / h;
  }

  var lastNow = 0;
  var lastDrawNow = 0;
  var animation = 0;
  var loading = false;
  var failed = false;
  var failures = 0;
  var retryTimer = 0;
  var renderedFrames = 0;
  var reducedMotionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

  function canRender() {
    if (eventScope.signal.aborted || gl.isContextLost()) return false;
    if (dock.classList.contains("is-minimized")) return false;
    if (!state.desktopMode && document.hidden) return false;
    return true;
  }

  function targetFrameIntervalMs() {
    if (reducedMotionQuery && reducedMotionQuery.matches) return 66; // ~15 FPS
    var activeMotion =
      state.mood !== "idle" ||
      state.dragging ||
      Math.abs(state.targetYaw - state.yaw) > 0.015 ||
      Math.abs(state.targetPitch - state.pitch) > 0.015;
    if (activeMotion || state.desktopMode) return 0; // full native FPS
    return 33; // ~30 FPS idle pacing to save CPU/battery on non-GPU hosts
  }

  function frame(now) {
    animation = 0;
    if (!canRender() || !model) return;
    animation = requestAnimationFrame(frame);
    var minInterval = targetFrameIntervalMs();
    if (minInterval > 0 && lastDrawNow > 0 && now - lastDrawNow < minInterval) {
      return;
    }
    lastDrawNow = now;
    if (!lastNow) lastNow = now;

    var dt = Math.min(0.05, (now - lastNow) / 1000);
    lastNow = now;
    state.time += dt;

    // Smooth orbit/facing inertia
    state.yaw += (state.targetYaw - state.yaw) * Math.min(1, dt * 8);
    state.pitch += (state.targetPitch - state.pitch) * Math.min(1, dt * 8);

    var aspect = resizeIfNeeded();
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    // Camera framing presets (full / portrait / closeup) with smooth interpolation
    var desiredDist = state.desktopMode ? 2.42 : 2.12;
    var desiredY = state.desktopMode ? 0.56 : 0.50;
    if (state.cameraPreset === "portrait") {
      desiredDist = 1.68;
      desiredY = 0.67;
    } else if (state.cameraPreset === "closeup") {
      desiredDist = 1.16;
      desiredY = 0.77;
    }
    state.camDistCur += (desiredDist - state.camDistCur) * Math.min(1, dt * 8);
    state.targetYCur += (desiredY - state.targetYCur) * Math.min(1, dt * 8);
    var camDist = state.camDistCur;
    var targetY = state.targetYCur;
    var camY = targetY + 0.02 + Math.sin(state.pitch) * 0.40;
    var camPos = [0, camY, camDist];
    mat4Perspective(projMat, 0.54, aspect, 0.1, 20.0);
    mat4LookAt(viewMat, camPos, [0, targetY, 0], [0, 1, 0]);
    mat4Mul(vpMat, projMat, viewMat);

    // 1) Optional Subtle Holographic Floor Ring
    if (state.showRing) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.disable(gl.DEPTH_TEST);
      gl.useProgram(ringProg);
      gl.uniformMatrix4fv(uRingVPLoc, false, vpMat);
      gl.uniform1f(uRingTimeLoc, state.time);
      gl.bindVertexArray(ringVao);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    // 2) Skinned ELARA 3D Model (rotate -90° around Y so +X front faces +Z camera!)
    computeAnimations(state.time);
    updateSkeleton(model, dt);

    var spinOffset = state.mood === "spin" ? (state.time - state.moodStarted) * 4.6 : 0;
    var finalYaw = -Math.PI * 0.5 + state.yaw + spinOffset;
    mat4FromEulerXYZ(rotYMat, 0, finalYaw, 0);
    mat4Mul(modelMat, rotYMat, centerMat);

    gl.disable(gl.BLEND);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.disable(gl.CULL_FACE);

    gl.useProgram(skinProg);
    gl.uniformMatrix4fv(uJointsLoc, false, model.jointMats);
    gl.uniformMatrix4fv(uModelLoc, false, modelMat);
    gl.uniformMatrix4fv(uViewProjLoc, false, vpMat);
    gl.uniform3fv(uCamPosLoc, camPos);
    gl.uniform1f(uMoodGlowLoc, state.mood === "happy" ? 1.0 : state.mood === "thinking" ? 0.6 : 0.25);
    gl.uniform1f(
      uLightModeLoc,
      state.lightPreset === "neon" ? 1.0 : state.lightPreset === "warm" ? 2.0 : 0.0
    );

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, model.baseTex);
    gl.uniform1i(uBaseMapLoc, 0);

    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, model.normalTex);
    gl.uniform1i(uNormalMapLoc, 1);

    gl.bindVertexArray(model.vao);
    gl.drawElements(gl.TRIANGLES, model.indexCount, model.indexType, 0);
    gl.bindVertexArray(null);
    renderedFrames++;
    if (renderedFrames >= 1) {
      backend.show("ready");
    }
  }

  function resume() {
    if (!canRender()) {
      cancelAnimationFrame(animation);
      animation = 0;
      lastNow = 0;
      return;
    }
    if (model) {
      if (!animation) animation = requestAnimationFrame(frame);
      return;
    }
    if (loading || failed || retryTimer) return;
    loading = true;
    loadGLB()
      .then(function (loaded) {
        loading = false;
        model = loaded;
        resume();
      })
      .catch(function () {
        loading = false;
        if (eventScope.signal.aborted || gl.isContextLost()) return;
        backend.discardBytes();
        failures++;
        if (failures <= 3) {
          retryTimer = setTimeout(function () {
            retryTimer = 0;
            resume();
          }, 700 * failures);
        } else {
          failed = true;
          backend.show("fallback");
        }
      });
  }

  dock.addEventListener("elara:visibility", resume, { signal: eventScope.signal });
  document.addEventListener("visibilitychange", resume, { signal: eventScope.signal });
  return {
    resume: resume,
    setMood: function (mood) {
      if (state.mood !== mood) {
        state.mood = mood;
        state.moodStarted = state.time;
      }
    },
    setFacingYaw: function (rad) {
      if (Number.isFinite(rad)) state.targetYaw = rad;
    },
    setExternalGaze: function (nx, ny) {
      if (Number.isFinite(nx)) state.pointerX = Math.max(-1, Math.min(1, nx));
      if (Number.isFinite(ny)) state.pointerY = Math.max(-1, Math.min(1, ny));
    },
    setShowRing: function (flag) {
      state.showRing = Boolean(flag);
    },
    setDesktopMode: function (flag) {
      state.desktopMode = Boolean(flag);
      resume();
    },
    setCameraPreset: function (preset) {
      if (preset === "full" || preset === "portrait" || preset === "closeup") {
        state.cameraPreset = preset;
      }
    },
    setLightPreset: function (preset) {
      if (preset === "mist" || preset === "neon" || preset === "warm") {
        state.lightPreset = preset;
      }
    },
    setModelUrl: function (url) {
      if (!url || wrap.dataset.elaraModel === url) return;
      wrap.dataset.elaraModel = url;
      model = null;
      loading = false;
      failed = false;
      failures = 0;
      backend.discardBytes();
      backend.show("loading");
      resume();
    },
    turn: function () {
      state.targetYaw += Math.PI / 4;
      savePose();
    },
    retry: function () {
      failures = 0;
      failed = false;
      backend.show("loading");
      resume();
    },
    dispose: function () {
      eventScope.abort();
      cancelAnimationFrame(animation);
      clearTimeout(retryTimer);
    },
  };
});
