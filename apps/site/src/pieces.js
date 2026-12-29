// Scattered sheets that come together as the Tride logo.
import {
  AmbientLight, CanvasTexture, Color, DirectionalLight, DoubleSide, DynamicDrawUsage, Euler, Fog, Group,
  InstancedMesh, MathUtils, Matrix4, MeshStandardMaterial, PerspectiveCamera, Plane, PlaneGeometry,
  Quaternion, Raycaster, Scene, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from "three";

const box = document.getElementById("scene");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const GROUND = 0x111418;
// Each half of a band: start x and y of its upper edge, direction, length. From the logo's 100 x 100 grid.
const HALVES = [
  [10, 14, 1, 40, 0], [90, 14, -1, 40, 0],
  [30, 42, 1, 20, 1], [70, 42, -1, 20, 1],
  [30, 62, 1, 20, 2], [70, 62, -1, 20, 2],
];
const SLOPE = 0.4;
const THICK = 15;

let seed = 7;
const random = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
const ease = (x) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2);

function sheetTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 96;
  canvas.height = 128;
  const c = canvas.getContext("2d");
  c.fillStyle = "#fff";
  c.beginPath();
  c.roundRect(2, 2, 92, 124, 9);
  c.fill();
  c.fillStyle = "#a9b1be";
  c.fillRect(16, 20, 38, 8);
  c.fillStyle = "#ccd2db";
  [44, 60, 76, 92].forEach((y, i) => c.fillRect(16, y, [64, 58, 64, 36][i], 5));
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

function makePieces(rows) {
  const pieces = [];
  const height = THICK / rows;
  const width = height * 0.8;
  for (const [x0, y0, side, length, layer] of HALVES) {
    const columns = Math.round(length / width);
    for (let r = 0; r < rows; r++) {
      for (let k = 0; k < columns; k++) {
        const along = ((k + 0.5) / columns) * length;
        const x = x0 + side * along;
        const y = y0 + along * SLOPE + (r + 0.5) * height;
        const angle = random() * Math.PI * 2;
        const far = 3 + random() ** 0.7 * 9;
        pieces.push({
          home: new Vector3((x - 50) / 10, (49.5 - y) / 10, (1 - layer) * 0.55 + (random() - 0.5) * 0.14),
          away: new Vector3(Math.cos(angle) * far * 1.25, Math.sin(angle) * far * 0.75, (random() - 0.6) * 13),
          tilt: new Quaternion().setFromEuler(
            new Euler((random() - 0.5) * 0.16, (random() - 0.5) * 0.2, -side * Math.atan(SLOPE) + (random() - 0.5) * 0.05),
          ),
          spin: new Euler(random() * 6.3, random() * 6.3, random() * 6.3),
          speed: 0.12 + random() * 0.3,
          phase: random() * 6.3,
          // The lowest band first, from the middle outwards.
          delay: (2 - layer) * 0.2 + (1 - along / length) * 0.22 + random() * 0.16,
          push: new Vector3(),
          rush: new Vector3(),
        });
      }
    }
  }
  return { pieces, width: width / 10, height: height / 10 };
}

function start() {
  const small = innerWidth < 760;
  const renderer = new WebGLRenderer({ antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new Scene();
  scene.background = new Color(GROUND);
  scene.fog = new Fog(GROUND, 13, 30);
  const camera = new PerspectiveCamera(32, 1, 0.1, 60);
  const group = new Group();
  scene.add(group, new AmbientLight(0xc9d4ea, 1.1));
  const key = new DirectionalLight(0xffffff, 2.6);
  key.position.set(-4, 6, 9);
  scene.add(key);

  const { pieces, width, height } = makePieces(small ? 6 : 8);
  const mesh = new InstancedMesh(
    new PlaneGeometry(width * 0.92, height * 0.94),
    new MeshStandardMaterial({ map: sheetTexture(), alphaTest: 0.5, side: DoubleSide, roughness: 0.85 }),
    pieces.length,
  );
  mesh.instanceMatrix.setUsage(DynamicDrawUsage);
  mesh.frustumCulled = false;
  const color = new Color();
  pieces.forEach((_, i) => {
    // A few sheets are marked, like the text an answer cites.
    if (random() < 0.035) color.setHSL(0.105, 0.95, 0.6);
    else color.setHSL(0.61, 0.12, 0.74 + random() * 0.22);
    mesh.setColorAt(i, color);
  });
  group.add(mesh);

  const pointer = new Vector2(9, 9);
  const look = new Vector2();
  const ray = new Raycaster();
  const plane = new Plane(new Vector3(0, 0, 1), 0);
  const touch = new Vector3(99, 99, 0);
  let gathered = still.matches ? 2 : -0.35; // Below 0, everything still floats.
  let direction = 1;

  const matrix = new Matrix4();
  const position = new Vector3();
  const turn = new Quaternion();
  const euler = new Euler();
  const size = new Vector3(1, 1, 1);
  const gap = new Vector3();

  function place(time, step) {
    for (let i = 0; i < pieces.length; i++) {
      const piece = pieces[i];
      const part = ease(MathUtils.clamp((gathered - piece.delay) / 0.62, 0, 1));
      const loose = 1 - part;
      const drift = time * piece.speed + piece.phase;
      position.copy(piece.away);
      position.x += Math.sin(drift) * 0.7;
      position.y += Math.cos(drift * 0.8) * 0.6;
      position.lerp(piece.home, part);
      // On the way in, the sheets turn around the logo a little.
      const swirl = Math.sin(part * Math.PI) * 0.55;
      position.set(
        position.x * Math.cos(swirl) - position.z * Math.sin(swirl),
        position.y,
        position.z * Math.cos(swirl) + position.x * Math.sin(swirl),
      );
      position.z += part * Math.sin(time * 0.9 - piece.home.x * 0.7 + piece.home.y * 0.9) * 0.07;

      if (step) {
        gap.copy(position).add(piece.push).sub(touch);
        const distance = Math.hypot(gap.x, gap.y);
        if (distance < 1.5) {
          const force = (1 - distance / 1.5) ** 2 * 46 * step;
          piece.rush.x += (gap.x / (distance + 0.08)) * force;
          piece.rush.y += (gap.y / (distance + 0.08)) * force;
          piece.rush.z += (0.5 + (piece.phase % 1)) * force;
        }
        piece.rush.addScaledVector(piece.push, -14 * step).multiplyScalar(Math.exp(-3.4 * step));
        piece.push.addScaledVector(piece.rush, step);
      }
      const shaken = Math.min(piece.push.length() * 0.9, 1);
      position.add(piece.push);
      euler.set(piece.spin.x + drift, piece.spin.y + drift * 0.7, piece.spin.z);
      turn.setFromEuler(euler).slerp(piece.tilt, part * (1 - shaken * 0.6));
      size.setScalar(1 + loose * 0.9);
      mesh.setMatrixAt(i, matrix.compose(position, turn, size));
    }
    mesh.instanceMatrix.needsUpdate = true;
  }

  function resize() {
    const wide = innerWidth / innerHeight;
    renderer.setSize(innerWidth, innerHeight);
    camera.aspect = wide;
    const phone = innerWidth < 760;
    // Fits the logo, which is 8 wide and 7 high, into its part of the screen.
    const share = phone ? 0.76 : 0.46;
    const tan = Math.tan(MathUtils.degToRad(camera.fov / 2)) * 2;
    camera.position.z = Math.max(8 / (tan * wide * share), 7.1 / (tan * (phone ? 0.5 : 0.74)));
    scene.fog.near = camera.position.z - 2;
    scene.fog.far = camera.position.z + 11;
    const high = tan * camera.position.z;
    group.position.set(phone ? 0 : high * wide * 0.18, high * (phone ? 0.16 : 0.03), 0);
    camera.updateProjectionMatrix();
    if (still.matches) draw(0, 0);
  }

  function draw(time, step) {
    look.lerp(pointer.x > 2 ? new Vector2() : pointer, 1 - Math.exp(-3 * step));
    group.rotation.set(-look.y * 0.16, look.x * 0.3 - 0.07, 0);
    if (step && pointer.x <= 2) {
      ray.setFromCamera(pointer, camera);
      if (ray.ray.intersectPlane(plane, touch)) group.worldToLocal(touch);
    } else touch.set(99, 99, 0);
    place(time, step);
    renderer.render(scene, camera);
  }

  let last = 0;
  let clock = 0;
  function frame(now) {
    const step = Math.min((now - last) / 1000, 0.04);
    last = now;
    clock += step;
    gathered = MathUtils.clamp(gathered + step * (direction > 0 ? 0.27 : -0.75), -0.12, 1.5);
    if (gathered <= -0.12 && direction < 0) direction = 1;
    draw(clock, step);
  }
  const run = () => {
    last = performance.now();
    renderer.setAnimationLoop(still.matches || document.hidden ? null : frame);
    if (still.matches) {
      gathered = 2;
      draw(0, 0);
    }
  };

  addEventListener("resize", resize);
  addEventListener("pointermove", (event) => {
    pointer.set((event.clientX / innerWidth) * 2 - 1, 1 - (event.clientY / innerHeight) * 2);
  });
  document.documentElement.addEventListener("pointerleave", () => pointer.set(9, 9));
  addEventListener("pointerup", (event) => event.pointerType === "touch" && pointer.set(9, 9));
  // A click on the free space scatters everything once more.
  addEventListener("click", (event) => {
    if (!event.target.closest("a") && gathered > 1) direction = -1;
  });
  document.addEventListener("visibilitychange", run);
  still.addEventListener("change", run);
  renderer.domElement.addEventListener("webglcontextlost", () => box.classList.remove("ready"));

  box.append(renderer.domElement);
  resize();
  run();
  requestAnimationFrame(() => box.classList.add("ready"));
}

try {
  start();
} catch {
  // The logo stays as a still picture.
}
