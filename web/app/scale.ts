import * as T from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

export function instrument(canvas: HTMLCanvasElement, bounds: HTMLElement) {
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true });
  if (!gl) return;
  const renderer = new T.WebGLRenderer({
    canvas,
    context: gl,
    antialias: true,
    alpha: true,
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.7));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFShadowMap;
  const scene = new T.Scene();
  const pmrem = new T.PMREMGenerator(renderer),
    room = new RoomEnvironment();
  const env = pmrem.fromScene(room, 0.04);
  room.dispose();
  pmrem.dispose();
  scene.environment = env.texture;
  scene.environmentIntensity = 0.54;
  const camera = new T.OrthographicCamera(-5, 5, 4, -4, 0.1, 70);
  const model = new T.Group();
  scene.add(model);
  const mat = (color: string, metalness = 0.2, roughness = 0.42) =>
    new T.MeshStandardMaterial({ color, metalness, roughness });
  const porcelain = mat("#f6f8f7", 0.26),
    alloy = mat("#c5d1d6", 0.87, 0.24),
    edge = mat("#a4afb5", 0.65),
    ink = mat("#142938", 0.55),
    black = mat("#0a1925", 0.24),
    blue = mat("#1147d8", 0.2, 0.23),
    safety = mat("#ff591c", 0.15, 0.29),
    steel = mat("#ecf2f5", 0.95, 0.19);
  function block(
    g: T.Group,
    m: T.Material,
    x: number,
    y: number,
    z: number,
    w: number,
    h: number,
    d: number,
    r = 0.025,
  ) {
    const mesh = new T.Mesh(
      r ? new RoundedBoxGeometry(w, h, d, 3, r) : new T.BoxGeometry(w, h, d),
      m,
    );
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.position.set(x, y, z);
    g.add(mesh);
    return mesh;
  }
  function disc(
    g: T.Group,
    m: T.Material,
    x: number,
    y: number,
    z: number,
    r: number,
    h: number,
  ) {
    const obj = new T.Mesh(new T.CylinderGeometry(r, r, h, 32), m);
    obj.position.set(x, y, z);
    obj.castShadow = true;
    obj.receiveShadow = true;
    g.add(obj);
    return obj;
  }
  function mark(
    g: T.Group,
    x: number,
    y: number,
    z: number,
    w: number,
    d: number,
    paint: (p: CanvasRenderingContext2D, width: number, height: number) => void,
  ) {
    const c = document.createElement("canvas");
    c.width = Math.min(2048, Math.ceil(w * 260));
    c.height = Math.ceil(260 * d);
    const ctx = c.getContext("2d")!;
    paint(ctx, c.width, c.height);
    const map = new T.CanvasTexture(c);
    map.colorSpace = T.SRGBColorSpace;
    map.anisotropy = 4;
    const decal = new T.Mesh(
      new T.PlaneGeometry(w, d),
      new T.MeshBasicMaterial({ map, transparent: true, depthWrite: false }),
    );
    decal.position.set(x, y, z);
    decal.rotation.x = -Math.PI / 2;
    g.add(decal);
    return decal;
  }
  // A layered chassis and two actual guide rails. The port at right is fixed.
  block(model, ink, 0, 0.14, 0, 7.84, 0.24, 2.84, 0.11);
  block(model, edge, 0, 0.27, 0, 8, 0.27, 3, 0.125);
  block(model, porcelain, 0, 0.61, 0, 8.04, 0.67, 3.04, 0.17);
  block(model, alloy, 0, 0.928, -0.19, 7.58, 0.11, 1.65, 0.055);
  block(model, black, 0, 0.98, -0.19, 7.47, 0.095, 1.52, 0.045);
  for (const z of [-0.58, 0.2]) {
    disc(model, steel, 0, 1.112, z, 0.094, 7.12).rotation.z = Math.PI / 2;
    for (const s of [-1, 1])
      block(model, alloy, s * 3.48, 1.125, z, 0.26, 0.31, 0.35, 0.07);
  }
  for (let i = 0; i < 51; i++) {
    const long = i % 5 === 0;
    block(
      model,
      long ? ink : edge,
      -3.4 + i * 0.136,
      0.953,
      0.77 + (long ? 0.06 : 0),
      long ? 0.028 : 0.016,
      0.012,
      long ? 0.34 : 0.16,
      0,
    ).castShadow = false;
  }
  mark(model, 0, 0.956, 1.158, 7.48, 0.29, (ctx, w, h) => {
    ctx.fillStyle = "#183041";
    ctx.textAlign = "center";
    ctx.font = "bold 52px monospace";
    for (let i = 0; i < 11; i++)
      ctx.fillText(
        String(i).padStart(2, "0"),
        w * (0.0455 + (0.909 * i) / 10),
        h * 0.8,
      );
  });
  mark(model, 0, 0.954, -1.185, 6.88, 0.246, (p, w, h) => {
    p.fillStyle = "#294350";
    p.font = "bold 41px monospace";
    p.fillText("T A S K P U R S E    /    0 1", 12, h * 0.72);
    p.textAlign = "right";
    p.fillText("+", w - 4, h * 0.72);
  });
  for (const x of [-3.69, 3.69])
    for (const z of [1.14, -1.15]) {
      disc(model, ink, x, 0.948, z, 0.099, 0.02);
      disc(model, alloy, x, 0.959, z, 0.078, 0.02);
      block(model, ink, x, 0.97, z, 0.105, 0.01, 0.016, 0).rotation.y = x;
    }
  const carriage = new T.Group(),
    stop = new T.Group();
  model.add(carriage, stop);
  block(carriage, black, 0, 1.26, -0.165, 1.39, 0.22, 1.61, 0.09);
  block(carriage, blue, 0, 1.65, -0.165, 1.42, 0.85, 1.71, 0.148);
  for (let i = -4; i <= 4; i++)
    block(carriage, blue, i * 0.115, 1.63, 0.69, 0.048, 0.39, 0.04, 0.02);
  block(carriage, porcelain, 0, 1.265, 0.696, 0.09, 0.145, 0.04, 0.01);
  mark(carriage, 0, 2.08, -0.16, 1.15, 1.15, (p) => {
    p.fillStyle = "white";
    p.fillRect(36, 65, 154, 33);
    p.fillRect(91, 65, 34, 169);
    p.lineWidth = 33;
    p.strokeStyle = "white";
    p.beginPath();
    p.arc(183, 129, 47, -Math.PI / 2, Math.PI / 2);
    p.lineTo(144, 176);
    p.stroke();
    p.fillStyle = "#ff6928";
    p.beginPath();
    p.arc(186, 220, 20, 0, 2 * Math.PI);
    p.fill();
  });
  block(stop, ink, 0, 1.22, -0.16, 0.47, 0.19, 1.56, 0.045);
  block(stop, safety, 0, 1.54, -0.16, 0.47, 0.66, 1.84, 0.078);
  for (let i = -3; i <= 3; i++)
    block(stop, safety, 0, 1.88, -0.16 + i * 0.183, 0.31, 0.05, 0.082, 0.022);
  block(stop, porcelain, 0, 1.355, 0.765, 0.055, 0.22, 0.012, 0.005);
  const guard = block(model, safety, 0, 1.054, -0.19, 1, 0.03, 0.126, 0.014);
  const face = mark(model, -2.24, 0.58, 1.526, 2.1, 0.24, (ctx, w, h) => {
    ctx.font = "bold 47px monospace";
    ctx.fillStyle = "#243e50";
    ctx.fillText("TP–01   //   USDC", 4, h * 0.78);
  });
  face.rotation.x = 0;
  for (let i = 0; i < 16; i++)
    block(model, ink, 2.3 + i * 0.078, 0.55, 1.516, 0.037, 0.238, 0.026, 0.01);
  block(model, blue, -3.59, 0.57, 1.515, 0.17, 0.16, 0.035, 0.017);
  const shadow = mark(model, 0, -0.01, 0, 11, 5.4, (p, w, h) => {
    p.filter = "blur(66px)";
    p.fillStyle = "rgba(16,44,60,.39)";
    p.fillRect(w * 0.147, h * 0.3, w * 0.75, h * 0.52);
  });
  shadow.material.opacity = 0.66;
  const floor = new T.Mesh(
    new T.PlaneGeometry(60, 60),
    new T.ShadowMaterial({ opacity: 0.1 }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.03;
  floor.receiveShadow = true;
  scene.add(floor);
  const key = new T.DirectionalLight("#fffaf0", 1.65);
  key.position.set(-4, 9, 4);
  key.castShadow = true;
  Object.assign(key.shadow.camera, {
    left: -6,
    right: 6,
    top: 6,
    bottom: -6,
    near: 0.1,
    far: 28,
  });
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.bias = -0.0003;
  key.shadow.normalBias = 0.012;
  key.shadow.radius = 3;
  scene.add(key, new T.HemisphereLight("#ffffff", "#9baec0", 1.22));
  const rim = new T.DirectionalLight("#dae9ff", 1.45);
  rim.position.set(5, 3, -5);
  scene.add(rim);
  const pose = { angle: 0.54, rise: 8.1, x: -1.4, stop: 1 };
  let visible = true;
  function render() {
    if (!visible) return;
    camera.position.set(0, pose.rise, 10);
    camera.lookAt(0, 0.85, 0);
    model.rotation.y = pose.angle;
    carriage.position.x = pose.x;
    stop.position.x = pose.stop;
    guard.scale.x = 3.31 - pose.stop;
    guard.position.x = (3.31 + pose.stop) / 2;
    renderer.render(scene, camera);
  }
  const resize = new ResizeObserver(() => {
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (!w || !h) return;
    const span = Math.max(9.55, (6.45 * w) / h);
    camera.left = -span / 2;
    camera.right = span / 2;
    camera.top = (span * h) / w / 2;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
    render();
  });
  resize.observe(canvas);
  const observer = new IntersectionObserver((entries) => {
    visible = entries[0].isIntersecting;
    render();
  });
  observer.observe(canvas);
  gsap.registerPlugin(ScrollTrigger);
  const scroll = gsap.to(pose, {
    angle: 0.23,
    rise: 13,
    ease: "none",
    onUpdate: render,
    scrollTrigger: {
      trigger: bounds,
      start: "top top",
      end: "bottom 20%",
      scrub: 0.38,
    },
  });
  let move: gsap.core.Tween | undefined;
  return {
    position(floor: number, job: number) {
      const stop = 2.92 - floor * 4.76;
      move?.kill();
      move = gsap.to(pose, {
        stop,
        x: Math.min(-2.6 + job * 4.6, stop - 1.02),
        duration: 0.46,
        ease: "power3.out",
        onUpdate: render,
      });
    },
    dispose() {
      move?.kill();
      scroll.scrollTrigger?.kill();
      scroll.kill();
      resize.disconnect();
      observer.disconnect();
      const materials = new Set<T.Material>();
      scene.traverse((o) => {
        if (o instanceof T.Mesh) {
          o.geometry.dispose();
          materials.add(o.material);
        }
      });
      materials.forEach((m) => {
        if (m instanceof T.MeshBasicMaterial) m.map?.dispose();
        m.dispose();
      });
      env.dispose();
      key.shadow.dispose();
      renderer.dispose();
    },
  };
}
