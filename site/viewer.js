// three.js scene: loads a prebuilt OBJ and binds the live stamp textures to it.
//
// Models are never generated here. Geometry comes from the preview set, which
// is keyed by groove style, and everything else -- stamp, normal map, finish --
// is applied to it at runtime. That is why changing the brand name is instant
// while changing the groove style costs a fetch.

import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { OBJLoader } from './vendor/OBJLoader.js';
import { bindMaterials } from './meshes.js';

const CASE_HEAD = 'case-head';
// Two plastic regions, not one. `hull-print` is the band down the outside of
// the tube and the only thing the marking map may touch; `hull-body` is the
// rest of the same plastic -- the mouth, the inside wall, the crimp -- which
// shares its colour and takes no map.
const HULL_BODY = 'hull-body';
const HULL_PRINT = 'hull-print';
const loader = new OBJLoader();
const cache = new Map();

// Matches --page in designer.css. The viewport reads as a shallow well set into
// the paper rather than a separate dark device.
const BACKDROP = 0xe5e2dc;

export class Viewer {
  constructor(canvas) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(BACKDROP);

    this.camera = new THREE.PerspectiveCamera(35, 1, 0.001, 10);
    this.camera.position.set(0.045, -0.045, 0.03);
    this.camera.up.set(0, 0, 1); // +Z is along the bore

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.enablePan = false;

    this.#light();
    this.root = new THREE.Group();
    this.scene.add(this.root);

    this.materials = new Map();
    this.palette = {};
    this.stampTexture = null;
    this.normalTexture = null;
    this.markingTexture = null;

    this.#resize();
    new ResizeObserver(() => this.#resize()).observe(canvas.parentElement);
    this.renderer.setAnimationLoop(() => {
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    });
  }

  #light() {
    // Brass reads as brass only with something to reflect, and at metalness
    // 0.85 a MeshStandardMaterial has almost no diffuse term -- essentially all
    // of its colour is reflection. Directional lights alone give it nothing to
    // reflect but a few specular dots, which is survivable against a dark
    // backdrop and looks like dirty plastic against a light one. So the base is
    // an environment map and the lamps only shape it.
    this.scene.environment = this.#environment();

    const key = new THREE.DirectionalLight(0xfff4e0, 1.5);
    key.position.set(1, -1.6, 1.2);
    this.scene.add(key);

    // Deliberately no cool rim light. A bright edge separates a model from a
    // dark background; against paper it does the opposite and dissolves the
    // silhouette into the backdrop. Separation here comes from the dark lower
    // half of the environment instead.
    const fill = new THREE.DirectionalLight(0xffe8c0, 0.35);
    fill.position.set(0.2, 1.5, -0.8);
    this.scene.add(fill);
  }

  // A gradient sky in an equirectangular canvas, prefiltered by PMREM. Bright
  // above, paper at the horizon, warm dark below, with one soft hotspot so a
  // curved case picks up a travelling highlight as it turns. Cheap enough to
  // build inline -- no HDR asset to vendor, no extra loader.
  #environment() {
    const canvas = document.createElement('canvas');
    canvas.width = 128;
    canvas.height = 64;
    const ctx = canvas.getContext('2d');

    const sky = ctx.createLinearGradient(0, 0, 0, 64);
    sky.addColorStop(0.0, '#ffffff');
    sky.addColorStop(0.42, '#f2eee4');
    sky.addColorStop(0.52, '#cfc8ba'); // horizon
    sky.addColorStop(0.75, '#7d7365');
    sky.addColorStop(1.0, '#4a423a'); // ground: the dark the metal reflects
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, 128, 64);

    const spot = ctx.createRadialGradient(38, 20, 0, 38, 20, 26);
    spot.addColorStop(0, 'rgba(255, 255, 255, 1)');
    spot.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = spot;
    ctx.fillRect(0, 0, 128, 64);

    const texture = new THREE.CanvasTexture(canvas);
    texture.mapping = THREE.EquirectangularReflectionMapping;
    texture.colorSpace = THREE.SRGBColorSpace;

    const pmrem = new THREE.PMREMGenerator(this.renderer);
    const environment = pmrem.fromEquirectangular(texture).texture;
    pmrem.dispose();
    texture.dispose();
    return environment;
  }

  #resize() {
    const el = this.renderer.domElement.parentElement;
    const { clientWidth: w, clientHeight: h } = el;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  setTextures(heightCanvas, normalCanvas, markingCanvas, ribCanvas) {
    this.stampTexture = new THREE.CanvasTexture(heightCanvas);
    this.normalTexture = new THREE.CanvasTexture(normalCanvas);
    for (const texture of [this.stampTexture, this.normalTexture]) {
      // Height and normal are data, not colour, so they must not be decoded
      // as sRGB.
      texture.colorSpace = THREE.NoColorSpace;
      texture.anisotropy = 8;
    }
    if (markingCanvas) {
      this.markingTexture = new THREE.CanvasTexture(markingCanvas);
      // This one IS colour, so it does get decoded. The band's v runs from the
      // brass upward, and OBJ puts v = 0 at the bottom of the image, so the
      // texture is flipped to match the convention Pillow writes with.
      this.markingTexture.colorSpace = THREE.SRGBColorSpace;
      this.markingTexture.anisotropy = 8;
      this.markingTexture.flipY = true;
    }
    if (ribCanvas) {
      // The ribs. Data rather than colour, like the headstamp's normal, but it
      // shares the printed band's UVs and its flip so the crowns line up with
      // the stripes the ink was masked into.
      this.ribTexture = new THREE.CanvasTexture(ribCanvas);
      this.ribTexture.colorSpace = THREE.NoColorSpace;
      this.ribTexture.anisotropy = 8;
      this.ribTexture.flipY = true;
    }
  }

  // Called on every keystroke. Cheap: the canvases have already been redrawn,
  // so this just tells the GPU to re-upload them.
  refreshStamp() {
    if (this.stampTexture) this.stampTexture.needsUpdate = true;
    if (this.normalTexture) this.normalTexture.needsUpdate = true;
    if (this.markingTexture) this.markingTexture.needsUpdate = true;
    if (this.ribTexture) this.ribTexture.needsUpdate = true;
  }

  setPalette(palette) {
    this.palette = palette;
    for (const [name, material] of this.materials) {
      // The printed band takes its colour from its map, which is redrawn on a
      // finish change anyway. Writing the palette colour over the white here
      // would undo it on the first swap, so the bug would come back the moment
      // anyone touched the finish selector rather than on load.
      if (name === HULL_PRINT) continue;
      const hex = palette[name];
      if (hex) material.color.set(hex);
    }
  }

  // Takes OBJ source rather than a URL: geometry arrives inside a bundle zip
  // that the designer has already fetched, so there is nothing left to request.
  // `key` only identifies the parse cache -- one entry per model, reused as you
  // toggle back and forth between parts and LODs.
  async load(key, text) {
    let object = cache.get(key);
    if (!object) {
      object = loader.parse(text);
      cache.set(key, object);
    }

    this.root.clear();
    this.materials.clear();
    const model = object.clone(true);

    model.traverse((child) => {
      if (!child.isMesh) return;
      // Array-ness is preserved rather than normalised, and `meshes.js` says
      // why at length: an array material on a mesh with no geometry groups is
      // never drawn at all.
      bindMaterials(child, (name) => this.#materialFor(name));
    });

    this.root.add(model);
    this.#frame(model);
    this.setPalette(this.palette);
  }

  #materialFor(name) {
    // One material instance per name, shared across the model, so a finish
    // change is a handful of colour writes rather than a rebuild.
    if (this.materials.has(name)) return this.materials.get(name);

    const isHead = name === CASE_HEAD;
    // A shotshell hull is printed, not impressed, so its map is colour rather
    // than relief -- and it replaces the diffuse value outright, which is why
    // the map carries the plastic colour as well as the ink.
    const isPrint = name === HULL_PRINT;
    const isPlastic = isPrint || name === HULL_BODY;
    const material = new THREE.MeshStandardMaterial({
      // White under the marking map. three.js multiplies `color` by `map`, and
      // the map already carries the plastic colour -- so taking the hull colour
      // from the palette here would square it, giving a hull much darker than
      // the finish and white ink that comes out as a tint of it.
      color: isPrint ? 0xffffff : this.palette[name] || 0xb78c3d,
      map: isPrint ? this.markingTexture : null,
      // Plastic is neither metallic nor polished; brass is both.
      metalness: isPlastic ? 0.0 : 0.85,
      roughness: isPlastic ? 0.55 : 0.34,
      envMapIntensity: 1.15,
      // The stamp is impressed a tenth of a millimetre or so. That never
      // breaks the silhouette, so it is entirely a normal map -- no geometry,
      // and identical on the low-poly variant.
      // Two materials carry relief now, for opposite reasons: the head is
      // impressed a tenth of a millimetre, the hull is ribbed by about as much.
      // Neither is worth a polygon.
      normalMap: isHead ? this.normalTexture : isPrint ? this.ribTexture : null,
      // Passed as a value rather than `undefined`, which three.js warns about.
      normalScale: new THREE.Vector2(1.6, 1.6),
      // The height doubles as an ambient occlusion term: recessed letters are
      // darker because they are shadowed, not because the brass changes.
      aoMap: isHead ? this.stampTexture : null,
      aoMapIntensity: isHead ? 1.0 : 0,
    });
    this.materials.set(name, material);
    return material;
  }

  #frame(model) {
    const box = new THREE.Box3().setFromObject(model);
    const centre = box.getCenter(new THREE.Vector3());
    const radius = box.getSize(new THREE.Vector3()).length() / 2;
    this.controls.target.copy(centre);
    // Fit against whichever field of view is the tighter one. `camera.fov` is
    // the vertical angle, so framing on it alone works alright in a portrait
    // viewport and crops a standing cartridge off the top in a landscape one --
    // which is what the viewport became once the subject bar moved under it.
    const vertical = (this.camera.fov * Math.PI) / 180;
    const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * this.camera.aspect);
    const distance = (radius / Math.sin(Math.min(vertical, horizontal) / 2)) * 1.05;
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    this.camera.position.copy(centre).add(direction.multiplyScalar(distance));
    this.camera.near = distance / 100;
    this.camera.far = distance * 10;
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  lookAtHead() {
    // The headstamp is the point of the tool, and it faces -Z.
    const target = this.controls.target;
    const distance = this.camera.position.distanceTo(target);
    this.camera.position.set(target.x, target.y + distance * 0.18, target.z - distance);
    this.controls.update();
  }
}
