// three.js scene: loads a prebuilt OBJ and binds the live stamp textures to it.
//
// Models are never generated here. Geometry comes from the preview set, which
// is keyed by groove style, and everything else -- stamp, normal map, finish --
// is applied to it at runtime. That is why changing the brand name is instant
// while changing the groove style costs a fetch.

import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { OBJLoader } from './vendor/OBJLoader.js';

const CASE_HEAD = 'case-head';
const loader = new OBJLoader();
const cache = new Map();

export class Viewer {
  constructor(canvas) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x15171c);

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

    this.#resize();
    new ResizeObserver(() => this.#resize()).observe(canvas.parentElement);
    this.renderer.setAnimationLoop(() => {
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    });
  }

  #light() {
    // Brass reads as brass only with something to reflect, so this is a small
    // three-point rig rather than a single lamp.
    this.scene.add(new THREE.HemisphereLight(0xbfd4ff, 0x2a2118, 0.55));
    const key = new THREE.DirectionalLight(0xffffff, 2.4);
    key.position.set(1, -1.6, 1.2);
    this.scene.add(key);
    const rim = new THREE.DirectionalLight(0xa8c8ff, 1.1);
    rim.position.set(-1.4, 0.8, -0.4);
    this.scene.add(rim);
    const fill = new THREE.DirectionalLight(0xffe8c0, 0.7);
    fill.position.set(0.2, 1.5, -0.8);
    this.scene.add(fill);
  }

  #resize() {
    const el = this.renderer.domElement.parentElement;
    const { clientWidth: w, clientHeight: h } = el;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  setTextures(heightCanvas, normalCanvas) {
    this.stampTexture = new THREE.CanvasTexture(heightCanvas);
    this.normalTexture = new THREE.CanvasTexture(normalCanvas);
    for (const texture of [this.stampTexture, this.normalTexture]) {
      texture.colorSpace = THREE.NoColorSpace;
      texture.anisotropy = 8;
    }
  }

  // Called on every keystroke. Cheap: the canvases have already been redrawn,
  // so this just tells the GPU to re-upload them.
  refreshStamp() {
    if (this.stampTexture) this.stampTexture.needsUpdate = true;
    if (this.normalTexture) this.normalTexture.needsUpdate = true;
  }

  setPalette(palette) {
    this.palette = palette;
    for (const [name, material] of this.materials) {
      const hex = palette[name];
      if (hex) material.color.set(hex);
    }
  }

  async load(url) {
    let object = cache.get(url);
    if (!object) {
      const text = await fetch(url).then((r) => {
        if (!r.ok) throw new Error(`${url} -- ${r.status}`);
        return r.text();
      });
      object = loader.parse(text);
      cache.set(url, object);
    }

    this.root.clear();
    this.materials.clear();
    const model = object.clone(true);

    model.traverse((child) => {
      if (!child.isMesh) return;
      const list = Array.isArray(child.material) ? child.material : [child.material];
      child.material = list.map((source) => this.#materialFor(source.name));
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
    const material = new THREE.MeshStandardMaterial({
      color: this.palette[name] || 0xb78c3d,
      metalness: 0.85,
      roughness: 0.34,
      // The stamp is impressed a tenth of a millimetre or so. That never
      // breaks the silhouette, so it is entirely a normal map -- no geometry,
      // and identical on the low-poly variant.
      normalMap: isHead ? this.normalTexture : null,
      normalScale: isHead ? new THREE.Vector2(1.6, 1.6) : undefined,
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
    const distance = radius / Math.sin((this.camera.fov * Math.PI) / 360) * 0.85;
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
