// ELARA Live2D Studio WebGL2 Engine (v2.0) — Zero-SDK Dual-Mode Renderer:
//   Mode A ("single_mesh"): Seamless 28x36 continuous Linear Blend Skinning (LBS) mesh
//     on clean matted `character.png` -> ZERO seams, ZERO ghosting, ZERO sliced accessories!
//   Mode B ("multi_layer"): True independent transparent RGBA layers (imported via ZIP or
//     per-slot AI/Photoshop PNGs) with moving iris, eyelid blink, lip-sync mouth, brows &
//     coupled damped spring-pendulum hair/skirt physics.
window.mountElaraRig2DStage = function mountElaraRig2DStage(canvas, wrapEl, opts = {}) {
  const gl = canvas.getContext("webgl2", {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
    preserveDrawingBuffer: false,
  }) || canvas.getContext("webgl", {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
  });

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

  // Interactive studio toggles
  let showBones = Boolean(opts.showBones);
  let showMesh = Boolean(opts.showMesh);
  let cameraPreset = opts.cameraPreset || "full";
  let panX = 0;
  let panY = 0;
  let zoomMul = 1.0;

  // Live parameters (Live2D / 52D compatible)
  const manualParams = {
    ParamAngleX: 0,
    ParamAngleY: 0,
    ParamAngleZ: 0,
    ParamEyeLOpen: 1.0,
    ParamEyeROpen: 1.0,
    ParamEyeBallX: 0,
    ParamEyeBallY: 0,
    ParamMouthOpenY: 0,
    ParamMouthForm: 0.2,
    ParamBreath: 0.5,
    ParamPhysicsGain: 1.0,
  };
  let expressionTarget = {
    ParamAngleZ: 0,
    ParamAngleY: 0,
    ParamEyeLOpen: 1.0,
    ParamEyeROpen: 1.0,
    ParamEyeBallX: 0,
    ParamMouthOpenY: 0,
    ParamMouthForm: 0.2,
  };
  let pointerNX = 0;
  let pointerNY = 0;
  let smoothGX = 0;
  let smoothGY = 0;
  let prevHeadAngleX = 0;
  let prevHeadAngleZ = 0;
  let bounceImpulse = 0;
  let bounceVel = 0;

  // Auto natural blinking
  let nextBlinkAt = performance.now() + 2600;
  let blinkPhase = 0;

  // Real-time 60fps WebAudio lip-sync
  let audioCtx = null;
  let audioAnalyser = null;
  let audioData = null;
  const connectedEls = new WeakSet();
  let externalMouth = 0;
  let smoothMouth = 0;

  // Physics pendulum state & FK world transforms
  const physState = new Map();
  const boneWorld = new Map();

  // Single continuous mesh record + multi-layer records
  let singleMesh = null;
  const multiLayers = [];

  // Crisp 2D overlay canvas for thin hairline FK bones & wireframe mesh
  const ovCanvas = document.createElement("canvas");
  ovCanvas.className = "rig2d-overlay-canvas";
  ovCanvas.style.cssText =
    "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:2;";
  if (wrapEl) {
    wrapEl.querySelectorAll(".rig2d-overlay-canvas").forEach((n) => n.remove());
    wrapEl.appendChild(ovCanvas);
  }
  const ovCtx = ovCanvas.getContext("2d");

  // ── WebGL2 Textured Mesh Shader ──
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
    varying vec2 v_uv;
    void main() {
      vec4 c = texture2D(u_tex, v_uv);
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

  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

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

  // Distance from point (u,v) to bone line segment (ax,ay)->(bx,by)
  function pointToSegDistSq(u, v, ax, ay, bx, by) {
    const dx = bx - ax;
    const dy = by - ay;
    const l2 = dx * dx + dy * dy;
    let t = l2 > 1e-6 ? ((u - ax) * dx + (v - ay) * dy) / l2 : 0;
    t = Math.max(0, Math.min(1, t));
    const px = ax + t * dx;
    const py = ay + t * dy;
    const ex = u - px;
    const ey = v - py;
    return ex * ex + ey * ey;
  }

  // Precompute smooth top-4 Linear Blend Skinning (LBS) weights per vertex for single_mesh!
  function computeSingleMeshWeights(uvs, bones) {
    const nVerts = uvs.length / 2;
    const boneIds = bones.map((b) => b.id);
    const idxOut = new Int16Array(nVerts * 4);
    const wOut = new Float32Array(nVerts * 4);
    for (let i = 0; i < nVerts; i++) {
      const u = uvs[i * 2];
      const v = uvs[i * 2 + 1];
      const scored = [];
      for (let bi = 0; bi < bones.length; bi++) {
        const b = bones[bi];
        const inf = Math.max(0.06, Number(b.influence || 0.16));
        const d2 = pointToSegDistSq(u, v, b.pivot[0], b.pivot[1], b.tip[0], b.tip[1]);
        // Smooth inverse-quartic Gaussian-like falloff (C2 smooth, zero seams!)
        const w = Math.exp(-d2 / (inf * inf * 0.92)) + 0.002 / (d2 + 0.02);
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
    const imgAspect = imgW / Math.max(1, imgH);
    const viewAspect = cw / Math.max(1, ch);
    let baseScale = 0.94;
    let focusY = 0.49;
    if (cameraPreset === "portrait") {
      baseScale = 1.52;
      focusY = 0.27;
    } else if (cameraPreset === "closeup") {
      baseScale = 2.45;
      focusY = rig?.landmarks?.face_cy ?? 0.14;
    }
    const s = baseScale * zoomMul;
    let sx, sy;
    if (imgAspect > viewAspect) {
      sx = s;
      sy = s * (viewAspect / imgAspect);
    } else {
      sy = s;
      sx = s * (imgAspect / viewAspect);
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

  function stepFKAndPhysics(dt, nowSec) {
    if (!rig || !Array.isArray(rig.bones)) return { headX: 0, headY: 0, headZ: 0, breathWave: 0 };
    const breathWave = Math.sin(nowSec * 1.85) * (0.35 + manualParams.ParamBreath * 0.65);
    const swayWave = Math.sin(nowSec * 0.82) * 0.55;
    const physGain = Math.max(0, Math.min(2.2, manualParams.ParamPhysicsGain));

    const bAcc = -38.0 * bounceImpulse - 6.8 * bounceVel;
    bounceVel += bAcc * dt;
    bounceImpulse += bounceVel * dt;

    const headX = Math.max(-30, Math.min(30, manualParams.ParamAngleX + smoothGX * 15));
    const headY = Math.max(-30, Math.min(30, manualParams.ParamAngleY + expressionTarget.ParamAngleY + smoothGY * 11));
    const headZ = Math.max(-25, Math.min(25, manualParams.ParamAngleZ + expressionTarget.ParamAngleZ + smoothGX * 5.2 + swayWave * 1.4));

    const headAccX = (headX - prevHeadAngleX) / Math.max(0.008, dt);
    const headAccZ = (headZ - prevHeadAngleZ) / Math.max(0.008, dt);
    prevHeadAngleX = headX;
    prevHeadAngleZ = headZ;

    boneWorld.clear();
    const deg2rad = Math.PI / 180;
    const singleScale = renderMode === "single_mesh" ? 0.68 : 1.0;

    for (const b of rig.bones) {
      const parentW = b.parent ? boneWorld.get(b.parent) : null;
      const p0x = b.pivot[0];
      const p0y = b.pivot[1];
      const t0x = b.tip[0];
      const t0y = b.tip[1];

      let localAngle = 0;
      let localDy = 0;
      if (b.id === "root") {
        localAngle = swayWave * 0.45 * deg2rad;
        localDy = bounceImpulse * 0.009;
      } else if (b.id === "pelvis") {
        localAngle = swayWave * 0.4 * deg2rad;
      } else if (b.id === "chest") {
        localAngle = (swayWave * 0.7 + headX * 0.05) * deg2rad;
        localDy = -breathWave * 0.004;
      } else if (b.id === "neck") {
        localAngle = headZ * 0.34 * deg2rad * singleScale;
      } else if (b.id === "head") {
        localAngle = headZ * 0.66 * deg2rad * singleScale;
        localDy = -headY * 0.0004;
      } else if (b.physics) {
        let st = physState.get(b.id);
        if (!st) { st = { angle: 0, vel: 0 }; physState.set(b.id, st); }
        const k = Math.max(4, Number(b.stiffness || 18));
        const damp = Math.max(1.4, Number(b.damping || 4.2));
        const limit = (Number(b.angle_limit || 16) * deg2rad) * Math.max(0.35, physGain) * singleScale;
        let drive = (-headAccZ * 0.0012 - headAccX * 0.0009 - bounceVel * 0.045) * physGain;
        if (b.id === "hair_L") drive += Math.sin(nowSec * 2.0 + 0.4) * 0.032 * physGain;
        if (b.id === "hair_R") drive += Math.sin(nowSec * 2.0 + 2.1) * 0.032 * physGain;
        if (b.id === "hair_back") drive += Math.sin(nowSec * 1.4) * 0.042 * physGain;
        if (b.id === "skirt_center") drive = (-swayWave * 0.036 - bounceVel * 0.03) * physGain;
        if (b.id === "arm_L") drive = (breathWave * 0.025 + Math.sin(nowSec * 1.05) * 0.018) * physGain;
        if (b.id === "arm_R") drive = (-breathWave * 0.025 - Math.sin(nowSec * 1.05 + 0.8) * 0.018) * physGain;
        const acc = -k * st.angle - damp * st.vel + drive * k;
        st.vel += acc * dt;
        st.angle = Math.max(-limit, Math.min(limit, st.angle + st.vel * dt));
        localAngle = st.angle;
      }

      let px = p0x;
      let py = p0y + localDy;
      let worldAngle = localAngle;
      if (parentW) {
        const ca = Math.cos(parentW.angle);
        const sa = Math.sin(parentW.angle);
        const rx = p0x - parentW.restPx;
        const ry = p0y - parentW.restPy;
        px = parentW.px + rx * ca - ry * sa;
        py = parentW.py + rx * sa + ry * ca + localDy;
        worldAngle = parentW.angle + localAngle;
      }
      const c2 = Math.cos(worldAngle);
      const s2 = Math.sin(worldAngle);
      const bvx = t0x - p0x;
      const bvy = t0y - p0y;
      boneWorld.set(b.id, {
        restPx: p0x, restPy: p0y, px, py,
        tx: px + bvx * c2 - bvy * s2,
        ty: py + bvx * s2 + bvy * c2,
        angle: worldAngle, ca: c2, sa: s2,
      });
    }
    return { headX, headY, headZ, breathWave };
  }

  function applyFacialFFD(u, v, lm, frameState) {
    const fcx = Number(lm.face_cx ?? 0.5);
    const fcy = Number(lm.face_cy ?? 0.14);
    const frx = Math.max(0.04, Number(lm.face_rx ?? 0.08));
    const fry = Math.max(0.04, Number(lm.face_ry ?? 0.06));
    const eyeY = Number(lm.eye_y ?? 0.13);
    const eyeLx = Number(lm.eye_lx ?? (fcx - 0.035));
    const eyeRx = Number(lm.eye_rx ?? (fcx + 0.035));
    const eyeRxRad = Math.max(0.012, Number(lm.eye_radius_x ?? 0.022));
    const eyeRyRad = Math.max(0.010, Number(lm.eye_radius_y ?? 0.014));
    const mouthX = Number(lm.mouth_x ?? fcx);
    const mouthY = Number(lm.mouth_y ?? (fcy + fry * 0.45));
    const mouthRx = Math.max(0.014, Number(lm.mouth_radius_x ?? 0.024));
    const mouthRy = Math.max(0.008, Number(lm.mouth_radius_y ?? 0.012));

    const { headX, headY, blinkMul, mouthOpen } = frameState;
    const eyeLOpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeLOpen * expressionTarget.ParamEyeLOpen * blinkMul));
    const eyeROpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeROpen * expressionTarget.ParamEyeROpen * blinkMul));
    const eyeBallX = Math.max(-1, Math.min(1, manualParams.ParamEyeBallX + expressionTarget.ParamEyeBallX + smoothGX * 0.5));
    const eyeBallY = Math.max(-1, Math.min(1, manualParams.ParamEyeBallY + smoothGY * 0.4));
    const mForm = manualParams.ParamMouthForm + (expressionTarget.ParamMouthForm - 0.2);

    // 2.5D head turn smooth dome shift
    const du = (u - fcx) / frx;
    const dv = (v - fcy) / fry;
    const r2 = du * du + dv * dv;
    if (r2 < 2.2) {
      const dome = Math.exp(-r2 * 0.72);
      u += (headX / 30.0) * 0.013 * dome;
      v -= (headY / 30.0) * 0.009 * dome;
    }
    // Left & Right Eye Blink + subtle gaze
    const dlx = (u - eyeLx) / eyeRxRad;
    const dly = (v - eyeY) / eyeRyRad;
    const el2 = dlx * dlx + dly * dly;
    if (el2 < 2.2) {
      const wE = Math.exp(-el2 * 1.15);
      v += (eyeY - v) * (1.0 - eyeLOpen) * 0.68 * wE;
      u += eyeBallX * eyeRxRad * 0.14 * wE;
      v -= eyeBallY * eyeRyRad * 0.12 * wE;
    }
    const drx = (u - eyeRx) / eyeRxRad;
    const dry = (v - eyeY) / eyeRyRad;
    const er2 = drx * drx + dry * dry;
    if (er2 < 2.2) {
      const wE = Math.exp(-er2 * 1.15);
      v += (eyeY - v) * (1.0 - eyeROpen) * 0.68 * wE;
      u += eyeBallX * eyeRxRad * 0.14 * wE;
      v -= eyeBallY * eyeRyRad * 0.12 * wE;
    }
    // 60fps Audio Lip-Sync Mouth Open
    const dmx = (u - mouthX) / mouthRx;
    const dmy = (v - mouthY) / mouthRy;
    const m2 = dmx * dmx + dmy * dmy;
    if (m2 < 2.4) {
      const wM = Math.exp(-m2 * 1.0);
      if (mouthOpen > 0.01) {
        const signY = dmy >= 0 ? 1.0 : -0.4;
        v += signY * mouthRy * mouthOpen * 0.82 * wM;
      }
      v -= mForm * mouthRy * 0.16 * (dmx * dmx) * wM;
    }
    return [u, v];
  }

  // Seamless Continuous LBS Skinning for Mode A (single_mesh) -> ZERO seams/ghosts!
  function deformSingleMesh(vt, frameState) {
    if (!singleMesh || !singleMesh.weights) return;
    const lm = rig.landmarks || {};
    const { boneIds, idxOut, wOut } = singleMesh.weights;
    const uvs = singleMesh.uvs;
    const pos = singleMesh.posArr;
    const nVerts = uvs.length / 2;
    const chestY = Number(lm.chest_y ?? 0.32);
    const fcx = Number(lm.face_cx ?? 0.5);
    const breathWave = frameState.breathWave;

    for (let i = 0; i < nVerts; i++) {
      let [u, v] = applyFacialFFD(uvs[i * 2], uvs[i * 2 + 1], lm, frameState);
      // Gentle continuous chest breathing
      const cNorm = (v - chestY) / 0.13;
      const dtc = Math.exp(-(cNorm * cNorm));
      u += (u - fcx) * breathWave * 0.011 * dtc;
      v -= breathWave * 0.003 * dtc;

      // Top-4 Bone Linear Blend Skinning (LBS)
      let wu = 0;
      let wv = 0;
      const base4 = i * 4;
      for (let k = 0; k < 4; k++) {
        const w = wOut[base4 + k];
        if (w <= 0) continue;
        const bw = boneWorld.get(boneIds[idxOut[base4 + k]]);
        if (!bw) { wu += u * w; wv += v * w; continue; }
        const rx = u - bw.restPx;
        const ry = v - bw.restPy;
        wu += (bw.px + rx * bw.ca - ry * bw.sa) * w;
        wv += (bw.py + rx * bw.sa + ry * bw.ca) * w;
      }
      const [ndcX, ndcY] = imgToNdc(wu, wv, vt);
      pos[i * 2] = ndcX;
      pos[i * 2 + 1] = ndcY;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, singleMesh.posBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pos);
  }

  // True Multi-Layer Deformation for Mode B (uploaded independent PNG layers!)
  function deformMultiLayer(ly, vt, frameState) {
    const lm = rig.landmarks || {};
    const bw = boneWorld.get(ly.meta.bone_id) || {
      restPx: 0.5, restPy: 0.5, px: 0.5, py: 0.5, ca: 1, sa: 0, angle: 0,
    };
    const lid = ly.meta.id;
    const zDepth = Number(ly.meta.z_depth || 0);
    const { headX, headY, breathWave, blinkMul, mouthOpen } = frameState;
    const parallaxX = (headX / 30.0) * 0.022 * zDepth;
    const parallaxY = -(headY / 30.0) * 0.014 * zDepth;

    const eyeY = Number(lm.eye_y ?? 0.13);
    const mouthY = Number(lm.mouth_y ?? 0.17);
    const eyeOpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeLOpen * expressionTarget.ParamEyeLOpen * blinkMul));
    const eyeBallX = Math.max(-1, Math.min(1, manualParams.ParamEyeBallX + expressionTarget.ParamEyeBallX + smoothGX * 0.65));
    const eyeBallY = Math.max(-1, Math.min(1, manualParams.ParamEyeBallY + smoothGY * 0.55));
    const mForm = manualParams.ParamMouthForm + (expressionTarget.ParamMouthForm - 0.2);

    const uvs = ly.uvs;
    const pos = ly.posArr;
    const nVerts = uvs.length / 2;
    for (let i = 0; i < nVerts; i++) {
      let u = uvs[i * 2];
      let v = uvs[i * 2 + 1];

      if (lid === "eyes_iris") {
        u += eyeBallX * 0.0085;
        v -= eyeBallY * 0.0065;
        v = eyeY + (v - eyeY) * Math.max(0.12, Math.min(1.1, eyeOpen));
      } else if (lid === "eyes_lid" || lid === "eyes_sclera") {
        v = eyeY + (v - eyeY) * Math.max(0.08, Math.min(1.18, eyeOpen));
      } else if (lid === "brows") {
        v -= (eyeOpen - 1.0) * 0.014 + mForm * 0.003;
      } else if (lid === "mouth") {
        const openScale = 0.72 + mouthOpen * 1.15;
        v = mouthY + (v - mouthY) * openScale;
      } else if (lid === "body_clothes") {
        const chestY = Number(lm.chest_y ?? 0.32);
        const fcx = Number(lm.face_cx ?? 0.5);
        const cNorm = (v - chestY) / 0.13;
        const dtc = Math.exp(-(cNorm * cNorm));
        u += (u - fcx) * breathWave * 0.013 * dtc;
        v -= breathWave * 0.004 * dtc;
      }

      const rx = u - bw.restPx;
      const ry = v - bw.restPy;
      const wu = bw.px + rx * bw.ca - ry * bw.sa + parallaxX;
      const wv = bw.py + rx * bw.sa + ry * bw.ca + parallaxY;
      const [ndcX, ndcY] = imgToNdc(wu, wv, vt);
      pos[i * 2] = ndcX;
      pos[i * 2 + 1] = ndcY;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, ly.posBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pos);
  }

  function drawMeshObj(m) {
    if (!m || !m.tex) return;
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

  function drawOverlay(vt) {
    if (!ovCtx) return;
    ovCtx.clearRect(0, 0, ovCanvas.width, ovCanvas.height);
    if (!showMesh && !showBones) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    if (showMesh) {
      const targets = renderMode === "multi_layer"
        ? multiLayers.filter((l) => l.visible)
        : (singleMesh ? [singleMesh] : []);
      ovCtx.save();
      ovCtx.strokeStyle = "rgba(79, 70, 229, 0.24)";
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

    // Ultra-refined Spine/LangCore hairline FK bone overlay (never obscures the face!)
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

        // Hairline bone stem
        ovCtx.beginPath();
        ovCtx.moveTo(x0, y0);
        ovCtx.lineTo(x1, y1);
        ovCtx.strokeStyle = col;
        ovCtx.lineWidth = (isActive ? 2.2 : 1.35) * dpr;
        ovCtx.stroke();

        // Crisp pivot pin & subtle tip dot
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
    smoothGX += (pointerNX - smoothGX) * Math.min(1, dt * 7.5);
    smoothGY += (pointerNY - smoothGY) * Math.min(1, dt * 7.5);

    let blinkMul = 1.0;
    if (nowMs >= nextBlinkAt && blinkPhase === 0) blinkPhase = 0.001;
    if (blinkPhase > 0) {
      blinkPhase += dt * 6.5;
      if (blinkPhase >= 1.0) {
        blinkPhase = 0;
        nextBlinkAt = nowMs + 2800 + Math.random() * 3200;
      } else {
        blinkMul = 1.0 - Math.sin(blinkPhase * Math.PI) * 0.94;
      }
    }

    let targetMouth = Math.max(externalMouth, manualParams.ParamMouthOpenY, expressionTarget.ParamMouthOpenY || 0);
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
      breathWave: fk.breathWave,
      blinkMul,
      mouthOpen: smoothMouth,
    };

    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(prog);
    gl.uniform1f(locAlpha, 1.0);
    gl.uniform1i(locTex, 0);
    gl.activeTexture(gl.TEXTURE0);

    if (renderMode === "multi_layer" && multiLayers.length) {
      for (const ly of multiLayers) {
        if (!ly.visible || !ly.tex) continue;
        deformMultiLayer(ly, vt, frameState);
        drawMeshObj(ly);
      }
    } else if (singleMesh && singleMesh.tex) {
      deformSingleMesh(vt, frameState);
      drawMeshObj(singleMesh);
    }

    drawOverlay(vt);
  }

  // ── Pointer Interactions ──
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
        const d = Math.hypot(pt[0] - u, pt[1] - v);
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
    pointerNX = Math.max(-1, Math.min(1, (ev.clientX - cx) / Math.max(160, rect.width * 0.75)));
    pointerNY = Math.max(-1, Math.min(1, -(ev.clientY - cy) / Math.max(180, rect.height * 0.75)));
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

  function onPointerUp(ev) {
    if (draggedBoneId && rig) {
      draggedBoneId = "";
      if (opts.onBoneEdited) opts.onBoneEdited(rig.bones);
    }
    if (draggingPan) {
      draggingPan = false;
      if (Math.hypot(ev.clientX - downX, ev.clientY - downY) < 8) {
        bounceVel += 3.8;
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

  // ── Load rig.json & textures (Single Continuous LBS Mesh + Optional Multi-Layer PNGs) ──
  (async () => {
    try {
      const r = await fetch(opts.rigUrl, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      if (disposed) return;
      rig = data;
      imgW = Number(data.width || 768);
      imgH = Number(data.height || 1024);
      if (data.params) Object.assign(manualParams, data.params);

      const baseDir = opts.baseUrl || opts.rigUrl.replace(/\/rig\.json(\?.*)?$/, "");
      const qs = opts.rigUrl.includes("?") ? opts.rigUrl.slice(opts.rigUrl.indexOf("?")) : "";
      const cb = `${qs ? `${qs}&` : "?"}t=${Date.now()}`;

      // Load seamless character.png for single_mesh LBS mode
      const baseTex = await loadTexture(`${baseDir}/${data.base_image || "character.png"}${cb}`);
      if (disposed) return;
      if (baseTex) {
        const mesh = buildMeshBuffers(28, 36);
        singleMesh = {
          tex: baseTex,
          weights: computeSingleMeshWeights(mesh.uvs, data.bones || []),
          ...mesh,
        };
      }

      // Load any genuinely uploaded independent RGBA PNG layers
      const uploadedMeta = (data.layers || []).filter((ly) => ly.uploaded && ly.file);
      if (uploadedMeta.length >= 2) {
        const loaded = await Promise.all(
          uploadedMeta.map(async (ly) => {
            const tex = await loadTexture(`${baseDir}/${ly.file}${cb}`);
            const [nx, ny] = Array.isArray(ly.mesh_grid) ? ly.mesh_grid : [12, 12];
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
      const exp = rig?.expressions?.[key] || rig?.expressions?.default || {};
      expressionTarget = {
        ParamAngleZ: Number(exp.ParamAngleZ ?? 0),
        ParamAngleY: Number(exp.ParamAngleY ?? 0),
        ParamEyeLOpen: Number(exp.ParamEyeLOpen ?? 1.0),
        ParamEyeROpen: Number(exp.ParamEyeROpen ?? 1.0),
        ParamEyeBallX: Number(exp.ParamEyeBallX ?? 0),
        ParamMouthOpenY: Number(exp.ParamMouthOpenY ?? 0),
        ParamMouthForm: Number(exp.ParamMouthForm ?? 0.2),
      };
      bounceVel += 2.2;
    },
    setVowel(v) {
      const map = { a: [0.85, 0.2], i: [0.35, 0.9], u: [0.55, -0.5], e: [0.5, 0.6], o: [0.75, -0.3] };
      const pair = map[String(v || "").toLowerCase()];
      if (!pair) { manualParams.ParamMouthOpenY = 0; manualParams.ParamMouthForm = 0.2; return; }
      manualParams.ParamMouthOpenY = pair[0];
      manualParams.ParamMouthForm = pair[1];
    },
    triggerMotion(kind) {
      if (kind === "happy") this.setExpression("happy");
      else if (kind === "think" || kind === "thinking") this.setExpression("focus");
      else { bounceVel += 4.2; blinkPhase = 0.001; }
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
      Object.assign(manualParams, {
        ParamAngleX: 0, ParamAngleY: 0, ParamAngleZ: 0,
        ParamEyeLOpen: 1.0, ParamEyeROpen: 1.0,
        ParamEyeBallX: 0, ParamEyeBallY: 0,
        ParamMouthOpenY: 0, ParamMouthForm: 0.2,
        ParamBreath: 0.5, ParamPhysicsGain: 1.0,
      });
      this.setExpression("default");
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
