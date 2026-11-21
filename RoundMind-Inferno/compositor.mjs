import * as THREE from 'three';

// Frame pipeline:
//   1. the map, players and world effects render into a multisampled HDR target that keeps its depth;
//   2. volumetric smoke ray-marches at half resolution against that depth;
//   3. one full-screen pass combines them, adds the flashbang afterimage and white-out, then applies the
//      renderer's tone mapping and output colour space;
//   4. the first-person weapon is drawn on top by the caller.

const vertexShader = /* glsl */`
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}`;

const compositeShader = /* glsl */`
uniform sampler2D tScene;
uniform sampler2D tSmoke;
uniform sampler2D tAfter;
uniform float uSmoke;
uniform float uAfter;
uniform float uWhite;
varying vec2 vUv;
void main() {
  vec3 color = texture2D(tScene, vUv).rgb;
  if (uSmoke > 0.5) {
    vec4 smoke = texture2D(tSmoke, vUv);
    color = color * (1.0 - smoke.a) + smoke.rgb;
  }
  // Flashbang: the last image before the flash stays burnt in while the white fades.
  color = mix(color, texture2D(tAfter, vUv).rgb, uAfter);
  gl_FragColor = vec4(color, 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
  gl_FragColor.rgb = mix(gl_FragColor.rgb, vec3(1.0), uWhite);
}`;

const copyShader = /* glsl */`
uniform sampler2D tSource;
varying vec2 vUv;
void main() {
  gl_FragColor = texture2D(tSource, vUv);
}`;

export class Compositor {
  constructor(renderer) {
    const depthTexture = new THREE.DepthTexture(1, 1);
    depthTexture.type = THREE.FloatType;
    this.target = new THREE.WebGLRenderTarget(1, 1, {
      type: THREE.HalfFloatType, samples: Math.min(4, renderer.capabilities.maxSamples || 4), depthTexture,
    });
    this.smokeTarget = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType });
    this.afterTarget = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType });
    this.quadCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const quad = new THREE.PlaneGeometry(2, 2);
    this.composite = new THREE.ShaderMaterial({
      vertexShader, fragmentShader: compositeShader,
      uniforms: {
        tScene: { value: this.target.texture }, tSmoke: { value: this.smokeTarget.texture },
        tAfter: { value: this.afterTarget.texture }, uSmoke: { value: 0 }, uAfter: { value: 0 }, uWhite: { value: 0 },
      },
      depthTest: false, depthWrite: false,
    });
    this.copy = new THREE.ShaderMaterial({
      vertexShader, fragmentShader: copyShader, uniforms: { tSource: { value: this.target.texture } },
      depthTest: false, depthWrite: false, toneMapped: false,
    });
    this.quad = new THREE.Mesh(quad, this.composite);
    this.quad.frustumCulled = false;
    this.quadScene = new THREE.Scene();
    this.quadScene.add(this.quad);
    this.size = new THREE.Vector2();
    this.setSize(renderer);
  }

  setSize(renderer) {
    renderer.getDrawingBufferSize(this.size);
    const width = Math.max(1, Math.round(this.size.x));
    const height = Math.max(1, Math.round(this.size.y));
    this.target.setSize(width, height);
    this.smokeTarget.setSize(Math.max(1, Math.round(width / 2)), Math.max(1, Math.round(height / 2)));
    this.afterTarget.setSize(Math.max(1, Math.round(width / 2)), Math.max(1, Math.round(height / 2)));
  }

  renderScene(renderer, scene, camera) {
    renderer.setRenderTarget(this.target);
    renderer.clear();
    renderer.render(scene, camera);
  }

  renderSmoke(renderer, smoke, camera) {
    smoke.render(renderer, camera, this.target.depthTexture, this.smokeTarget);
  }

  /** Keep the current frame for the flashbang afterimage. */
  captureAfterimage(renderer) {
    this.quad.material = this.copy;
    renderer.setRenderTarget(this.afterTarget);
    renderer.render(this.quadScene, this.quadCamera);
    this.quad.material = this.composite;
  }

  present(renderer, { smoke = false, after = 0, white = 0 } = {}) {
    const uniforms = this.composite.uniforms;
    uniforms.uSmoke.value = smoke ? 1 : 0;
    uniforms.uAfter.value = after;
    uniforms.uWhite.value = white;
    renderer.setRenderTarget(null);
    renderer.render(this.quadScene, this.quadCamera);
  }

  dispose() {
    this.target.dispose();
    this.smokeTarget.dispose();
    this.afterTarget.dispose();
    this.composite.dispose();
    this.copy.dispose();
  }
}
