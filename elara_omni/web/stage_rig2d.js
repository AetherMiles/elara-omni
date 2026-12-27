// ELARA Puppet2D Studio — Zero-SDK WebGL2 2.5D FFD Mesh, Hierarchical FK Bone Solver
// & Coupled Spring-Pendulum Physics Renderer (inspired by LangCore Live2D Studio & live2d-forge).
// Turns ANY single illustration's split RGBA layers + rig.json into a living 60fps Live2D avatar
// with mouse gaze tracking, auto blink, 60fps WebAudio lip-sync, draggable FK bones & mesh overlay.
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
  let imgW = 576;
  let imgH = 768;

  // Interactive studio toggles
  let showBones = Boolean(opts.showBones);
  let showMesh = Boolean(opts.showMesh);
  let cameraPreset = opts.cameraPreset || "full";
  let panX = 0;
  let panY = 0;
  let zoomMul = 1.0;

  // Live parameters (Live2D Cubism / 52D compatible naming)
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
  let blinkPhase = 0; // 0 = open, >0 animating

  // Real-time 60fps WebAudio lip-sync
  let audioCtx = null;
  let audioAnalyser = null;
  let audioData = null;
  const connectedEls = new WeakSet();
  let externalMouth = 0;
  let smoothMouth = 0;

  // Physics pendulum state per bone: { angle, vel }
  const physState = new Map();
  // Computed world FK transforms per bone: { px, py, tx, ty, angle, dx, dy }
  const boneWorld = new Map();
  // Loaded layer records: { meta, tex, nx, ny, uvs, indices, posBuf, uvBuf, idxBuf, posArr, visible }
  const layers = [];

  // Overlay 2D canvas for crisp FK skeleton & mesh wireframe rendering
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
    let baseScale = 1.0;
    let focusY = 0.48;
    if (cameraPreset === "portrait") {
      baseScale = 1.48;
      focusY = 0.27;
    } else if (cameraPreset === "closeup") {
      baseScale = 2.32;
      focusY = rig?.landmarks?.face_cy ?? 0.14;
    } else {
      baseScale = 0.94;
      focusY = 0.49;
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

  // Convert normalized image coords [0..1]x[0..1] (y down) -> WebGL NDC [-1..1]x[-1..1] (y up)
  function imgToNdc(u, v, vt) {
    const nx = (u - 0.5) * 2.0 * vt.sx + vt.offX;
    const ny = -(v - 0.5) * 2.0 * vt.sy + vt.offY;
    return [nx, ny];
  }
  function ndcToCanvasPx(nx, ny) {
    return [(nx * 0.5 + 0.5) * ovCanvas.width, (0.5 - ny * 0.5) * ovCanvas.height];
  }
  function clientToImgCoords(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const nx = ((clientX - rect.left) / Math.max(1, rect.width)) * 2.0 - 1.0;
    const ny = 1.0 - ((clientY - rect.top) / Math.max(1, rect.height)) * 2.0;
    const vt = getViewTransform();
    const u = (nx - vt.offX) / (2.0 * vt.sx) + 0.5;
    const v = -(ny - vt.offY) / (2.0 * vt.sy) + 0.5;
    return [u, v];
  }

  function stepFKAndPhysics(dt, nowSec) {
    if (!rig || !Array.isArray(rig.bones)) return;
    const breathWave = Math.sin(nowSec * 1.95) * (0.35 + manualParams.ParamBreath * 0.65);
    const swayWave = Math.sin(nowSec * 0.85) * 0.6;
    const physGain = Math.max(0, Math.min(2.5, manualParams.ParamPhysicsGain));

    // Spring bounce impulse on tap
    const bAcc = -38.0 * bounceImpulse - 6.5 * bounceVel;
    bounceVel += bAcc * dt;
    bounceImpulse += bounceVel * dt;

    // Combined head angles (gaze + sliders + expression)
    const headX = Math.max(-30, Math.min(30, manualParams.ParamAngleX + smoothGX * 16));
    const headY = Math.max(-30, Math.min(30, manualParams.ParamAngleY + expressionTarget.ParamAngleY + smoothGY * 12));
    const headZ = Math.max(-30, Math.min(30, manualParams.ParamAngleZ + expressionTarget.ParamAngleZ + smoothGX * 6 + swayWave * 1.6));

    const headAccX = (headX - prevHeadAngleX) / Math.max(0.008, dt);
    const headAccZ = (headZ - prevHeadAngleZ) / Math.max(0.008, dt);
    prevHeadAngleX = headX;
    prevHeadAngleZ = headZ;

    // Hierarchical FK solve (parents always precede children in build_fk_bone_tree)
    boneWorld.clear();
    const deg2rad = Math.PI / 180;
    for (const b of rig.bones) {
      const parentW = b.parent ? boneWorld.get(b.parent) : null;
      const p0x = b.pivot[0];
      const p0y = b.pivot[1];
      const t0x = b.tip[0];
      const t0y = b.tip[1];

      // Local target angle in radians
      let localAngle = 0;
      let localDy = 0;
      if (b.id === "root") {
        localAngle = swayWave * 0.55 * deg2rad;
        localDy = bounceImpulse * 0.012;
      } else if (b.id === "pelvis") {
        localAngle = swayWave * 0.45 * deg2rad;
      } else if (b.id === "chest") {
        localAngle = (swayWave * 0.8 + headX * 0.06) * deg2rad;
        localDy = -breathWave * 0.0045;
      } else if (b.id === "neck") {
        localAngle = headZ * 0.35 * deg2rad;
      } else if (b.id === "head") {
        localAngle = headZ * 0.65 * deg2rad;
        localDy = -headY * 0.00045;
      } else if (b.physics) {
        let st = physState.get(b.id);
        if (!st) { st = { angle: 0, vel: 0 }; physState.set(b.id, st); }
        const k = Math.max(4, Number(b.stiffness || 18));
        const damp = Math.max(1.2, Number(b.damping || 4));
        const limit = (Number(b.angle_limit || 18) * deg2rad) * Math.max(0.4, physGain);
        // Coupled inertial force from head motion, breathing & tap bounce
        let drive = (-headAccZ * 0.0014 - headAccX * 0.0011 - bounceVel * 0.06) * physGain;
        if (b.id === "hair_L") drive += Math.sin(nowSec * 2.1 + 0.4) * 0.04 * physGain;
        if (b.id === "hair_R") drive += Math.sin(nowSec * 2.1 + 2.2) * 0.04 * physGain;
        if (b.id === "hair_back") drive += Math.sin(nowSec * 1.45) * 0.055 * physGain;
        if (b.id === "skirt_center") drive = (-swayWave * 0.045 - bounceVel * 0.04) * physGain;
        if (b.id === "arm_L") drive = (breathWave * 0.035 + Math.sin(nowSec * 1.1) * 0.025) * physGain;
        if (b.id === "arm_R") drive = (-breathWave * 0.035 - Math.sin(nowSec * 1.1 + 0.8) * 0.025) * physGain;
        const acc = -k * st.angle - damp * st.vel + drive * k;
        st.vel += acc * dt;
        st.angle = Math.max(-limit, Math.min(limit, st.angle + st.vel * dt));
        localAngle = st.angle;
      }

      let px = p0x;
      let py = p0y + localDy;
      let worldAngle = localAngle;
      let dx = 0;
      let dy = localDy;
      if (parentW) {
        const ca = Math.cos(parentW.angle);
        const sa = Math.sin(parentW.angle);
        const rx = p0x - parentW.restPx;
        const ry = p0y - parentW.restPy;
        px = parentW.px + rx * ca - ry * sa;
        py = parentW.py + rx * sa + ry * ca + localDy;
        worldAngle = parentW.angle + localAngle;
        dx = px - p0x;
        dy = py - p0y;
      }
      const c2 = Math.cos(worldAngle);
      const s2 = Math.sin(worldAngle);
      const bvx = t0x - p0x;
      const bvy = t0y - p0y;
      const tx = px + bvx * c2 - bvy * s2;
      const ty = py + bvx * s2 + bvy * c2;

      boneWorld.set(b.id, {
        restPx: p0x, restPy: p0y, px, py, tx, ty, angle: worldAngle, dx, dy,
      });
    }
    return { headX, headY, headZ, breathWave };
  }

  function deformLayer(ly, vt, frameState) {
    const lm = rig.landmarks || {};
    const bw = boneWorld.get(ly.meta.bone_id) || {
      restPx: 0.5, restPy: 0.5, px: 0.5, py: 0.5, angle: 0, dx: 0, dy: 0,
    };
    const zDepth = Number(ly.meta.z_depth || 0);
    const { headX, headY, breathWave, blinkMul, mouthOpen } = frameState;
    const parallaxX = (headX / 30.0) * 0.022 * zDepth;
    const parallaxY = -(headY / 30.0) * 0.014 * zDepth;
    const ca = Math.cos(bw.angle);
    const sa = Math.sin(bw.angle);

    const isHead = ly.meta.id === "head_face";
    const isTorso = ly.meta.id === "torso";
    const isSkirt = ly.meta.id === "legs_skirt";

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

    const eyeLOpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeLOpen * expressionTarget.ParamEyeLOpen * blinkMul));
    const eyeROpen = Math.max(0.05, Math.min(1.25, manualParams.ParamEyeROpen * expressionTarget.ParamEyeROpen * blinkMul));
    const eyeBallX = Math.max(-1, Math.min(1, manualParams.ParamEyeBallX + expressionTarget.ParamEyeBallX + smoothGX * 0.55));
    const eyeBallY = Math.max(-1, Math.min(1, manualParams.ParamEyeBallY + smoothGY * 0.45));
    const mForm = manualParams.ParamMouthForm + (expressionTarget.ParamMouthForm - 0.2);

    const uvs = ly.uvs;
    const pos = ly.posArr;
    const nVerts = uvs.length / 2;
    for (let i = 0; i < nVerts; i++) {
      let u = uvs[i * 2];
      let v = uvs[i * 2 + 1];

      // 1. Local FFD deformations before world FK transform
      if (isHead) {
        // 2.5D head turn foreshortening (Cubic-like smooth dome shift)
        const du = (u - fcx) / frx;
        const dv = (v - fcy) / fry;
        const r2 = du * du + dv * dv;
        if (r2 < 2.2) {
          const dome = Math.exp(-r2 * 0.65);
          u += (headX / 30.0) * 0.015 * dome;
          v -= (headY / 30.0) * 0.011 * dome;
          // Subtle cheek squish on turn
          u -= (headX / 30.0) * 0.006 * du * dome;
        }
        // Left & Right Eye Blink + Jelly Gaze Follow
        const dlx = (u - eyeLx) / eyeRxRad;
        const dly = (v - eyeY) / eyeRyRad;
        const el2 = dlx * dlx + dly * dly;
        if (el2 < 2.4) {
          const wE = Math.exp(-el2 * 1.1);
          v += (eyeY - v) * (1.0 - eyeLOpen) * 0.72 * wE;
          u += eyeBallX * eyeRxRad * 0.16 * wE;
          v -= eyeBallY * eyeRyRad * 0.14 * wE;
        }
        const drx = (u - eyeRx) / eyeRxRad;
        const dry = (v - eyeY) / eyeRyRad;
        const er2 = drx * drx + dry * dry;
        if (er2 < 2.4) {
          const wE = Math.exp(-er2 * 1.1);
          v += (eyeY - v) * (1.0 - eyeROpen) * 0.72 * wE;
          u += eyeBallX * eyeRxRad * 0.16 * wE;
          v -= eyeBallY * eyeRyRad * 0.14 * wE;
        }
        // 60fps Audio Lip-Sync Mouth Open & Smile Form
        const dmx = (u - mouthX) / mouthRx;
        const dmy = (v - mouthY) / mouthRy;
        const m2 = dmx * dmx + dmy * dmy;
        if (m2 < 2.6) {
          const wM = Math.exp(-m2 * 0.95);
          if (mouthOpen > 0.01) {
            const signY = dmy >= 0 ? 1.0 : -0.45;
            v += signY * mouthRy * mouthOpen * 0.85 * wM;
          }
          // Subtle smile corners lift
          v -= mForm * mouthRy * 0.18 * (dmx * dmx) * wM;
        }
      } else if (isTorso) {
        // Gentle chest breathing expansion
        const chestY = Number(lm.chest_y ?? 0.32);
        const cNorm = (v - chestY) / 0.12;
        const dtc = Math.exp(-(cNorm * cNorm));
        u += (u - fcx) * breathWave * 0.014 * dtc;
        v -= breathWave * 0.004 * dtc;
      } else if (isSkirt) {
        // Skirt hem sway weighted below waist
        const waistY = Number(lm.waist_y ?? 0.46);
        const wSk = Math.max(0, Math.min(1, (v - waistY) / 0.28));
        u += Math.sin(bw.angle) * 0.09 * wSk * wSk;
      }

      // 2. Hierarchical FK rotation around bound bone pivot
      const rx = u - bw.restPx;
      const ry = v - bw.restPy;
      const wu = bw.px + rx * ca - ry * sa + parallaxX;
      const wv = bw.py + rx * sa + ry * ca + parallaxY;

      const [ndcX, ndcY] = imgToNdc(wu, wv, vt);
      pos[i * 2] = ndcX;
      pos[i * 2 + 1] = ndcY;
    }

    gl.bindBuffer(gl.ARRAY_BUFFER, ly.posBuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, pos);
  }

  function drawOverlay(vt) {
    if (!ovCtx) return;
    ovCtx.clearRect(0, 0, ovCanvas.width, ovCanvas.height);
    if (!showMesh && !showBones) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    if (showMesh) {
      ovCtx.save();
      ovCtx.strokeStyle = "rgba(84, 118, 220, 0.34)";
      ovCtx.lineWidth = 0.8 * dpr;
      for (const ly of layers) {
        if (!ly.visible) continue;
        const pos = ly.posArr;
        const idx = ly.indices;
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

    if (showBones && rig && Array.isArray(rig.bones)) {
      ovCtx.save();
      for (const b of rig.bones) {
        const bw = boneWorld.get(b.id);
        if (!bw) continue;
        const [nPx, nPy] = imgToNdc(bw.px, bw.py, vt);
        const [nTx, nTy] = imgToNdc(bw.tx, bw.ty, vt);
        const [x0, y0] = ndcToCanvasPx(nPx, nPy);
        const [x1, y1] = ndcToCanvasPx(nTx, nTy);

        const isPhys = Boolean(b.physics);
        const strokeCol = b.id === draggedBoneId
          ? "#F59E0B"
          : (isPhys ? "#14B8A6" : "#4F46E5");
        const fillCol = b.id === draggedBoneId
          ? "rgba(245, 158, 11, 0.28)"
          : (isPhys ? "rgba(20, 184, 166, 0.22)" : "rgba(79, 70, 229, 0.22)");

        // Tapered Live2D-style FK bone diamond
        const vx = x1 - x0;
        const vy = y1 - y0;
        const len = Math.hypot(vx, vy) || 1;
        const perpX = (-vy / len) * Math.min(8 * dpr, len * 0.16);
        const perpY = (vx / len) * Math.min(8 * dpr, len * 0.16);
        const mx = x0 + vx * 0.22;
        const my = y0 + vy * 0.22;

        ovCtx.beginPath();
        ovCtx.moveTo(x0, y0);
        ovCtx.lineTo(mx + perpX, my + perpY);
        ovCtx.lineTo(x1, y1);
        ovCtx.lineTo(mx - perpX, my - perpY);
        ovCtx.closePath();
        ovCtx.fillStyle = fillCol;
        ovCtx.fill();
        ovCtx.strokeStyle = strokeCol;
        ovCtx.lineWidth = 1.6 * dpr;
        ovCtx.stroke();

        // Draggable pivot & tip joints
        for (const [jx, jy, r] of [[x0, y0, 4.4 * dpr], [x1, y1, 3.2 * dpr]]) {
          ovCtx.beginPath();
          ovCtx.arc(jx, jy, r, 0, Math.PI * 2);
          ovCtx.fillStyle = "#FFFFFF";
          ovCtx.fill();
          ovCtx.strokeStyle = strokeCol;
          ovCtx.lineWidth = 1.8 * dpr;
          ovCtx.stroke();
        }
      }
      ovCtx.restore();
    }
  }

  let lastFrameMs = performance.now();
  function renderLoop(nowMs) {
    if (disposed) return;
    rafId = requestAnimationFrame(renderLoop);
    if (paused || !rig || !layers.length) return;

    const dt = Math.min(0.05, Math.max(0.004, (nowMs - lastFrameMs) / 1000));
    lastFrameMs = nowMs;
    const nowSec = nowMs / 1000;

    resize();
    smoothGX += (pointerNX - smoothGX) * Math.min(1, dt * 7.5);
    smoothGY += (pointerNY - smoothGY) * Math.min(1, dt * 7.5);

    // Natural blink curve
    let blinkMul = 1.0;
    if (nowMs >= nextBlinkAt && blinkPhase === 0) {
      blinkPhase = 0.001;
    }
    if (blinkPhase > 0) {
      blinkPhase += dt * 6.5;
      if (blinkPhase >= 1.0) {
        blinkPhase = 0;
        nextBlinkAt = nowMs + 2800 + Math.random() * 3200;
      } else {
        blinkMul = 1.0 - Math.sin(blinkPhase * Math.PI) * 0.94;
      }
    }

    // 60fps WebAudio lip-sync sampler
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

    for (const ly of layers) {
      if (!ly.visible || !ly.tex) continue;
      deformLayer(ly, vt, frameState);

      gl.bindTexture(gl.TEXTURE_2D, ly.tex);
      gl.bindBuffer(gl.ARRAY_BUFFER, ly.posBuf);
      gl.enableVertexAttribArray(locPos);
      gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

      gl.bindBuffer(gl.ARRAY_BUFFER, ly.uvBuf);
      gl.enableVertexAttribArray(locUv);
      gl.vertexAttribPointer(locUv, 2, gl.FLOAT, false, 0, 0);

      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ly.idxBuf);
      gl.drawElements(gl.TRIANGLES, ly.indices.length, gl.UNSIGNED_SHORT, 0);
    }

    drawOverlay(vt);
  }

  // ── Pointer Interactions: Gaze Track, Tap Bounce, Drag Pan OR Drag FK Bone Joint ──
  let draggingPan = false;
  let draggedBoneId = "";
  let draggedEnd = "pivot"; // "pivot" | "tip"
  let downX = 0;
  let downY = 0;
  let lastPX = 0;
  let lastPY = 0;

  function findHitBoneJoint(u, v) {
    if (!showBones || !rig || !Array.isArray(rig.bones)) return null;
    let best = null;
    let bestD = 0.045;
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
      }
      return;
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
        bounceVel += 4.2;
      }
    }
  }

  function onWheel(ev) {
    ev.preventDefault();
    const factor = ev.deltaY > 0 ? 0.92 : 1.09;
    zoomMul = Math.max(0.65, Math.min(2.6, zoomMul * factor));
  }

  window.addEventListener("pointermove", onWinMove, { passive: true });
  canvas.addEventListener("pointerdown", onPointerDown);
  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerup", onPointerUp);
  canvas.addEventListener("pointercancel", onPointerUp);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  const ro = typeof ResizeObserver !== "undefined" && wrapEl ? new ResizeObserver(resize) : null;
  if (ro && wrapEl) ro.observe(wrapEl);

  // ── Load rig.json & all aligned split RGBA layer textures ──
  (async () => {
    try {
      const r = await fetch(opts.rigUrl, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      if (disposed) return;
      rig = data;
      imgW = Number(data.width || 576);
      imgH = Number(data.height || 768);
      if (data.params) Object.assign(manualParams, data.params);

      const baseDir = opts.baseUrl || opts.rigUrl.replace(/\/rig\.json(\?.*)?$/, "");
      const qs = opts.rigUrl.includes("?") ? opts.rigUrl.slice(opts.rigUrl.indexOf("?")) : "";
      const loaded = await Promise.all(
        (data.layers || []).map(async (ly) => {
          const url = `${baseDir}/${ly.file}${qs}`;
          const tex = await loadTexture(url);
          const [nx, ny] = Array.isArray(ly.mesh_grid) ? ly.mesh_grid : [10, 10];
          const mesh = buildMeshBuffers(nx, ny);
          return { meta: ly, tex, nx, ny, visible: ly.visible !== false, ...mesh };
        })
      );
      if (disposed) return;
      for (const item of loaded) {
        if (item.tex) layers.push(item);
      }
      if (!layers.length) throw new Error("No textures loaded");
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
    setCamera(preset) {
      cameraPreset = preset || "full";
      panX = 0;
      panY = 0;
      zoomMul = 1.0;
    },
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
      bounceVel += 2.6;
    },
    triggerMotion(kind) {
      if (kind === "happy") this.setExpression("happy");
      else if (kind === "think") this.setExpression("focus");
      else {
        bounceVel += 4.6;
        blinkPhase = 0.001;
      }
    },
    setParam(name, val) {
      if (name in manualParams) manualParams[name] = Number(val);
    },
    getParams() { return Object.assign({}, manualParams); },
    setShowBones(v) { showBones = Boolean(v); },
    setShowMesh(v) { showMesh = Boolean(v); },
    setLayerVisible(layerId, visible) {
      const hit = layers.find((l) => l.meta.id === layerId);
      if (hit) hit.visible = Boolean(visible);
    },
    getRigData() { return rig; },
    reset() {
      cameraPreset = "full";
      panX = 0;
      panY = 0;
      zoomMul = 1.0;
      Object.assign(manualParams, {
        ParamAngleX: 0, ParamAngleY: 0, ParamAngleZ: 0,
        ParamEyeLOpen: 1.0, ParamEyeROpen: 1.0,
        ParamEyeBallX: 0, ParamEyeBallY: 0,
        ParamMouthOpenY: 0, ParamMouthForm: 0.2,
        ParamBreath: 0.5, ParamPhysicsGain: 1.0,
      });
      this.setExpression("default");
    },
    setMouthOpen(v) {
      externalMouth = Math.max(0, Math.min(1, Number(v) || 0));
    },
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
      for (const ly of layers) {
        try {
          if (ly.tex) gl.deleteTexture(ly.tex);
          gl.deleteBuffer(ly.posBuf);
          gl.deleteBuffer(ly.uvBuf);
          gl.deleteBuffer(ly.idxBuf);
        } catch {}
      }
      layers.length = 0;
    },
  };
};
