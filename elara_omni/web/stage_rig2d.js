// ELARA Live2D Studio WebGL2 Engine v3.0 — Zero-Distortion Metric Space + Extreme Mobility:
//   - Isotropic Metric-Space FK & LBS (eliminates 3:4 / 9:16 aspect-ratio parallelogram shear!)
//   - WebGL2 Hardware Stencil Clipping (`stencil: true`: 08_eyes_iris clipped cleanly inside 07_eyes_sclera!)
//   - 4x4 Cubic Bezier Surface FFD + 2-Stage Coupled Damped S-Curve Pendulum Chains (hair & skirt whip!)
//   - Interactive Hit-Zones (head-pat with sparkle burst, face wink, body bounce), Nod/Shake motions,
//     independent L/R eye blink & wink, cheek blush glow, idle choreography, and 60fps WebAudio lip-sync.
window.mountElaraRig2DStage = function mountElaraRig2DStage(canvas, wrapEl, opts = {}) {
  const ctxOpts = {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
    stencil: true,
    preserveDrawingBuffer: false,
  };
  const gl = canvas.getContext("webgl2", ctxOpts) || canvas.getContext("webgl", ctxOpts);

  if (!gl) {
    if (opts.onState) opts.onState("fallback");
    return { dispose() {}, pause() {}, resume() {} };
  }

  let disposed = false;
  let paused = false;
  let rafId = 0;
  let rig = null;
  let renderMode = "single_mesh"; // "single_mesh" | "multi_layer"
  let imgW = 768;
  let imgH = 1024;
  let aspect = 0.75; // imgW / imgH (CRITICAL for zero-shear isotropic metric rotations!)

  // Interactive studio toggles
  let showBones = Boolean(opts.showBones);
  let showMesh = Boolean(opts.showMesh);
  let cameraPreset = opts.cameraPreset || "full";
  let panX = 0;
  let panY = 0;
  let zoomMul = 1.0;

  // Full 52D-compatible manual parameters
  const manualParams = {
    ParamAngleX: 0,
    ParamAngleY: 0,
    ParamAngleZ: 0,
    ParamBodyAngleX: 0,
    ParamBodyAngleZ: 0,
    ParamEyeLOpen: 1.0,
    ParamEyeROpen: 1.0,
    ParamEyeBallX: 0,
    ParamEyeBallY: 0,
    ParamBrowLY: 0,
    ParamMouthOpenY: 0,
    ParamMouthForm: 0.2,
    ParamCheek: 0,
    ParamBreath: 0.5,
    ParamPhysicsGain: 1.0,
  };

  // Smoothly eased expression targets (interpolated every frame so transitions feel liquid!)
  const expGoal = {
    ParamAngleZ: 0,
    ParamAngleY: 0,
    ParamEyeLOpen: 1.0,
    ParamEyeROpen: 1.0,
    ParamEyeBallX: 0,
    ParamBrowLY: 0,
    ParamMouthOpenY: 0,
    ParamMouthForm: 0.2,
    ParamCheek: 0,
  };
  const expCur = Object.assign({}, expGoal);

  // Active one-shot choreography motion (pat / wink / nod / shake / wave)
  let activeMotion = null; // { kind, t, duration }

  // Pointer tracking + organic idle wander
  let pointerNX = 0;
  let pointerNY = 0;
  let lastPointerMs = performance.now();
  let smoothGX = 0;
  let smoothGY = 0;
  let prevHeadAngleX = 0;
  let prevHeadAngleZ = 0;
  let bounceImpulse = 0;
  let bounceVel = 0;

  // Auto natural blinking (with occasional lively double-blink)
  let nextBlinkAt = performance.now() + 2400;
  let blinkPhase = 0;
  let doubleBlinkQueued = false;

  // Real-time 60fps WebAudio lip-sync
  let audioCtx = null;
  let audioAnalyser = null;
  let audioData = null;
  const connectedEls = new WeakSet();
  let externalMouth = 0;
  let smoothMouth = 0;

  // 2-stage coupled pendulum state per physics chain & FK world transforms
  const physState = new Map(); // id -> { a1, v1, a2, v2 }
  const boneWorld = new Map();

  // Subtle interactive particles on overlay (for head-pat / happy reaction)
  const particles = [];

  // Single continuous mesh + multi-layer records
  let singleMesh = null;
  const multiLayers = [];

  // Crisp 2D overlay canvas for cheek blush, sparkles, hairline FK bones & wireframe
  const ovCanvas = document.createElement("canvas");
  ovCanvas.className = "rig2d-overlay-canvas";
  ovCanvas.style.cssText =
    "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:2;";
  if (wrapEl) {
    wrapEl.querySelectorAll(".rig2d-overlay-canvas").forEach((n) => n.remove());
    wrapEl.appendChild(ovCanvas);
  }
  const ovCtx = ovCanvas.getContext("2d");

  // ── WebGL2 Textured Mesh Shader with Stencil Alpha-Cutoff Support ──
  const vsSrc = `
    attribute vec2 a_pos;
    attribute vec2 a_uv;
    varying vec2 v_uv;
    void main() {
      v_uv = a_uv;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;
  const fsSrc = `
    precision mediump float;
    uniform sampler2D u_tex;
    uniform float u_alpha;
    uniform float u_alphaCut;
    varying vec2 v_uv;
    void main() {
      vec4 c = texture2D(u_tex, v_uv);
      if (u_alphaCut > 0.0 && c.a < u_alphaCut) discard;
      gl_FragColor = vec4(c.rgb * c.a * u_alpha, c.a * u_alpha);
    }
  `;
  function compileShader(type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    return sh;
  }
  const prog = gl.createProgram();
  gl.attachShader(prog, compileShader(gl.VERTEX_SHADER, vsSrc));
  gl.attachShader(prog, compileShader(gl.FRAGMENT_SHADER, fsSrc));
  gl.linkProgram(prog);
  const locPos = gl.getAttribLocation(prog, "a_pos");
  const locUv = gl.getAttribLocation(prog, "a_uv");
  const locTex = gl.getUniformLocation(prog, "u_tex");
  const locAlpha = gl.getUniformLocation(prog, "u_alpha");
  const locAlphaCut = gl.getUniformLocation(prog, "u_alphaCut");

  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  // Isotropic metric space helpers (zero aspect-ratio shear!)
  function uvToMetricX(u) { return (u - 0.5) * aspect; }
  function uvToMetricY(v) { return v - 0.5; }
  function metricToUvX(mx) { return mx / Math.max(0.1, aspect) + 0.5; }
  function metricToUvY(my) { return my + 0.5; }

  function buildMeshBuffers(nx, ny) {
    const verts = (nx + 1) * (ny + 1);
    const uvs = new Float32Array(verts * 2);
    const posArr = new Float32Array(verts * 2);
    let k = 0;
    for (let j = 0; j <= ny; j++) {
      const v = j / ny;
      for (let i = 0; i <= nx; i++) {
        const u = i / nx;
        uvs[k] = u;
        uvs[k + 1] = v;
        k += 2;
      }
    }
    const idx = [];
    for (let j = 0; j < ny; j++) {
      for (let i = 0; i < nx; i++) {
        const a = j * (nx + 1) + i;
        const b = a + 1;
        const c = a + (nx + 1);
        const d = c + 1;
        idx.push(a, b, c, b, d, c);
      }
    }
    const indices = new Uint16Array(idx);
    const uvBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, uvBuf);
    gl.bufferData(gl.ARRAY_BUFFER, uvs, gl.STATIC_DRAW);

    const posBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, posArr, gl.DYNAMIC_DRAW);

    const idxBuf = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idxBuf);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);

    return { uvs, posArr, indices, uvBuf, posBuf, idxBuf };
  }

  function pointToSegDistSq(x, y, ax, ay, bx, by) {
    const dx = bx - ax;
    const dy = by - ay;
    const l2 = dx * dx + dy * dy;
    let t = l2 > 1e-6 ? ((x - ax) * dx + (y - ay) * dy) / l2 : 0;
    t = Math.max(0, Math.min(1, t));
    const px = ax + t * dx;
    const py = ay + t * dy;
    const ex = x - px;
    const ey = y - py;
    return ex * ex + ey * ey;
  }

  // Smooth top-4 LBS weights in ISOTROPIC METRIC SPACE (circular falloff, zero shear!)
  function computeSingleMeshWeights(uvs, bones) {
    const nVerts = uvs.length / 2;
    const boneIds = bones.map((b) => b.id);
    const idxOut = new Int16Array(nVerts * 4);
    const wOut = new Float32Array(nVerts * 4);
    const bSegs = bones.map((b) => ({
      ax: uvToMetricX(b.pivot[0]),
      ay: uvToMetricY(b.pivot[1]),
      bx: uvToMetricX(b.tip[0]),
      by: uvToMetricY(b.tip[1]),
      inf: Math.max(0.08, Number(b.influence || 0.16)),
    }));
    for (let i = 0; i < nVerts; i++) {
      const mx = uvToMetricX(uvs[i * 2]);
      const my = uvToMetricY(uvs[i * 2 + 1]);
      const scored = [];
      for (let bi = 0; bi < bSegs.length; bi++) {
        const s = bSegs[bi];
        const d2 = pointToSegDistSq(mx, my, s.ax, s.ay, s.bx, s.by);
        const w = Math.exp(-d2 / (s.inf * s.inf * 1.15)) + 0.0015 / (d2 + 0.03);
        scored.push([bi, w]);
      }
      scored.sort((a, b) => b[1] - a[1]);
      let sum = 0;
      for (let k = 0; k < 4; k++) {
        const pair = scored[k] || [0, 0];
        idxOut[i * 4 + k] = pair[0];
        wOut[i * 4 + k] = pair[1];
        sum += pair[1];
      }
      if (sum > 1e-6) {
        for (let k = 0; k < 4; k++) wOut[i * 4 + k] /= sum;
      }
    }
    return { boneIds, idxOut, wOut };
  }

  // 4x4 Cubic Bezier Surface FFD (Bernstein basis) for organic 2.5D perspective & S-wave curves
  function evalBezier4x4Delta(tu, tv, dxGrid, dyGrid) {
    const u = Math.max(0, Math.min(1, tu));
    const v = Math.max(0, Math.min(1, tv));
    const iu = 1 - u;
    const iv = 1 - v;
    const bu0 = iu * iu * iu;
    const bu1 = 3 * u * iu * iu;
    const bu2 = 3 * u * u * iu;
    const bu3 = u * u * u;
    const bv0 = iv * iv * iv;
    const bv1 = 3 * v * iv * iv;
    const bv2 = 3 * v * v * iv;
    const bv3 = v * v * v;
    const bv = [bv0, bv1, bv2, bv3];
    const bu = [bu0, bu1, bu2, bu3];
    let outX = 0;
    let outY = 0;
    for (let j = 0; j < 4; j++) {
      const wj = bv[j];
      const row = j * 4;
      for (let i = 0; i < 4; i++) {
        const w = wj * bu[i];
        outX += dxGrid[row + i] * w;
        outY += dyGrid[row + i] * w;
      }
    }
    return [outX, outY];
  }

  function loadTexture(url) {
    return new Promise((resolve) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => {
        if (disposed) { resolve(null); return; }
        const tex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
        resolve(tex);
      };
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }

  function resize() {
    if (!wrapEl) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cw = Math.max(160, Math.round(wrapEl.clientWidth || 320));
    const ch = Math.max(200, Math.round(wrapEl.clientHeight || 420));
    if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
      ovCanvas.width = canvas.width;
      ovCanvas.height = canvas.height;
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
  }

  function getViewTransform() {
    const cw = canvas.width || 320;
    const ch = canvas.height || 420;
    const viewAspect = cw / Math.max(1, ch);
    let baseScale = 0.94;
    let focusY = 0.49;
    if (cameraPreset === "portrait") {
      baseScale = 1.54;
      focusY = 0.27;
    } else if (cameraPreset === "closeup") {
      baseScale = 2.5;
      focusY = rig?.landmarks?.face_cy ?? 0.14;
    }
    const s = baseScale * zoomMul;
    let sx, sy;
    if (aspect > viewAspect) {
      sx = s;
      sy = s * (viewAspect / aspect);
    } else {
      sy = s;
      sx = s * (aspect / viewAspect);
    }
    const offX = panX;
    const offY = (focusY - 0.5) * 2.0 * sy + panY;
    return { sx, sy, offX, offY };
  }

  function imgToNdc(u, v, vt) {
    return [(u - 0.5) * 2.0 * vt.sx + vt.offX, -(v - 0.5) * 2.0 * vt.sy + vt.offY];
  }
  function ndcToCanvasPx(nx, ny) {
    return [(nx * 0.5 + 0.5) * ovCanvas.width, (0.5 - ny * 0.5) * ovCanvas.height];
  }
  function clientToImgCoords(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const nx = ((clientX - rect.left) / Math.max(1, rect.width)) * 2.0 - 1.0;
    const ny = 1.0 - ((clientY - rect.top) / Math.max(1, rect.height)) * 2.0;
    const vt = getViewTransform();
    return [(nx - vt.offX) / (2.0 * vt.sx) + 0.5, -(ny - vt.offY) / (2.0 * vt.sy) + 0.5];
  }

  function spawnSparkles(u, v, count = 6, symbol = "✦") {
    for (let i = 0; i < count; i++) {
      const ang = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.6;
      const spd = 0.03 + Math.random() * 0.055;
      particles.push({
        u: u + (Math.random() - 0.5) * 0.05,
        v: v + (Math.random() - 0.5) * 0.03,
        vu: Math.cos(ang) * spd,
        vv: Math.sin(ang) * spd - 0.045,
        life: 0,
        maxLife: 0.75 + Math.random() * 0.45,
        size: 11 + Math.random() * 7,
        symbol: i % 2 === 0 ? symbol : "♡",
        color: i % 2 === 0 ? "#818CF8" : "#F472B6",
      });
    }
  }

  // Step 2-Stage Coupled Damped Spring-Pendulum Chain + Isotropic Metric FK Tree!
  function stepFKAndPhysics(dt, nowSec) {
    if (!rig || !Array.isArray(rig.bones)) {
      return { headX: 0, headY: 0, headZ: 0, bodyX: 0, bodyZ: 0, breathWave: 0 };
    }
    // Smoothly ease expression parameters
    const easeK = Math.min(1, dt * 8.5);
    for (const k of Object.keys(expGoal)) {
      expCur[k] += (expGoal[k] - expCur[k]) * easeK;
    }

    // Active choreography motion offsets (nod / shake / pat / wink)
    let mHeadX = 0;
    let mHeadY = 0;
    let mHeadZ = 0;
    if (activeMotion) {
      activeMotion.t += dt;
      const p = activeMotion.t / activeMotion.duration;
      if (p >= 1.0) {
        if (activeMotion.revertDefault) applyExpressionGoal("default");
        activeMotion = null;
      } else {
        const env = Math.sin(p * Math.PI);
        if (activeMotion.kind === "nod") {
          mHeadY = -Math.sin(p * Math.PI * 4) * 14 * env;
        } else if (activeMotion.kind === "shake") {
          mHeadX = Math.sin(p * Math.PI * 4) * 18 * env;
          mHeadZ = Math.sin(p * Math.PI * 4) * 4 * env;
        } else if (activeMotion.kind === "pat") {
          mHeadZ = Math.sin(p * Math.PI * 3) * 5.5 * env;
          mHeadY = -4.5 * env;
        }
      }
    }

    const breathWave = Math.sin(nowSec * 1.75) * (0.35 + manualParams.ParamBreath * 0.65);
    const swayWave = Math.sin(nowSec * 0.78) * 0.45;
    const physGain = Math.max(0, Math.min(2.2, manualParams.ParamPhysicsGain));

    // Organic idle micro-gaze wander when cursor hasn't moved recently
    const idleSec = (performance.now() - lastPointerMs) / 1000;
    const idleGX = idleSec > 2.4 ? Math.sin(nowSec * 0.55) * 0.28 + Math.sin(nowSec * 1.17) * 0.12 : 0;
    const idleGY = idleSec > 2.4 ? Math.sin(nowSec * 0.42 + 1.1) * 0.16 : 0;
    const targetGX = idleSec > 2.4 ? idleGX : pointerNX;
    const targetGY = idleSec > 2.4 ? idleGY : pointerNY;
    smoothGX += (targetGX - smoothGX) * Math.min(1, dt * 6.5);
    smoothGY += (targetGY - smoothGY) * Math.min(1, dt * 6.5);

    const bAcc = -42.0 * bounceImpulse - 7.4 * bounceVel;
    bounceVel += bAcc * dt;
    bounceImpulse += bounceVel * dt;

    const headX = Math.max(-30, Math.min(30, manualParams.ParamAngleX + smoothGX * 17 + mHeadX));
    const headY = Math.max(-30, Math.min(30, manualParams.ParamAngleY + expCur.ParamAngleY + smoothGY * 12 + mHeadY));
    const headZ = Math.max(-25, Math.min(25, manualParams.ParamAngleZ + expCur.ParamAngleZ + smoothGX * 4.5 + swayWave * 1.2 + mHeadZ));
    const bodyX = Math.max(-15, Math.min(15, manualParams.ParamBodyAngleX + headX * 0.24));
    const bodyZ = Math.max(-12, Math.min(12, manualParams.ParamBodyAngleZ + headZ * 0.28 + swayWave * 0.8));

    const headAccX = (headX - prevHeadAngleX) / Math.max(0.008, dt);
    const headAccZ = (headZ - prevHeadAngleZ) / Math.max(0.008, dt);
    prevHeadAngleX = headX;
    prevHeadAngleZ = headZ;

    boneWorld.clear();
    const deg2rad = Math.PI / 180;
    // In single_mesh mode, clamp joint angles softly to guarantee ZERO distortion on 1 flat sheet!
    const singleScale = renderMode === "single_mesh" ? 0.36 : 1.0;

    for (const b of rig.bones) {
      const parentW = b.parent ? boneWorld.get(b.parent) : null;
      const p0mx = uvToMetricX(b.pivot[0]);
      const p0my = uvToMetricY(b.pivot[1]);
      const t0mx = uvToMetricX(b.tip[0]);
      const t0my = uvToMetricY(b.tip[1]);

      let localAngle = 0;
      let localDmy = 0;
      let localDmx = 0;

      if (b.id === "root") {
        localAngle = swayWave * 0.32 * deg2rad * singleScale;
        localDmy = bounceImpulse * 0.007;
      } else if (b.id === "pelvis") {
        localAngle = bodyZ * 0.22 * deg2rad * singleScale;
      } else if (b.id === "chest") {
        localAngle = bodyZ * 0.45 * deg2rad * singleScale;
        localDmx = (bodyX / 15.0) * 0.006 * singleScale;
        localDmy = -breathWave * 0.0038;
      } else if (b.id === "neck") {
        localAngle = headZ * 0.32 * deg2rad * singleScale;
      } else if (b.id === "head") {
        localAngle = headZ * 0.68 * deg2rad * singleScale;
        localDmy = -headY * 0.00035 * singleScale;
      } else if (b.physics) {
        let st = physState.get(b.id);
        if (!st) { st = { a1: 0, v1: 0, a2: 0, v2: 0 }; physState.set(b.id, st); }
        const k = Math.max(6, Number(b.stiffness || 18));
        const damp = Math.max(2.0, Number(b.damping || 4.4));
        const limit = (Number(b.angle_limit || 16) * deg2rad) * Math.max(0.3, physGain) * singleScale;

        let drive = (-headAccZ * 0.0011 - headAccX * 0.00095 - bounceVel * 0.042) * physGain;
        if (b.id === "hair_L") drive += Math.sin(nowSec * 1.9 + 0.4) * 0.028 * physGain;
        if (b.id === "hair_R") drive += Math.sin(nowSec * 1.9 + 2.2) * 0.028 * physGain;
        if (b.id === "hair_back") drive += Math.sin(nowSec * 1.35) * 0.036 * physGain;
        if (b.id === "hair_front") drive += Math.sin(nowSec * 2.2 + 1.0) * 0.022 * physGain;
        if (b.id === "skirt_center") drive = (-bodyZ * 0.012 - swayWave * 0.028 - bounceVel * 0.025) * physGain;
        if (b.id === "arm_L") drive = (breathWave * 0.024 + Math.sin(nowSec * 1.0) * 0.015) * physGain;
        if (b.id === "arm_R") drive = (-breathWave * 0.024 - Math.sin(nowSec * 1.0 + 0.8) * 0.015) * physGain;

        // Stage 1: root pendulum
        const acc1 = -k * st.a1 - damp * st.v1 + drive * k;
        st.v1 += acc1 * dt;
        st.a1 = Math.max(-limit, Math.min(limit, st.a1 + st.v1 * dt));

        // Stage 2: coupled tip pendulum (trails stage 1 -> silky S-curve whip!)
        const k2 = k * 0.72;
        const d2 = damp * 0.82;
        const acc2 = -k2 * (st.a2 - st.a1 * 0.85) - d2 * st.v2 - st.v1 * 0.55;
        st.v2 += acc2 * dt;
        st.a2 = Math.max(-limit * 1.35, Math.min(limit * 1.35, st.a2 + st.v2 * dt));

        localAngle = st.a1;
      }

      let mx = p0mx + localDmx;
      let my = p0my + localDmy;
      let worldAngle = localAngle;
      if (parentW) {
        const ca = Math.cos(parentW.angle);
        const sa = Math.sin(parentW.angle);
        const rx = p0mx - parentW.restMx;
        const ry = p0my - parentW.restMy;
        mx = parentW.mx + rx * ca - ry * sa + localDmx;
        my = parentW.my + rx * sa + ry * ca + localDmy;
        worldAngle = parentW.angle + localAngle;
      }
      const c2 = Math.cos(worldAngle);
      const s2 = Math.sin(worldAngle);
      const bvx = t0mx - p0mx;
      const bvy = t0my - p0my;
      const tmx = mx + bvx * c2 - bvy * s2;
      const tmy = my + bvx * s2 + bvy * c2;
      boneWorld.set(b.id, {
        restMx: p0mx, restMy: p0my,
        mx, my,
        px: metricToUvX(mx), py: metricToUvY(my),
        tx: metricToUvX(tmx), ty: metricToUvY(tmy),
        angle: worldAngle, ca: c2, sa: s2,
      });
    }
    return { headX, headY, headZ, bodyX, bodyZ, breathWave };
  }

  // Zero-Distortion Metric-Space Single-Image LBS (no cheek-smearing coarse pinches!)
  function deformSingleMesh(vt, frameState) {
    if (!singleMesh || !singleMesh.weights) return;
    const lm = rig.landmarks || {};
    const { boneIds, idxOut, wOut } = singleMesh.weights;
    const uvs = singleMesh.uvs;
    const pos = singleMesh.posArr;
    const nVerts = uvs.length / 2;
    const chestY = Number(lm.chest_y ?? 0.32);
    const fcx = Number(lm.face_cx ?? 0.5);
    const fcy = Number(lm.face_cy ?? 0.14);
    const frx = Math.max(0.06, Number(lm.face_rx ?? 0.085));
    const fry = Math.max(0.06, Number(lm.face_ry ?? 0.065));
    const { headX, headY, breathWave } = frameState;

    for (let i = 0; i < nVerts; i++) {
      let u = uvs[i * 2];
      let v = uvs[i * 2 + 1];

      // Subtle, distortion-free 2.5D head parallax shift (smooth wide Gaussian dome, zero pinch!)
      const du = (u - fcx) / (frx * 1.45);
      const dv = (v - fcy) / (fry * 1.45);
      const r2 = du * du + dv * dv;
      if (r2 < 2.8) {
        const dome = Math.exp(-r2 * 0.65);
        u += (headX / 30.0) * 0.0085 * dome;
        v -= (headY / 30.0) * 0.006 * dome;
      }

      // Gentle rhythmic chest breath lift
      const cNorm = (v - chestY) / 0.14;
      const dtc = Math.exp(-(cNorm * cNorm));
      u += (u - fcx) * breathWave * 0.0075 * dtc;
      v -= breathWave * 0.0025 * dtc;

      // Top-4 Bone Linear Blend Skinning in ISOTROPIC METRIC SPACE (zero shear!)
      const vmx = uvToMetricX(u);
      const vmy = uvToMetricY(v);
      let wmx = 0;
      let wmy = 0;
      const base4 = i * 4;
      for (let k = 0; k < 4; k++) {
        const w = wOut[base4 + k];
        if (w <= 0) continue;
        const bw = boneWorld.get(boneIds[idxOut[base4 + k]]);
        if (!bw) { wmx += vmx * w; wmy += vmy * w; continue; }
        const rx = vmx - bw.restMx;
        const ry = vmy - bw.restMy;
        wmx += (bw.mx + rx * bw.ca - ry * bw.sa) * w;
        wmy += (bw.my + rx * bw.sa + ry * bw.ca) * w;
      }
      const [ndcX, ndcY] = imgToNdc(metricToUvX(wmx), metricToUvY(wmy), vt);
      pos[i * 2] = ndcX;
      pos[i * 2 + 1] = ndcY;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, singleMesh.posBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pos);
  }

  // Extreme-Mobility Multi-Layer Deformation (Metric FK + 4x4 Cubic Bezier FFD + 2-Stage S-Wave!)
  function deformMultiLayer(ly, vt, frameState) {
    const lm = rig.landmarks || {};
    const bw = boneWorld.get(ly.meta.bone_id) || {
      restMx: 0, restMy: 0, mx: 0, my: 0, ca: 1, sa: 0, angle: 0,
    };
    const lid = ly.meta.id;
    const zDepth = Number(ly.meta.z_depth || 0);
    const { headX, headY, bodyX, breathWave, blinkMul, mouthOpen } = frameState;

    const fcx = Number(lm.face_cx ?? 0.5);
    const eyeY = Number(lm.eye_y ?? 0.13);
    const mouthX = Number(lm.mouth_x ?? fcx);
    const mouthY = Number(lm.mouth_y ?? 0.17);

    const eyeLOpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeLOpen * expCur.ParamEyeLOpen * blinkMul));
    const eyeROpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeROpen * expCur.ParamEyeROpen * blinkMul));
    const eyeBallX = Math.max(-1, Math.min(1, manualParams.ParamEyeBallX + expCur.ParamEyeBallX + smoothGX * 0.78));
    const eyeBallY = Math.max(-1, Math.min(1, manualParams.ParamEyeBallY + smoothGY * 0.62));
    const browY = Math.max(-1, Math.min(1, manualParams.ParamBrowLY + expCur.ParamBrowLY));
    const mForm = Math.max(-1, Math.min(1, manualParams.ParamMouthForm + (expCur.ParamMouthForm - 0.2)));

    // Metric-space 2.5D spherical depth parallax
    const hxNorm = headX / 30.0;
    const hyNorm = headY / 30.0;
    const parallaxMx = hxNorm * 0.024 * zDepth;
    const parallaxMy = -hyNorm * 0.016 * zDepth;

    // Build 4x4 Cubic Bezier FFD displacement lattice for organic head perspective or S-wave hair!
    const useBezier = (
      lid === "head_face" || lid === "hair_back" || lid === "hair_side" ||
      lid === "hair_front" || lid === "body_clothes"
    );
    const dxGrid = new Float32Array(16);
    const dyGrid = new Float32Array(16);
    if (useBezier) {
      if (lid === "head_face") {
        // Genuine 2.5D head perspective foreshortening (near cheek expands, far cheek compresses!)
        for (let j = 0; j < 4; j++) {
          const tv = j / 3;
          const midV = Math.sin(tv * Math.PI);
          for (let i = 0; i < 4; i++) {
            const tu = i / 3;
            const side = (tu - 0.5) * 2.0; // -1..+1
            dxGrid[j * 4 + i] = hxNorm * (0.008 * midV - 0.005 * side * side * Math.sign(hxNorm || 1));
            dyGrid[j * 4 + i] = -hyNorm * 0.007 * (1.0 - Math.abs(side) * 0.35);
          }
        }
      } else if (lid === "hair_back" || lid === "hair_side" || lid === "hair_front") {
        const pId = lid === "hair_back" ? "hair_back" : (lid === "hair_side" ? "hair_L" : "hair_front");
        const st = physState.get(pId) || { a1: 0, a2: 0 };
        const whipGain = lid === "hair_back" ? 0.065 : (lid === "hair_side" ? 0.045 : 0.028);
        for (let j = 0; j < 4; j++) {
          const tv = j / 3;
          // Root pinned (tv=0 -> 0), Mid swings by a1, Tip whips by S-curve a2!
          const sCurve = tv * tv * (st.a1 * 0.6 + (st.a2 - st.a1 * 0.5) * tv * 1.45);
          for (let i = 0; i < 4; i++) {
            dxGrid[j * 4 + i] = sCurve * whipGain;
            dyGrid[j * 4 + i] = -Math.abs(sCurve) * whipGain * 0.18;
          }
        }
      } else if (lid === "body_clothes") {
        const sk = physState.get("skirt_center") || { a1: 0, a2: 0 };
        const bx = bodyX / 15.0;
        for (let j = 0; j < 4; j++) {
          const tv = j / 3;
          const skirtSway = tv > 0.45 ? (tv - 0.45) * (tv - 0.45) * (sk.a1 + sk.a2 * 0.9) * 0.07 : 0;
          for (let i = 0; i < 4; i++) {
            const side = (i / 3) - 0.5;
            dxGrid[j * 4 + i] = bx * 0.008 * (1.0 - tv * 0.5) + skirtSway;
            dyGrid[j * 4 + i] = -breathWave * 0.004 * Math.exp(-((tv - 0.35) * 4) * ((tv - 0.35) * 4)) + side * bx * 0.003;
          }
        }
      }
    }

    const uvs = ly.uvs;
    const pos = ly.posArr;
    const nVerts = uvs.length / 2;
    for (let i = 0; i < nVerts; i++) {
      let u = uvs[i * 2];
      let v = uvs[i * 2 + 1];

      // Independent L/R eye open interpolation (enables crisp Winks!)
      const leftBlend = Math.max(0, Math.min(1, (fcx - u) / 0.018 + 0.5));
      const localEyeOpen = eyeLOpen * leftBlend + eyeROpen * (1.0 - leftBlend);

      if (lid === "eyes_iris") {
        // Wide responsive gaze tracking — safely stencil-clipped by 07_eyes_sclera!
        u += eyeBallX * 0.0125;
        v -= eyeBallY * 0.0095;
        v = eyeY + (v - eyeY) * Math.max(0.14, Math.min(1.12, localEyeOpen));
      } else if (lid === "eyes_sclera") {
        v = eyeY + (v - eyeY) * Math.max(0.06, Math.min(1.18, localEyeOpen));
      } else if (lid === "eyes_lid") {
        // Upper lid folds gently downward with slight happy smile arch when squinting
        const happyArch = Math.max(0, mForm) * (1.0 - Math.min(1, localEyeOpen)) * 0.0045;
        v = eyeY + (v - eyeY) * Math.max(0.10, Math.min(1.18, localEyeOpen)) - happyArch;
      } else if (lid === "brows") {
        v -= browY * 0.012 + (localEyeOpen - 1.0) * 0.009;
      } else if (lid === "mouth") {
        const openScale = 0.70 + mouthOpen * 1.35;
        const widthScale = 1.0 + mForm * 0.16 - mouthOpen * 0.08;
        u = mouthX + (u - mouthX) * widthScale;
        v = mouthY + (v - mouthY) * openScale;
        // Subtle smile corner lift
        const dxM = (u - mouthX) / 0.025;
        v -= mForm * 0.0022 * (dxM * dxM);
      }

      let vmx = uvToMetricX(u);
      let vmy = uvToMetricY(v);
      if (useBezier) {
        const [bdx, bdy] = evalBezier4x4Delta(u, v, dxGrid, dyGrid);
        vmx += bdx;
        vmy += bdy;
      }

      // Isotropic metric-space FK bone rotation (ZERO aspect shear!)
      const rx = vmx - bw.restMx;
      const ry = vmy - bw.restMy;
      const wmx = bw.mx + rx * bw.ca - ry * bw.sa + parallaxMx;
      const wmy = bw.my + rx * bw.sa + ry * bw.ca + parallaxMy;

      const [ndcX, ndcY] = imgToNdc(metricToUvX(wmx), metricToUvY(wmy), vt);
      pos[i * 2] = ndcX;
      pos[i * 2 + 1] = ndcY;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, ly.posBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pos);
  }

  function drawMeshObj(m, alphaCut = 0.0) {
    if (!m || !m.tex) return;
    gl.uniform1f(locAlphaCut, alphaCut);
    gl.bindTexture(gl.TEXTURE_2D, m.tex);
    gl.bindBuffer(gl.ARRAY_BUFFER, m.posBuf);
    gl.enableVertexAttribArray(locPos);
    gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

    gl.bindBuffer(gl.ARRAY_BUFFER, m.uvBuf);
    gl.enableVertexAttribArray(locUv);
    gl.vertexAttribPointer(locUv, 2, gl.FLOAT, false, 0, 0);

    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.idxBuf);
    gl.drawElements(gl.TRIANGLES, m.indices.length, gl.UNSIGNED_SHORT, 0);
  }

  function drawOverlay(vt, dt) {
    if (!ovCtx) return;
    ovCtx.clearRect(0, 0, ovCanvas.width, ovCanvas.height);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    // 1. Soft interactive cheek blush glow during pat/shy/happy
    const cheekAmt = Math.max(0, Math.min(1, manualParams.ParamCheek + expCur.ParamCheek));
    if (cheekAmt > 0.06 && rig?.landmarks) {
      const lm = rig.landmarks;
      const headW = boneWorld.get("head");
      const fcx = Number(lm.face_cx ?? 0.5);
      const eyeY = Number(lm.eye_y ?? 0.13);
      const mouthY = Number(lm.mouth_y ?? 0.17);
      const cheekY = eyeY + (mouthY - eyeY) * 0.52;
      const cheekOffX = Math.max(0.025, Number(lm.face_rx ?? 0.07) * 0.55);
      for (const side of [-1, 1]) {
        let cu = fcx + side * cheekOffX;
        let cv = cheekY;
        if (headW) {
          const rx = uvToMetricX(cu) - headW.restMx;
          const ry = uvToMetricY(cv) - headW.restMy;
          cu = metricToUvX(headW.mx + rx * headW.ca - ry * headW.sa);
          cv = metricToUvY(headW.my + rx * headW.sa + ry * headW.ca);
        }
        const [nx, ny] = imgToNdc(cu, cv, vt);
        const [px, py] = ndcToCanvasPx(nx, ny);
        const rad = Math.max(8, ovCanvas.height * 0.022 * vt.sy);
        const g = ovCtx.createRadialGradient(px, py, 0, px, py, rad);
        g.addColorStop(0, `rgba(244, 114, 182, ${(0.34 * cheekAmt).toFixed(3)})`);
        g.addColorStop(1, "rgba(244, 114, 182, 0)");
        ovCtx.fillStyle = g;
        ovCtx.beginPath();
        ovCtx.arc(px, py, rad, 0, Math.PI * 2);
        ovCtx.fill();
      }
    }

    // 2. Subtle floating reaction sparkles (head-pat / happy)
    if (particles.length) {
      ovCtx.save();
      ovCtx.textAlign = "center";
      ovCtx.textBaseline = "middle";
      for (let i = particles.length - 1; i >= 0; i--) {
        const pt = particles[i];
        pt.life += dt;
        if (pt.life >= pt.maxLife) { particles.splice(i, 1); continue; }
        pt.u += pt.vu * dt;
        pt.v += pt.vv * dt;
        pt.vv += 0.02 * dt;
        const alpha = Math.sin((pt.life / pt.maxLife) * Math.PI);
        const [nx, ny] = imgToNdc(pt.u, pt.v, vt);
        const [px, py] = ndcToCanvasPx(nx, ny);
        ovCtx.globalAlpha = Math.max(0, Math.min(1, alpha * 0.85));
        ovCtx.fillStyle = pt.color;
        ovCtx.font = `700 ${Math.round(pt.size * dpr)}px system-ui, sans-serif`;
        ovCtx.fillText(pt.symbol, px, py);
      }
      ovCtx.restore();
    }

    if (!showMesh && !showBones) return;

    if (showMesh) {
      const targets = renderMode === "multi_layer"
        ? multiLayers.filter((l) => l.visible)
        : (singleMesh ? [singleMesh] : []);
      ovCtx.save();
      ovCtx.strokeStyle = "rgba(79, 70, 229, 0.22)";
      ovCtx.lineWidth = 0.75 * dpr;
      for (const m of targets) {
        const pos = m.posArr;
        const idx = m.indices;
        ovCtx.beginPath();
        for (let t = 0; t < idx.length; t += 3) {
          const i0 = idx[t] * 2;
          const i1 = idx[t + 1] * 2;
          const i2 = idx[t + 2] * 2;
          const [x0, y0] = ndcToCanvasPx(pos[i0], pos[i0 + 1]);
          const [x1, y1] = ndcToCanvasPx(pos[i1], pos[i1 + 1]);
          const [x2, y2] = ndcToCanvasPx(pos[i2], pos[i2 + 1]);
          ovCtx.moveTo(x0, y0);
          ovCtx.lineTo(x1, y1);
          ovCtx.lineTo(x2, y2);
          ovCtx.closePath();
        }
        ovCtx.stroke();
      }
      ovCtx.restore();
    }

    // Refined Spine/LangCore hairline FK bone pins
    if (showBones && rig && Array.isArray(rig.bones)) {
      ovCtx.save();
      for (const b of rig.bones) {
        const bw = boneWorld.get(b.id);
        if (!bw) continue;
        const [nPx, nPy] = imgToNdc(bw.px, bw.py, vt);
        const [nTx, nTy] = imgToNdc(bw.tx, bw.ty, vt);
        const [x0, y0] = ndcToCanvasPx(nPx, nPy);
        const [x1, y1] = ndcToCanvasPx(nTx, nTy);

        const isActive = b.id === draggedBoneId || b.id === hoveredBoneId;
        const col = isActive ? "#F59E0B" : (b.physics ? "rgba(14, 165, 233, 0.85)" : "rgba(79, 70, 229, 0.85)");

        ovCtx.beginPath();
        ovCtx.moveTo(x0, y0);
        ovCtx.lineTo(x1, y1);
        ovCtx.strokeStyle = col;
        ovCtx.lineWidth = (isActive ? 2.2 : 1.35) * dpr;
        ovCtx.stroke();

        ovCtx.beginPath();
        ovCtx.arc(x0, y0, (isActive ? 5.2 : 3.8) * dpr, 0, Math.PI * 2);
        ovCtx.fillStyle = "#FFFFFF";
        ovCtx.fill();
        ovCtx.strokeStyle = col;
        ovCtx.lineWidth = 1.6 * dpr;
        ovCtx.stroke();

        ovCtx.beginPath();
        ovCtx.arc(x1, y1, 2.4 * dpr, 0, Math.PI * 2);
        ovCtx.fillStyle = col;
        ovCtx.fill();
      }
      ovCtx.restore();
    }
  }

  let lastFrameMs = performance.now();
  function renderLoop(nowMs) {
    if (disposed) return;
    rafId = requestAnimationFrame(renderLoop);
    if (paused || !rig) return;

    const dt = Math.min(0.05, Math.max(0.004, (nowMs - lastFrameMs) / 1000));
    lastFrameMs = nowMs;
    const nowSec = nowMs / 1000;

    resize();

    // Natural single & occasional double blinking
    let blinkMul = 1.0;
    if (nowMs >= nextBlinkAt && blinkPhase === 0) blinkPhase = 0.001;
    if (blinkPhase > 0) {
      blinkPhase += dt * 7.2;
      if (blinkPhase >= 1.0) {
        blinkPhase = 0;
        if (!doubleBlinkQueued && Math.random() < 0.24) {
          doubleBlinkQueued = true;
          nextBlinkAt = nowMs + 140;
        } else {
          doubleBlinkQueued = false;
          nextBlinkAt = nowMs + 2600 + Math.random() * 3400;
        }
      } else {
        blinkMul = 1.0 - Math.sin(blinkPhase * Math.PI) * 0.94;
      }
    }

    let targetMouth = Math.max(externalMouth, manualParams.ParamMouthOpenY, expCur.ParamMouthOpenY || 0);
    if (audioAnalyser && audioData) {
      audioAnalyser.getByteTimeDomainData(audioData);
      let sum = 0;
      for (let i = 0; i < audioData.length; i++) {
        const v = (audioData[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / audioData.length);
      if (rms > 0.015) targetMouth = Math.max(targetMouth, Math.min(1.0, rms * 5.2));
    }
    smoothMouth += (targetMouth - smoothMouth) * Math.min(1, dt * 22);

    const fk = stepFKAndPhysics(dt, nowSec);
    const vt = getViewTransform();
    const frameState = {
      headX: fk.headX,
      headY: fk.headY,
      headZ: fk.headZ,
      bodyX: fk.bodyX,
      bodyZ: fk.bodyZ,
      breathWave: fk.breathWave,
      blinkMul,
      mouthOpen: smoothMouth,
    };

    gl.clearColor(0, 0, 0, 0);
    gl.clearStencil(0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    gl.useProgram(prog);
    gl.uniform1f(locAlpha, 1.0);
    gl.uniform1i(locTex, 0);
    gl.activeTexture(gl.TEXTURE0);

    if (renderMode === "multi_layer" && multiLayers.length) {
      const hasSclera = multiLayers.some((l) => l.meta.id === "eyes_sclera" && l.visible && l.tex);
      for (const ly of multiLayers) {
        if (!ly.visible || !ly.tex) continue;
        deformMultiLayer(ly, vt, frameState);

        if (ly.meta.id === "eyes_sclera" && hasSclera) {
          // Write hardware stencil mask = 1 wherever sclera has opacity >= 0.08
          gl.enable(gl.STENCIL_TEST);
          gl.stencilMask(0xff);
          gl.stencilFunc(gl.ALWAYS, 1, 0xff);
          gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
          drawMeshObj(ly, 0.08);
          gl.disable(gl.STENCIL_TEST);
        } else if (ly.meta.clip_mask === "eyes_sclera" && hasSclera) {
          // Clip iris cleanly inside eye sclera via WebGL2 hardware stencil test!
          gl.enable(gl.STENCIL_TEST);
          gl.stencilMask(0x00);
          gl.stencilFunc(gl.EQUAL, 1, 0xff);
          gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
          drawMeshObj(ly, 0.0);
          gl.disable(gl.STENCIL_TEST);
        } else {
          drawMeshObj(ly, 0.0);
        }
      }
    } else if (singleMesh && singleMesh.tex) {
      deformSingleMesh(vt, frameState);
      drawMeshObj(singleMesh, 0.0);
    }

    drawOverlay(vt, dt);
  }

  function applyExpressionGoal(key) {
    const fallbackExps = {
      default: { ParamAngleZ: 0, ParamAngleY: 0, ParamEyeLOpen: 1.0, ParamEyeROpen: 1.0, ParamEyeBallX: 0, ParamBrowLY: 0, ParamMouthOpenY: 0, ParamMouthForm: 0.2, ParamCheek: 0 },
      happy: { ParamAngleZ: 3.5, ParamAngleY: 0, ParamEyeLOpen: 0.62, ParamEyeROpen: 0.62, ParamEyeBallX: 0, ParamBrowLY: 0.45, ParamMouthOpenY: 0.42, ParamMouthForm: 1.0, ParamCheek: 0.65 },
      pat: { ParamAngleZ: -7.0, ParamAngleY: -4.0, ParamEyeLOpen: 0.22, ParamEyeROpen: 0.22, ParamEyeBallX: 0, ParamBrowLY: 0.35, ParamMouthOpenY: 0.25, ParamMouthForm: 1.0, ParamCheek: 0.9 },
      wink: { ParamAngleZ: 6.5, ParamAngleY: 0, ParamEyeLOpen: 0.08, ParamEyeROpen: 1.08, ParamEyeBallX: 0, ParamBrowLY: 0.3, ParamMouthOpenY: 0.22, ParamMouthForm: 0.9, ParamCheek: 0.45 },
      shy: { ParamAngleZ: 9.0, ParamAngleY: -6.0, ParamEyeLOpen: 0.85, ParamEyeROpen: 0.85, ParamEyeBallX: -0.45, ParamBrowLY: -0.25, ParamMouthOpenY: 0, ParamMouthForm: 0.55, ParamCheek: 1.0 },
      surprised: { ParamAngleZ: 0, ParamAngleY: 5.0, ParamEyeLOpen: 1.24, ParamEyeROpen: 1.24, ParamEyeBallX: 0, ParamBrowLY: 0.85, ParamMouthOpenY: 0.72, ParamMouthForm: -0.15, ParamCheek: 0.2 },
      focus: { ParamAngleZ: 0, ParamAngleY: 4.0, ParamEyeLOpen: 0.88, ParamEyeROpen: 0.88, ParamEyeBallX: 0, ParamBrowLY: -0.35, ParamMouthOpenY: 0, ParamMouthForm: 0.0, ParamCheek: 0 },
    };
    const exp = rig?.expressions?.[key] || fallbackExps[key] || fallbackExps.default;
    expGoal.ParamAngleZ = Number(exp.ParamAngleZ ?? 0);
    expGoal.ParamAngleY = Number(exp.ParamAngleY ?? 0);
    expGoal.ParamEyeLOpen = Number(exp.ParamEyeLOpen ?? 1.0);
    expGoal.ParamEyeROpen = Number(exp.ParamEyeROpen ?? 1.0);
    expGoal.ParamEyeBallX = Number(exp.ParamEyeBallX ?? 0);
    expGoal.ParamBrowLY = Number(exp.ParamBrowLY ?? 0);
    expGoal.ParamMouthOpenY = Number(exp.ParamMouthOpenY ?? 0);
    expGoal.ParamMouthForm = Number(exp.ParamMouthForm ?? 0.2);
    expGoal.ParamCheek = Number(exp.ParamCheek ?? 0);
  }

  // ── Pointer & Hit-Zone Interactions ──
  let draggingPan = false;
  let draggedBoneId = "";
  let hoveredBoneId = "";
  let draggedEnd = "pivot";
  let downX = 0;
  let downY = 0;
  let lastPX = 0;
  let lastPY = 0;

  function findHitBoneJoint(u, v) {
    if (!showBones || !rig || !Array.isArray(rig.bones)) return null;
    let best = null;
    let bestD = 0.04;
    for (const b of rig.bones) {
      for (const end of ["pivot", "tip"]) {
        const pt = b[end];
        if (!pt) continue;
        const d = Math.hypot((pt[0] - u) * aspect, pt[1] - v);
        if (d < bestD) { bestD = d; best = { bone: b, end }; }
      }
    }
    return best;
  }

  function onWinMove(ev) {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    pointerNX = Math.max(-1, Math.min(1, (ev.clientX - cx) / Math.max(160, rect.width * 0.72)));
    pointerNY = Math.max(-1, Math.min(1, -(ev.clientY - cy) / Math.max(180, rect.height * 0.72)));
    lastPointerMs = performance.now();
  }

  function onPointerDown(ev) {
    downX = lastPX = ev.clientX;
    downY = lastPY = ev.clientY;
    const [u, v] = clientToImgCoords(ev.clientX, ev.clientY);
    const hit = findHitBoneJoint(u, v);
    if (hit) {
      draggedBoneId = hit.bone.id;
      draggedEnd = hit.end;
      canvas.setPointerCapture?.(ev.pointerId);
      return;
    }
    draggingPan = true;
    canvas.setPointerCapture?.(ev.pointerId);
  }

  function onPointerMove(ev) {
    if (draggedBoneId && rig) {
      const [u, v] = clientToImgCoords(ev.clientX, ev.clientY);
      const b = rig.bones.find((x) => x.id === draggedBoneId);
      if (b) {
        b[draggedEnd] = [
          Math.round(Math.max(0.02, Math.min(0.98, u)) * 10000) / 10000,
          Math.round(Math.max(0.02, Math.min(0.98, v)) * 10000) / 10000,
        ];
        if (singleMesh) singleMesh.weights = computeSingleMeshWeights(singleMesh.uvs, rig.bones);
      }
      return;
    }
    if (showBones && !draggingPan) {
      const [u, v] = clientToImgCoords(ev.clientX, ev.clientY);
      const hit = findHitBoneJoint(u, v);
      hoveredBoneId = hit ? hit.bone.id : "";
      canvas.style.cursor = hit ? "grab" : "default";
    }
    if (!draggingPan) return;
    const rect = canvas.getBoundingClientRect();
    panX += ((ev.clientX - lastPX) / Math.max(1, rect.width)) * 1.6;
    panY -= ((ev.clientY - lastPY) / Math.max(1, rect.height)) * 1.6;
    lastPX = ev.clientX;
    lastPY = ev.clientY;
  }

  function handleCanvasTap(clientX, clientY) {
    const [u, v] = clientToImgCoords(clientX, clientY);
    const lm = rig?.landmarks || {};
    const faceCy = Number(lm.face_cy ?? 0.14);
    const chinY = Number(lm.chin_y ?? 0.22);
    if (v <= faceCy) {
      // Top of head -> Adorable Head-Pat reaction!
      applyExpressionGoal("pat");
      activeMotion = { kind: "pat", t: 0, duration: 1.65, revertDefault: true };
      bounceVel += 3.2;
      spawnSparkles(u, Math.max(0.05, v - 0.02), 7, "✦");
    } else if (v <= chinY + 0.03) {
      // Face / eyes -> Cute Wink!
      applyExpressionGoal("wink");
      activeMotion = { kind: "wink", t: 0, duration: 1.25, revertDefault: true };
      bounceVel += 2.4;
      spawnSparkles(u, v, 5, "✧");
    } else {
      // Body -> Lively bounce & S-wave hair/skirt whip!
      bounceVel += 5.2;
      blinkPhase = 0.001;
    }
  }

  function onPointerUp(ev) {
    if (draggedBoneId && rig) {
      draggedBoneId = "";
      if (opts.onBoneEdited) opts.onBoneEdited(rig.bones);
    }
    if (draggingPan) {
      draggingPan = false;
      if (Math.hypot(ev.clientX - downX, ev.clientY - downY) < 8) {
        handleCanvasTap(ev.clientX, ev.clientY);
      }
    }
  }

  function onWheel(ev) {
    ev.preventDefault();
    const factor = ev.deltaY > 0 ? 0.92 : 1.09;
    zoomMul = Math.max(0.65, Math.min(2.8, zoomMul * factor));
  }

  window.addEventListener("pointermove", onWinMove, { passive: true });
  canvas.addEventListener("pointerdown", onPointerDown);
  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerup", onPointerUp);
  canvas.addEventListener("pointercancel", onPointerUp);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  const ro = typeof ResizeObserver !== "undefined" && wrapEl ? new ResizeObserver(resize) : null;
  if (ro && wrapEl) ro.observe(wrapEl);

  // ── Load rig.json & textures ──
  (async () => {
    try {
      const r = await fetch(opts.rigUrl, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      if (disposed) return;
      rig = data;
      imgW = Number(data.width || 768);
      imgH = Number(data.height || 1024);
      aspect = imgW / Math.max(1, imgH);
      if (data.params) Object.assign(manualParams, data.params);

      const baseDir = opts.baseUrl || opts.rigUrl.replace(/\/rig\.json(\?.*)?$/, "");
      const qs = opts.rigUrl.includes("?") ? opts.rigUrl.slice(opts.rigUrl.indexOf("?")) : "";
      const cb = `${qs ? `${qs}&` : "?"}t=${Date.now()}`;

      const baseTex = await loadTexture(`${baseDir}/${data.base_image || "character.png"}${cb}`);
      if (disposed) return;
      if (baseTex) {
        const mesh = buildMeshBuffers(24, 32);
        singleMesh = {
          tex: baseTex,
          weights: computeSingleMeshWeights(mesh.uvs, data.bones || []),
          ...mesh,
        };
      }

      const uploadedMeta = (data.layers || []).filter((ly) => ly.uploaded && ly.file);
      if (uploadedMeta.length >= 2) {
        const loaded = await Promise.all(
          uploadedMeta.map(async (ly) => {
            const tex = await loadTexture(`${baseDir}/${ly.file}${cb}`);
            const [nx, ny] = Array.isArray(ly.mesh_grid) ? ly.mesh_grid : [14, 14];
            return { meta: ly, tex, visible: ly.visible !== false, ...buildMeshBuffers(nx, ny) };
          })
        );
        if (disposed) return;
        for (const it of loaded) {
          if (it.tex) multiLayers.push(it);
        }
      }

      renderMode = (data.render_mode === "multi_layer" && multiLayers.length >= 2)
        ? "multi_layer"
        : "single_mesh";

      if (!singleMesh && !multiLayers.length) throw new Error("No textures loaded");
      if (wrapEl) wrapEl.dataset.rig2dState = "ready";
      if (opts.onRigLoaded) opts.onRigLoaded(rig);
      if (opts.onState) opts.onState("ready");
      resize();
      lastFrameMs = performance.now();
      rafId = requestAnimationFrame(renderLoop);
    } catch {
      if (!disposed && opts.onState) opts.onState("fallback");
    }
  })();

  return {
    setCamera(preset) { cameraPreset = preset || "full"; panX = 0; panY = 0; zoomMul = 1.0; },
    setCameraPreset(preset) { this.setCamera(preset); },
    setExpression(key) {
      activeMotion = null;
      applyExpressionGoal(key);
      if (key === "pat" || key === "happy") {
        const lm = rig?.landmarks || {};
        spawnSparkles(Number(lm.face_cx ?? 0.5), Number(lm.face_cy ?? 0.14) - 0.04, 6, "✦");
      }
      bounceVel += 2.0;
    },
    setVowel(v) {
      const map = { a: [0.88, 0.2], i: [0.35, 0.95], u: [0.55, -0.55], e: [0.52, 0.65], o: [0.78, -0.35] };
      const pair = map[String(v || "").toLowerCase()];
      if (!pair) { manualParams.ParamMouthOpenY = 0; manualParams.ParamMouthForm = 0.2; return; }
      manualParams.ParamMouthOpenY = pair[0];
      manualParams.ParamMouthForm = pair[1];
    },
    triggerMotion(kind) {
      const lm = rig?.landmarks || {};
      const fx = Number(lm.face_cx ?? 0.5);
      const fy = Number(lm.face_cy ?? 0.14);
      if (kind === "pat") {
        applyExpressionGoal("pat");
        activeMotion = { kind: "pat", t: 0, duration: 1.8, revertDefault: true };
        bounceVel += 3.0;
        spawnSparkles(fx, Math.max(0.05, fy - 0.03), 7, "✦");
      } else if (kind === "wink") {
        applyExpressionGoal("wink");
        activeMotion = { kind: "wink", t: 0, duration: 1.35, revertDefault: true };
        bounceVel += 2.2;
        spawnSparkles(fx + 0.04, fy, 5, "✧");
      } else if (kind === "nod") {
        activeMotion = { kind: "nod", t: 0, duration: 1.15, revertDefault: false };
      } else if (kind === "shake") {
        activeMotion = { kind: "shake", t: 0, duration: 1.2, revertDefault: false };
      } else if (kind === "happy") {
        this.setExpression("happy");
      } else if (kind === "shy") {
        this.setExpression("shy");
      } else if (kind === "surprised") {
        this.setExpression("surprised");
      } else if (kind === "think" || kind === "thinking" || kind === "focus") {
        this.setExpression("focus");
      } else if (kind === "blink") {
        blinkPhase = 0.001;
      } else {
        bounceVel += 4.6;
        blinkPhase = 0.001;
      }
    },
    setMood(kind) { this.triggerMotion(kind); },
    setParam(name, val) { if (name in manualParams) manualParams[name] = Number(val); },
    getParams() { return Object.assign({}, manualParams); },
    setShowBones(v) { showBones = Boolean(v); },
    setShowMesh(v) { showMesh = Boolean(v); },
    setLayerVisible(layerId, visible) {
      const hit = multiLayers.find((l) => l.meta.id === layerId);
      if (hit) hit.visible = Boolean(visible);
    },
    getRigData() { return rig; },
    getRenderMode() { return renderMode; },
    setRenderMode(m) {
      if (m === "multi_layer" && multiLayers.length >= 2) renderMode = "multi_layer";
      else if (m === "single_mesh" && singleMesh) renderMode = "single_mesh";
      return renderMode;
    },
    reset() {
      cameraPreset = "full"; panX = 0; panY = 0; zoomMul = 1.0;
      activeMotion = null;
      Object.assign(manualParams, {
        ParamAngleX: 0, ParamAngleY: 0, ParamAngleZ: 0,
        ParamBodyAngleX: 0, ParamBodyAngleZ: 0,
        ParamEyeLOpen: 1.0, ParamEyeROpen: 1.0,
        ParamEyeBallX: 0, ParamEyeBallY: 0,
        ParamBrowLY: 0, ParamMouthOpenY: 0, ParamMouthForm: 0.2,
        ParamCheek: 0, ParamBreath: 0.5, ParamPhysicsGain: 1.0,
      });
      applyExpressionGoal("default");
    },
    setMouthOpen(v) { externalMouth = Math.max(0, Math.min(1, Number(v) || 0)); },
    attachAudioElement(audioEl) {
      if (!audioEl) return;
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        if (!audioCtx) audioCtx = new AC();
        if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
        if (!connectedEls.has(audioEl)) {
          const src = audioCtx.createMediaElementSource(audioEl);
          audioAnalyser = audioCtx.createAnalyser();
          audioAnalyser.fftSize = 256;
          audioData = new Uint8Array(audioAnalyser.frequencyBinCount);
          src.connect(audioAnalyser);
          audioAnalyser.connect(audioCtx.destination);
          connectedEls.add(audioEl);
        }
      } catch {}
    },
    pause() { paused = true; },
    resume() { paused = false; lastFrameMs = performance.now(); },
    dispose() {
      disposed = true;
      if (rafId) cancelAnimationFrame(rafId);
      window.removeEventListener("pointermove", onWinMove);
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("pointercancel", onPointerUp);
      canvas.removeEventListener("wheel", onWheel);
      if (ro) ro.disconnect();
      ovCanvas.remove();
      const allM = singleMesh ? [singleMesh, ...multiLayers] : multiLayers;
      for (const m of allM) {
        try {
          if (m.tex) gl.deleteTexture(m.tex);
          gl.deleteBuffer(m.posBuf);
          gl.deleteBuffer(m.uvBuf);
          gl.deleteBuffer(m.idxBuf);
        } catch {}
      }
      singleMesh = null;
      multiLayers.length = 0;
    },
  };
};
