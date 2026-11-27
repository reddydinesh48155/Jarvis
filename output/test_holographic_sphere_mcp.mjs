import { spawn } from 'child_process';

const holographicSphereCode = `
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, width / height, 0.1, 1000);
camera.position.set(0, 0, 5);

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
renderer.setSize(width, height);
renderer.setClearColor(0x000000, 1.0);
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.05;
controls.autoRotate = true;
controls.autoRotateSpeed = 1.2;

// Generate 60,000 holographic particles (surface + volume)
const particleCount = 60000;
const positions = new Float32Array(particleCount * 3);
const colors = new Float32Array(particleCount * 3);
const scales = new Float32Array(particleCount);
const randomness = new Float32Array(particleCount * 3);

const colorElectricBlue = new THREE.Color(0x00d2ff);
const colorNeonPurple = new THREE.Color(0x9d00ff);
const colorBrightCyan = new THREE.Color(0x00ffff);

for (let i = 0; i < particleCount; i++) {
  const i3 = i * 3;
  
  // Spherical distribution with inner core and outer shell
  const isCore = Math.random() < 0.35;
  const radius = isCore ? (0.2 + Math.random() * 0.9) : (1.4 + (Math.random() - 0.5) * 0.3);
  
  const theta = Math.random() * Math.PI * 2;
  const phi = Math.acos((Math.random() * 2) - 1);
  
  positions[i3] = radius * Math.sin(phi) * Math.cos(theta);
  positions[i3 + 1] = radius * Math.sin(phi) * Math.sin(theta);
  positions[i3 + 2] = radius * Math.cos(phi);
  
  // Color gradient: Core cyan/blue to outer neon purple
  const mixRatio = (radius - 0.2) / 1.5;
  const mixedColor = colorElectricBlue.clone().lerp(colorNeonPurple, mixRatio);
  if (Math.random() > 0.85) mixedColor.lerp(colorBrightCyan, 0.5);
  
  colors[i3] = mixedColor.r;
  colors[i3 + 1] = mixedColor.g;
  colors[i3 + 2] = mixedColor.b;
  
  scales[i] = Math.random() * 1.5 + 0.5;
  randomness[i3] = Math.random();
  randomness[i3 + 1] = Math.random();
  randomness[i3 + 2] = Math.random();
}

const geometry = new THREE.BufferGeometry();
geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
geometry.setAttribute('aScale', new THREE.BufferAttribute(scales, 1));
geometry.setAttribute('aRandom', new THREE.BufferAttribute(randomness, 3));

// Custom GLSL Shader Material for Holographic Glow and Dynamic Wave Displacement
const holographicShaderMaterial = new THREE.ShaderMaterial({
  transparent: true,
  depthWrite: false,
  blending: THREE.AdditiveBlending,
  vertexColors: true,
  uniforms: {
    uTime: { value: 0 },
    uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) }
  },
  vertexShader: \`
    uniform float uTime;
    uniform float uPixelRatio;
    attribute float aScale;
    attribute vec3 aRandom;
    varying vec3 vColor;
    varying float vAlpha;
    
    void main() {
      vColor = color;
      
      vec3 pos = position;
      float dist = length(pos);
      
      // Dynamic spherical harmonic wave motions
      float wave1 = sin(pos.x * 2.5 + uTime * 2.0) * cos(pos.y * 2.5 + uTime * 1.5);
      float wave2 = sin(pos.z * 3.0 + uTime * 1.8) * cos(dist * 4.0 - uTime * 2.5);
      float pulse = sin(uTime * 3.0 + aRandom.x * 6.28) * 0.08;
      
      vec3 normalVec = normalize(pos);
      pos += normalVec * (wave1 * 0.12 + wave2 * 0.08 + pulse);
      
      vec4 mvPosition = modelViewMatrix * vec4(pos, 1.0);
      gl_Position = projectionMatrix * mvPosition;
      
      // Responsive particle scale with distance attenuation
      gl_PointSize = aScale * uPixelRatio * (28.0 / -mvPosition.z);
      
      // Holographic depth alpha
      vAlpha = smoothstep(0.1, 0.9, aRandom.y * 0.6 + 0.4);
    }
  \`,
  fragmentShader: \`
    varying vec3 vColor;
    varying float vAlpha;
    
    void main() {
      // Create radial glow particle point
      float d = distance(gl_PointCoord, vec2(0.5));
      if (d > 0.5) discard;
      
      float intensity = pow(1.0 - d * 2.0, 2.2);
      gl_FragColor = vec4(vColor * (1.0 + intensity * 0.8), intensity * vAlpha);
    }
  \`
});

const particleSystem = new THREE.Points(geometry, holographicShaderMaterial);
scene.add(particleSystem);

// Holographic wireframe energetic rings
const ringGeo = new THREE.TorusGeometry(1.65, 0.008, 16, 100);
const ringMat1 = new THREE.MeshBasicMaterial({ color: 0x00d2ff, wireframe: true, transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending });
const ring1 = new THREE.Mesh(ringGeo, ringMat1);
scene.add(ring1);

const ringMat2 = new THREE.MeshBasicMaterial({ color: 0x9d00ff, wireframe: true, transparent: true, opacity: 0.3, blending: THREE.AdditiveBlending });
const ring2 = new THREE.Mesh(ringGeo, ringMat2);
ring2.rotation.x = Math.PI * 0.35;
scene.add(ring2);

const clock = new THREE.Clock();

function animate() {
  requestAnimationFrame(animate);
  const elapsedTime = clock.getElapsedTime();
  
  holographicShaderMaterial.uniforms.uTime.value = elapsedTime;
  
  ring1.rotation.y = elapsedTime * 0.3;
  ring1.rotation.z = elapsedTime * 0.2;
  ring2.rotation.x = Math.PI * 0.35 + Math.sin(elapsedTime * 0.5) * 0.2;
  ring2.rotation.y = -elapsedTime * 0.25;
  
  controls.update();
  renderer.render(scene, camera);
}
animate();
`;

const proc = spawn('npx', ['-y', '--silent', '@modelcontextprotocol/server-threejs', '--stdio'], {
  shell: true,
  stdio: ['pipe', 'pipe', 'pipe']
});

let stdout = '';
proc.stdout.on('data', d => {
  stdout += d.toString();
  const lines = stdout.split('\n');
  for (const line of lines) {
    if (!line.trim()) continue;
    try {
      const msg = JSON.parse(line);
      if (msg.id === 1) {
        console.log('Sending holographic sphere test to Three.js MCP...');
        const callTool = JSON.stringify({
          jsonrpc: '2.0',
          id: 2,
          method: 'tools/call',
          params: {
            name: 'show_threejs_scene',
            arguments: {
              code: holographicSphereCode,
              height: 600
            }
          }
        }) + '\n';
        proc.stdin.write(callTool);
      } else if (msg.id === 2) {
        console.log('MCP Response:');
        console.log(JSON.stringify(msg, null, 2));
        proc.kill();
        process.exit(0);
      }
    } catch (e) {}
  }
});

const initReq = JSON.stringify({
  jsonrpc: '2.0',
  id: 1,
  method: 'initialize',
  params: {
    protocolVersion: '2024-11-05',
    capabilities: {},
    clientInfo: { name: 'antigravity-verifier', version: '1.0' }
  }
}) + '\n';
proc.stdin.write(initReq);

setTimeout(() => {
  console.log('Timeout');
  proc.kill();
  process.exit(1);
}, 10000);
