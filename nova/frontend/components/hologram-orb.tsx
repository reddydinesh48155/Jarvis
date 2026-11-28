"use client";

import { useEffect, useRef, useState } from "react";
import * as THREE from "three";

export type OrbVoiceStatus = "connecting" | "connected" | "disconnected";
export type OrbAgentState = "listening" | "thinking" | "speaking";
export type OrbVisualState =
  | "idle"
  | "listening"
  | "processing"
  | "speaking"
  | "connecting"
  | "offline"
  | "error";

export interface HologramOrbProps {
  voiceStatus: OrbVoiceStatus;
  agentState: OrbAgentState;
  isMicEnabled: boolean;
  isUserSpeaking: boolean;
  isAgentSpeaking: boolean;
  hasError?: boolean;
  getAudioLevel?: () => number;
  className?: string;
}

interface StatePreset {
  intensity: number;
  flowSpeed: number;
  swirlSpeed: number;
  waveStrength: number;
  particleSpeed: number;
  auroraOpacity: number;
  primaryColor: THREE.Color;
  secondaryColor: THREE.Color;
  accentColor: THREE.Color;
}

const PRESETS: Record<OrbVisualState, StatePreset> = {
  idle: {
    intensity: 0.72,
    flowSpeed: 0.55,
    swirlSpeed: 0.35,
    waveStrength: 0.34,
    particleSpeed: 0.42,
    auroraOpacity: 0.32,
    primaryColor: new THREE.Color("#18e0ff"),
    secondaryColor: new THREE.Color("#1bf2b8"),
    accentColor: new THREE.Color("#2563eb"),
  },
  listening: {
    intensity: 1.0,
    flowSpeed: 1.15,
    swirlSpeed: 0.75,
    waveStrength: 0.62,
    particleSpeed: 0.95,
    auroraOpacity: 0.52,
    primaryColor: new THREE.Color("#22f0ff"),
    secondaryColor: new THREE.Color("#2dd4bf"),
    accentColor: new THREE.Color("#3b82f6"),
  },
  processing: {
    intensity: 1.08,
    flowSpeed: 1.65,
    swirlSpeed: 2.35,
    waveStrength: 0.72,
    particleSpeed: 1.35,
    auroraOpacity: 0.68,
    primaryColor: new THREE.Color("#38bdf8"),
    secondaryColor: new THREE.Color("#22d3ee"),
    accentColor: new THREE.Color("#4f46e5"),
  },
  speaking: {
    intensity: 1.18,
    flowSpeed: 1.45,
    swirlSpeed: 1.05,
    waveStrength: 1.05,
    particleSpeed: 1.25,
    auroraOpacity: 0.82,
    primaryColor: new THREE.Color("#38f8ff"),
    secondaryColor: new THREE.Color("#34f5c5"),
    accentColor: new THREE.Color("#3b82f6"),
  },
  connecting: {
    intensity: 0.66,
    flowSpeed: 0.95,
    swirlSpeed: 1.4,
    waveStrength: 0.45,
    particleSpeed: 0.72,
    auroraOpacity: 0.4,
    primaryColor: new THREE.Color("#22d3ee"),
    secondaryColor: new THREE.Color("#0ea5e9"),
    accentColor: new THREE.Color("#1d4ed8"),
  },
  offline: {
    intensity: 0.28,
    flowSpeed: 0.24,
    swirlSpeed: 0.16,
    waveStrength: 0.12,
    particleSpeed: 0.16,
    auroraOpacity: 0.1,
    primaryColor: new THREE.Color("#38657a"),
    secondaryColor: new THREE.Color("#2a4d69"),
    accentColor: new THREE.Color("#1e293b"),
  },
  error: {
    intensity: 0.42,
    flowSpeed: 0.3,
    swirlSpeed: 0.2,
    waveStrength: 0.2,
    particleSpeed: 0.22,
    auroraOpacity: 0.16,
    primaryColor: new THREE.Color("#38bdf8"),
    secondaryColor: new THREE.Color("#9466ff"),
    accentColor: new THREE.Color("#f59e0b"),
  },
};

export function resolveOrbVisualState({
  voiceStatus,
  agentState,
  isMicEnabled,
  isUserSpeaking,
  isAgentSpeaking,
  hasError = false,
}: Pick<
  HologramOrbProps,
  "voiceStatus" | "agentState" | "isMicEnabled" | "isUserSpeaking" | "isAgentSpeaking" | "hasError"
>): OrbVisualState {
  if (hasError) return "error";
  if (voiceStatus === "disconnected") return "offline";
  if (voiceStatus === "connecting") return "connecting";
  if (agentState === "speaking" || isAgentSpeaking) return "speaking";
  if (agentState === "thinking") return "processing";
  if (isMicEnabled || isUserSpeaking) return "listening";
  return "idle";
}

const STATE_LABELS: Record<OrbVisualState, string> = {
  idle: "NOVA holographic core idling",
  listening: "NOVA holographic core listening",
  processing: "NOVA holographic core processing",
  speaking: "NOVA holographic core speaking",
  connecting: "NOVA holographic core connecting",
  offline: "NOVA holographic core offline",
  error: "NOVA holographic core attention needed",
};

// Branchless 3D Simplex noise + ridged energy filament helpers
const NOISE_3D_GLSL = /* glsl */ `
vec4 permute(vec4 x) { return mod(((x * 34.0) + 1.0) * x, 289.0); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

float snoise(vec3 v) {
  const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
  const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 i = floor(v + dot(v, C.yyy));
  vec3 x0 = v - i + dot(i, C.xxx);
  vec3 g = step(x0.yzx, x0.xyz);
  vec3 l = 1.0 - g;
  vec3 i1 = min(g.xyz, l.zxy);
  vec3 i2 = max(g.xyz, l.zxy);
  vec3 x1 = x0 - i1 + C.xxx;
  vec3 x2 = x0 - i2 + C.yyy;
  vec3 x3 = x0 - D.yyy;
  i = mod(i, 289.0);
  vec4 p = permute(permute(permute(
    i.z + vec4(0.0, i1.z, i2.z, 1.0))
    + i.y + vec4(0.0, i1.y, i2.y, 1.0))
    + i.x + vec4(0.0, i1.x, i2.x, 1.0));
  float n_ = 1.0 / 7.0;
  vec3 ns = n_ * D.wyz - D.xzx;
  vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
  vec4 x_ = floor(j * ns.z);
  vec4 y_ = floor(j - 7.0 * x_);
  vec4 x = x_ * ns.x + ns.yyyy;
  vec4 y = y_ * ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4(x.xy, y.xy);
  vec4 b1 = vec4(x.zw, y.zw);
  vec4 s0 = floor(b0) * 2.0 + 1.0;
  vec4 s1 = floor(b1) * 2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
  vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
  vec3 p0 = vec3(a0.xy, h.x);
  vec3 p1 = vec3(a0.zw, h.y);
  vec3 p2 = vec3(a1.xy, h.z);
  vec3 p3 = vec3(a1.zw, h.w);
  vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
  p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
  vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
  m = m * m;
  return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}

mat2 rot2(float a) {
  float c = cos(a);
  float s = sin(a);
  return mat2(c, -s, s, c);
}
`;

const CORE_VERTEX_SHADER = /* glsl */ `
uniform float uTime;
uniform float uAudio;
uniform float uSwirlClock;
varying vec3 vLocalPos;
varying vec3 vNormalView;
varying vec3 vViewPos;

${NOISE_3D_GLSL}

void main() {
  vLocalPos = position;
  float ripple = snoise(position * 2.4 + vec3(0.0, -uTime * 1.4, uSwirlClock * 0.5));
  vec3 displaced = position + normal * (ripple * (0.012 + uAudio * 0.045));
  vec4 mvPosition = modelViewMatrix * vec4(displaced, 1.0);
  vViewPos = -mvPosition.xyz;
  vNormalView = normalize(normalMatrix * normal);
  gl_Position = projectionMatrix * mvPosition;
}
`;

const CORE_FRAGMENT_SHADER = /* glsl */ `
uniform float uTime;
uniform float uFlowClock;
uniform float uSwirlClock;
uniform float uAudio;
uniform float uIntensity;
uniform vec3 uPrimaryColor;
uniform vec3 uSecondaryColor;
uniform vec3 uAccentColor;

varying vec3 vLocalPos;
varying vec3 vNormalView;
varying vec3 vViewPos;

${NOISE_3D_GLSL}

void main() {
  vec3 N = normalize(vNormalView);
  vec3 V = normalize(vViewPos);
  float ndotv = clamp(abs(dot(N, V)), 0.0, 1.0);

  vec3 p = normalize(vLocalPos);
  p.xz = rot2(uSwirlClock * 0.35 + p.y * 0.9) * p.xz;

  // Domain-warped ridge plasma for sharp internal filaments
  vec3 warp = vec3(
    snoise(p * 1.65 + vec3(uFlowClock * 0.38, -uFlowClock * 0.25, 0.0)),
    snoise(p.yzx * 1.75 + vec3(0.0, uFlowClock * 0.42, -uFlowClock * 0.31)),
    snoise(p.zxy * 1.60 + vec3(-uFlowClock * 0.29, 0.0, uFlowClock * 0.36))
  );
  vec3 wp1 = p * 2.1 + warp * 0.85;
  vec3 wp2 = p.yzx * 2.8 - warp * 0.72 + vec3(uFlowClock * 0.22);

  float fil1 = pow(clamp(1.0 - abs(snoise(wp1)), 0.0, 1.0), 4.2);
  float fil2 = pow(clamp(1.0 - abs(snoise(wp2)), 0.0, 1.0), 5.0);

  // Subtle curved internal plasma arc
  float band = pow(1.0 - abs(sin(p.y * 3.8 + warp.x * 1.9 - uFlowClock * 0.8)), 6.0);

  // Core luminescence + edge depth blending
  float coreFade = smoothstep(0.04, 0.92, ndotv);
  float hotspot = pow(clamp(dot(p, normalize(vec3(-0.32, 0.62, 0.71))), 0.0, 1.0), 3.0);

  vec3 color = vec3(0.0);
  color += uAccentColor * (0.28 + fil1 * 0.45);
  color += uPrimaryColor * (fil1 * 1.15 + band * 0.42 + hotspot * (0.45 + uAudio * 0.65));
  color += uSecondaryColor * (fil2 * 1.15 + band * 0.25);
  color += vec3(0.88, 0.99, 1.0) * (pow(fil1 * fil2 * 2.1, 1.3) + hotspot * uAudio * 0.55);

  float alpha = clamp((0.18 + fil1 * 0.68 + fil2 * 0.6 + band * 0.35 + uAudio * 0.24) * uIntensity * (0.45 + 0.55 * coreFade), 0.0, 1.0);
  gl_FragColor = vec4(color * uIntensity * (0.85 + uAudio * 0.45), alpha);
}
`;

const SHELL_VERTEX_SHADER = /* glsl */ `
varying vec3 vLocalPos;
varying vec3 vNormalView;
varying vec3 vViewPos;

void main() {
  vLocalPos = position;
  vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
  vViewPos = -mvPosition.xyz;
  vNormalView = normalize(normalMatrix * normal);
  gl_Position = projectionMatrix * mvPosition;
}
`;

const SHELL_FRAGMENT_SHADER = /* glsl */ `
uniform float uTime;
uniform float uFlowClock;
uniform float uAudio;
uniform float uIntensity;
uniform vec3 uPrimaryColor;
uniform vec3 uSecondaryColor;

varying vec3 vLocalPos;
varying vec3 vNormalView;
varying vec3 vViewPos;

${NOISE_3D_GLSL}

void main() {
  vec3 N = normalize(vNormalView);
  vec3 V = normalize(vViewPos);
  float ndotv = clamp(dot(N, V), 0.0, 1.0);

  // Crisp holographic glass Fresnel rim
  float rim = pow(1.0 - ndotv, 2.75);
  float outerRim = pow(1.0 - ndotv, 6.2);

  // Top-left studio glass specular highlight & bottom turquoise caustic bounce
  vec3 L1 = normalize(vec3(-0.48, 0.72, 0.52));
  vec3 H1 = normalize(L1 + V);
  float spec = pow(max(dot(N, H1), 0.0), 42.0);
  float rimArc = smoothstep(-0.4, 0.9, dot(normalize(vLocalPos), normalize(vec3(-0.35, 0.85, 0.3))));

  // Faint diagonal holographic caustic glints across glass surface
  float glintNoise = pow(clamp(1.0 - abs(snoise(vLocalPos * 2.5 + vec3(uFlowClock * 0.3))), 0.0, 1.0), 6.0);

  vec3 glassColor = mix(uSecondaryColor, uPrimaryColor, 0.55 + 0.45 * rimArc);
  vec3 col = glassColor * (rim * 1.15 + glintNoise * rim * 0.7);
  col += vec3(0.88, 0.99, 1.0) * (outerRim * (0.95 + uAudio * 0.6) + spec * 1.1);

  float alpha = clamp((rim * 0.78 + outerRim * 0.55 + spec * 0.75 + glintNoise * 0.2) * uIntensity, 0.0, 0.95);
  gl_FragColor = vec4(col * (0.85 + uIntensity * 0.35 + uAudio * 0.35), alpha);
}
`;

const AURORA_VERTEX_SHADER = /* glsl */ `
varying vec2 vUv;

void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`;

const AURORA_FRAGMENT_SHADER = /* glsl */ `
uniform float uTime;
uniform float uFlowClock;
uniform float uAudio;
uniform float uAuroraOpacity;
uniform vec3 uPrimaryColor;
uniform vec3 uSecondaryColor;
uniform vec3 uAccentColor;

varying vec2 vUv;

${NOISE_3D_GLSL}

void main() {
  vec2 centered = vUv * 2.0 - 1.0;
  float radial = length(centered * vec2(1.05, 0.95));
  float maskX = exp(-centered.x * centered.x * 2.2);
  float maskY = smoothstep(1.0, 0.15, abs(centered.y)) * smoothstep(-1.0, -0.35, centered.y);
  float sphereVoid = smoothstep(0.18, 0.62, radial);

  vec3 p = vec3(vUv.x * 3.8, vUv.y * 1.15 - uFlowClock * 0.32, uTime * 0.14);
  float n1 = pow(clamp(1.0 - abs(snoise(p)), 0.0, 1.0), 3.6);
  float n2 = pow(clamp(1.0 - abs(snoise(p * vec3(1.8, 0.85, 1.2) + vec3(2.4, -uFlowClock * 0.42, 0.0))), 0.0, 1.0), 4.5);

  // Dynamic upward light rays hugging outside of sphere
  float rays = (n1 * 0.65 + n2 * 0.85) * maskX * maskY * (0.35 + 0.65 * sphereVoid);
  vec3 col = mix(uAccentColor, uPrimaryColor, smoothstep(0.1, 0.7, 1.0 - vUv.y));
  col = mix(col, uSecondaryColor, n2 * 0.65);
  col += vec3(0.85, 0.98, 1.0) * pow(rays, 2.2) * (0.4 + uAudio * 0.7);

  float alpha = clamp(rays * uAuroraOpacity * (0.75 + uAudio * 0.65), 0.0, 0.85);
  gl_FragColor = vec4(col, alpha);
}
`;

const FLOOR_VERTEX_SHADER = /* glsl */ `
varying vec2 vPosXZ;

void main() {
  vPosXZ = position.xy;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`;

const FLOOR_FRAGMENT_SHADER = /* glsl */ `
uniform float uTime;
uniform float uWaveClock;
uniform float uFlowClock;
uniform float uAudio;
uniform float uIntensity;
uniform float uWaveStrength;
uniform vec3 uPrimaryColor;
uniform vec3 uSecondaryColor;
uniform vec3 uAccentColor;

varying vec2 vPosXZ;

${NOISE_3D_GLSL}

void main() {
  float r = length(vPosXZ);
  float theta = atan(vPosXZ.y, vPosXZ.x);

  // Soft black radial boundary so ground vanishes smoothly into pure black background
  float outerFade = smoothstep(3.55, 0.35, r);
  if (outerFade <= 0.001) discard;

  // Direct underneath radial hotspot illuminated by floating orb
  float hotspot = exp(-r * r * (1.55 - uAudio * 0.35)) * (0.65 + uAudio * 0.55);

  // Domain-warped radial plasma veins spreading outward from center
  float warpA = snoise(vec3(vPosXZ * 1.15, uFlowClock * 0.22));
  float warpB = snoise(vec3(vPosXZ * 2.35 - vec2(uFlowClock * 0.16), uTime * 0.14));
  float warpedTheta = theta + warpA * 0.52 + warpB * 0.22;

  vec3 streakCoord = vec3(cos(warpedTheta) * 2.4, sin(warpedTheta) * 2.4, r * 0.95 - uFlowClock * 0.45);
  float veinA = pow(clamp(1.0 - abs(snoise(streakCoord)), 0.0, 1.0), 5.2);
  float veinB = pow(clamp(1.0 - abs(snoise(streakCoord * 1.7 + vec3(3.1, 1.7, -uFlowClock * 0.3))), 0.0, 1.0), 6.2);
  float veins = (veinA * 0.9 + veinB * 0.85) * smoothstep(0.18, 0.72, r) * exp(-r * 0.42);

  // Concentric outward energy shockwaves triggered naturally by active voice/audio energy
  float wavePhase = fract(r * 0.42 - uWaveClock * 0.62);
  float waveRing = exp(-pow((wavePhase - 0.18) * 9.5, 2.0)) * smoothstep(0.05, 0.4, r) * exp(-r * 0.35);
  float secondaryRing = exp(-pow((fract(r * 0.42 - uWaveClock * 0.62 + 0.5) - 0.18) * 11.0, 2.0)) * exp(-r * 0.45);
  float rings = (waveRing + secondaryRing * 0.65) * uWaveStrength * (0.55 + uAudio * 0.95);

  vec3 col = vec3(0.0);
  col += mix(uAccentColor, uPrimaryColor, 0.7) * hotspot * 0.95;
  col += mix(uPrimaryColor, uSecondaryColor, veinB) * veins * (0.8 + uWaveStrength * 1.05 + uAudio * 0.85);
  col += mix(uPrimaryColor, vec3(0.88, 0.99, 1.0), 0.45) * rings * 1.15;

  float alpha = clamp((hotspot * 0.7 + veins * (0.65 + uWaveStrength * 0.55) + rings * 0.8) * outerFade * uIntensity, 0.0, 0.95);
  gl_FragColor = vec4(col * uIntensity, alpha);
}
`;

const PARTICLE_VERTEX_SHADER = /* glsl */ `
uniform float uTime;
uniform float uParticleClock;
uniform float uSwirlClock;
uniform float uAudio;
uniform float uWaveStrength;
uniform float uPixelRatio;

attribute float aSeed;
attribute float aLayer;
attribute vec3 aBase;

varying float vAlpha;
varying float vHueMix;

void main() {
  vec3 pos = position;

  if (aLayer < 0.5) {
    // Tight orbital sparkles hugging sphere
    float ang = aBase.x + uSwirlClock * (0.28 + aSeed * 0.32);
    float rad = aBase.y * (1.0 + uAudio * 0.11 * sin(uTime * 3.0 + aSeed * 12.0));
    pos.x = cos(ang) * cos(aBase.z) * rad;
    pos.z = sin(ang) * cos(aBase.z) * rad;
    pos.y = 0.24 + sin(aBase.z) * rad + sin(uTime * 1.2 + aSeed * 10.0) * 0.06;
    vAlpha = 0.45 + 0.55 * (0.5 + 0.5 * sin(uTime * 2.8 + aSeed * 25.0));
  } else if (aLayer < 1.5) {
    // Rising luminous cyan/turquoise wisps ascending from floor around sphere
    float cycle = fract(aBase.y + uParticleClock * (0.12 + aSeed * 0.14));
    float angle = aBase.x + uSwirlClock * 0.18 + cycle * 0.8;
    float spread = aBase.z + cycle * 0.45;
    pos.x = cos(angle) * spread;
    pos.z = sin(angle) * spread;
    pos.y = -1.16 + cycle * 3.25;
    vAlpha = sin(cycle * 3.14159265) * (0.4 + 0.6 * uWaveStrength);
  } else {
    // Radial spark streams skimming just above glowing floor plane
    float flow = fract(aBase.y + uParticleClock * (0.22 + aSeed * 0.18));
    float r = 0.35 + flow * 2.95;
    float ang = aBase.x + sin(flow * 4.0 + aSeed * 6.28) * 0.18;
    pos.x = cos(ang) * r;
    pos.z = sin(ang) * r;
    pos.y = -1.14 + abs(sin(flow * 6.28 + aSeed * 9.0)) * 0.14;
    vAlpha = sin(flow * 3.14159265) * (0.28 + 0.72 * uWaveStrength + uAudio * 0.4);
  }

  vHueMix = aSeed;
  vec4 mvPosition = modelViewMatrix * vec4(pos, 1.0);
  float baseSize = (aLayer < 0.5 ? 26.0 : aLayer < 1.5 ? 34.0 : 28.0) * (0.7 + aSeed * 0.75);
  gl_PointSize = baseSize * uPixelRatio * (1.0 / max(-mvPosition.z, 0.8)) * (1.0 + uAudio * 0.25);
  gl_Position = projectionMatrix * mvPosition;
}
`;

const PARTICLE_FRAGMENT_SHADER = /* glsl */ `
uniform float uIntensity;
uniform vec3 uPrimaryColor;
uniform vec3 uSecondaryColor;
uniform vec3 uAccentColor;

varying float vAlpha;
varying float vHueMix;

void main() {
  float d = length(gl_PointCoord - 0.5);
  if (d > 0.5) discard;
  float glow = exp(-d * d * 22.0);
  float core = smoothstep(0.18, 0.0, d);

  vec3 tint = vHueMix < 0.4
    ? uPrimaryColor
    : vHueMix < 0.75
    ? uSecondaryColor
    : uAccentColor;

  vec3 col = tint * glow + vec3(0.92, 1.0, 1.0) * core * 0.75;
  gl_FragColor = vec4(col * (0.85 + uIntensity * 0.4), clamp(glow * vAlpha * uIntensity, 0.0, 1.0));
}
`;

// Deterministic PRNG so hydration and particle seeding stay consistent
function createSeededRandom(seed = 42): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

export function HologramOrb({
  voiceStatus,
  agentState,
  isMicEnabled,
  isUserSpeaking,
  isAgentSpeaking,
  hasError = false,
  getAudioLevel,
  className = "",
}: HologramOrbProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const visualState = resolveOrbVisualState({
    voiceStatus,
    agentState,
    isMicEnabled,
    isUserSpeaking,
    isAgentSpeaking,
    hasError,
  });

  const targetStateRef = useRef<OrbVisualState>(visualState);
  targetStateRef.current = visualState;

  const audioCallbackRef = useRef(getAudioLevel);
  audioCallbackRef.current = getAudioLevel;

  const [webglFailed, setWebglFailed] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const prefersReducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
    } catch {
      setWebglFailed(true);
      return;
    }

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(dpr);
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";
    renderer.domElement.style.display = "block";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 30);
    camera.position.set(0, 0.45, 5.25);
    camera.lookAt(0, -0.08, 0);

    const initialPreset = PRESETS[targetStateRef.current];
    const sharedColors = {
      primary: initialPreset.primaryColor.clone(),
      secondary: initialPreset.secondaryColor.clone(),
      accent: initialPreset.accentColor.clone(),
    };

    // 1. Floating orb group (inner plasma + outer Fresnel glass)
    const orbGroup = new THREE.Group();
    orbGroup.position.set(0, 0.24, 0);
    scene.add(orbGroup);

    const coreUniforms = {
      uTime: { value: 0 },
      uFlowClock: { value: 0 },
      uSwirlClock: { value: 0 },
      uAudio: { value: 0 },
      uIntensity: { value: initialPreset.intensity },
      uPrimaryColor: { value: sharedColors.primary },
      uSecondaryColor: { value: sharedColors.secondary },
      uAccentColor: { value: sharedColors.accent },
    };
    const coreGeo = new THREE.SphereGeometry(0.95, 64, 64);
    const coreMat = new THREE.ShaderMaterial({
      uniforms: coreUniforms,
      vertexShader: CORE_VERTEX_SHADER,
      fragmentShader: CORE_FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
    const coreMesh = new THREE.Mesh(coreGeo, coreMat);
    orbGroup.add(coreMesh);

    const shellUniforms = {
      uTime: { value: 0 },
      uFlowClock: { value: 0 },
      uAudio: { value: 0 },
      uIntensity: { value: initialPreset.intensity },
      uPrimaryColor: { value: sharedColors.primary },
      uSecondaryColor: { value: sharedColors.secondary },
    };
    const shellGeo = new THREE.SphereGeometry(1.03, 64, 64);
    const shellMat = new THREE.ShaderMaterial({
      uniforms: shellUniforms,
      vertexShader: SHELL_VERTEX_SHADER,
      fragmentShader: SHELL_FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.FrontSide,
    });
    const shellMesh = new THREE.Mesh(shellGeo, shellMat);
    orbGroup.add(shellMesh);

    // 2. Vertical aurora light curtains behind & flanking the sphere
    const auroraUniforms = {
      uTime: { value: 0 },
      uFlowClock: { value: 0 },
      uAudio: { value: 0 },
      uAuroraOpacity: { value: initialPreset.auroraOpacity },
      uPrimaryColor: { value: sharedColors.primary },
      uSecondaryColor: { value: sharedColors.secondary },
      uAccentColor: { value: sharedColors.accent },
    };
    const auroraGeo = new THREE.PlaneGeometry(5.2, 4.1);
    const auroraMat = new THREE.ShaderMaterial({
      uniforms: auroraUniforms,
      vertexShader: AURORA_VERTEX_SHADER,
      fragmentShader: AURORA_FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
    const auroraBack = new THREE.Mesh(auroraGeo, auroraMat);
    auroraBack.position.set(0, 0.32, -0.45);
    scene.add(auroraBack);

    // 3. Reflective floor energy hotspot, branching veins & shockwaves
    const floorUniforms = {
      uTime: { value: 0 },
      uWaveClock: { value: 0 },
      uFlowClock: { value: 0 },
      uAudio: { value: 0 },
      uIntensity: { value: initialPreset.intensity },
      uWaveStrength: { value: initialPreset.waveStrength },
      uPrimaryColor: { value: sharedColors.primary },
      uSecondaryColor: { value: sharedColors.secondary },
      uAccentColor: { value: sharedColors.accent },
    };
    const floorGeo = new THREE.PlaneGeometry(7.6, 7.6);
    const floorMat = new THREE.ShaderMaterial({
      uniforms: floorUniforms,
      vertexShader: FLOOR_VERTEX_SHADER,
      fragmentShader: FLOOR_FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const floorMesh = new THREE.Mesh(floorGeo, floorMat);
    floorMesh.rotation.x = -Math.PI / 2;
    floorMesh.position.set(0, -1.18, 0);
    scene.add(floorMesh);

    // 4. GPU particle cloud (orbital halo + rising aurora wisps + radial ground sparks)
    const particleCount = 280;
    const positions = new Float32Array(particleCount * 3);
    const baseData = new Float32Array(particleCount * 3);
    const seeds = new Float32Array(particleCount);
    const layers = new Float32Array(particleCount);
    const rand = createSeededRandom(2026);

    for (let i = 0; i < particleCount; i += 1) {
      const seed = rand();
      seeds[i] = seed;
      if (i < 110) {
        layers[i] = 0;
        baseData[i * 3] = rand() * Math.PI * 2;
        baseData[i * 3 + 1] = 1.12 + rand() * 0.78;
        baseData[i * 3 + 2] = (rand() - 0.5) * Math.PI * 0.82;
      } else if (i < 200) {
        layers[i] = 1;
        baseData[i * 3] = rand() * Math.PI * 2;
        baseData[i * 3 + 1] = rand();
        baseData[i * 3 + 2] = 0.65 + rand() * 1.45;
      } else {
        layers[i] = 2;
        baseData[i * 3] = rand() * Math.PI * 2;
        baseData[i * 3 + 1] = rand();
        baseData[i * 3 + 2] = 0;
      }
    }

    const particleGeo = new THREE.BufferGeometry();
    particleGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    particleGeo.setAttribute("aBase", new THREE.BufferAttribute(baseData, 3));
    particleGeo.setAttribute("aSeed", new THREE.BufferAttribute(seeds, 1));
    particleGeo.setAttribute("aLayer", new THREE.BufferAttribute(layers, 1));

    const particleUniforms = {
      uTime: { value: 0 },
      uParticleClock: { value: 0 },
      uSwirlClock: { value: 0 },
      uAudio: { value: 0 },
      uWaveStrength: { value: initialPreset.waveStrength },
      uIntensity: { value: initialPreset.intensity },
      uPixelRatio: { value: dpr },
      uPrimaryColor: { value: sharedColors.primary },
      uSecondaryColor: { value: sharedColors.secondary },
      uAccentColor: { value: sharedColors.accent },
    };
    const particleMat = new THREE.ShaderMaterial({
      uniforms: particleUniforms,
      vertexShader: PARTICLE_VERTEX_SHADER,
      fragmentShader: PARTICLE_FRAGMENT_SHADER,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const particles = new THREE.Points(particleGeo, particleMat);
    scene.add(particles);

    const updateSize = () => {
      const rect = container.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.position.z = width < 440 ? 5.95 : 5.25;
      camera.updateProjectionMatrix();
    };
    updateSize();

    const resizeObserver = new ResizeObserver(updateSize);
    resizeObserver.observe(container);

    let pointerX = 0;
    let pointerY = 0;
    const handlePointerMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      pointerX = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
      pointerY = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    };
    const handlePointerLeave = () => {
      pointerX = 0;
      pointerY = 0;
    };
    container.addEventListener("pointermove", handlePointerMove, { passive: true });
    container.addEventListener("pointerleave", handlePointerLeave, { passive: true });

    let rafId = 0;
    let disposed = false;
    let lastTs = performance.now();
    let elapsed = 0;
    let flowClock = 0;
    let swirlClock = 0;
    let waveClock = 0;
    let particleClock = 0;
    let smoothedAudio = 0;

    let curIntensity = initialPreset.intensity;
    let curFlowSpeed = initialPreset.flowSpeed;
    let curSwirlSpeed = initialPreset.swirlSpeed;
    let curWaveStrength = initialPreset.waveStrength;
    let curParticleSpeed = initialPreset.particleSpeed;
    let curAuroraOpacity = initialPreset.auroraOpacity;

    const renderFrame = (now: number) => {
      if (disposed) return;
      rafId = requestAnimationFrame(renderFrame);

      if (document.hidden) {
        lastTs = now;
        return;
      }

      const rawDt = Math.min((now - lastTs) / 1000, 0.05);
      lastTs = now;
      const dt = prefersReducedMotion ? rawDt * 0.08 : rawDt;

      const rawAudio = audioCallbackRef.current ? Math.min(Math.max(audioCallbackRef.current(), 0), 1) : 0;
      const audioAlpha = 1 - Math.exp(-rawDt * (rawAudio > smoothedAudio ? 16 : 5));
      smoothedAudio += (rawAudio - smoothedAudio) * audioAlpha;

      const preset = PRESETS[targetStateRef.current];
      const blend = 1 - Math.exp(-rawDt * 4.5);

      curIntensity += (preset.intensity - curIntensity) * blend;
      curFlowSpeed += (preset.flowSpeed - curFlowSpeed) * blend;
      curSwirlSpeed += (preset.swirlSpeed - curSwirlSpeed) * blend;
      curWaveStrength += (preset.waveStrength - curWaveStrength) * blend;
      curParticleSpeed += (preset.particleSpeed - curParticleSpeed) * blend;
      curAuroraOpacity += (preset.auroraOpacity - curAuroraOpacity) * blend;

      sharedColors.primary.lerp(preset.primaryColor, blend);
      sharedColors.secondary.lerp(preset.secondaryColor, blend);
      sharedColors.accent.lerp(preset.accentColor, blend);

      elapsed += dt;
      flowClock += dt * (curFlowSpeed + smoothedAudio * 1.15);
      swirlClock += dt * (curSwirlSpeed + smoothedAudio * 0.9);
      waveClock += dt * (0.45 + curWaveStrength * 0.55 + smoothedAudio * 1.1);
      particleClock += dt * (curParticleSpeed + smoothedAudio * 1.2);

      // Gentle floating hover & responsive audio scale
      const bob = prefersReducedMotion ? 0 : Math.sin(elapsed * 1.35) * 0.06;
      const scale = 1 + smoothedAudio * 0.13 + (targetStateRef.current === "speaking" ? Math.sin(elapsed * 5.2) * 0.018 : 0);
      orbGroup.position.y = 0.24 + bob;
      orbGroup.scale.setScalar(scale);

      if (!prefersReducedMotion) {
        orbGroup.rotation.y += dt * (0.14 + curSwirlSpeed * 0.22);
        orbGroup.rotation.x += (pointerY * -0.14 - orbGroup.rotation.x) * 0.04;
        orbGroup.rotation.z += (pointerX * -0.12 - orbGroup.rotation.z) * 0.04;
      }

      coreUniforms.uTime.value = elapsed;
      coreUniforms.uFlowClock.value = flowClock;
      coreUniforms.uSwirlClock.value = swirlClock;
      coreUniforms.uAudio.value = smoothedAudio;
      coreUniforms.uIntensity.value = curIntensity;

      shellUniforms.uTime.value = elapsed;
      shellUniforms.uFlowClock.value = flowClock;
      shellUniforms.uAudio.value = smoothedAudio;
      shellUniforms.uIntensity.value = curIntensity;

      auroraUniforms.uTime.value = elapsed;
      auroraUniforms.uFlowClock.value = flowClock;
      auroraUniforms.uAudio.value = smoothedAudio;
      auroraUniforms.uAuroraOpacity.value = curAuroraOpacity;

      floorUniforms.uTime.value = elapsed;
      floorUniforms.uFlowClock.value = flowClock;
      floorUniforms.uWaveClock.value = waveClock;
      floorUniforms.uAudio.value = smoothedAudio;
      floorUniforms.uIntensity.value = curIntensity;
      floorUniforms.uWaveStrength.value = curWaveStrength;

      particleUniforms.uTime.value = elapsed;
      particleUniforms.uParticleClock.value = particleClock;
      particleUniforms.uSwirlClock.value = swirlClock;
      particleUniforms.uAudio.value = smoothedAudio;
      particleUniforms.uWaveStrength.value = curWaveStrength;
      particleUniforms.uIntensity.value = curIntensity;

      renderer.render(scene, camera);
    };

    rafId = requestAnimationFrame(renderFrame);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      container.removeEventListener("pointermove", handlePointerMove);
      container.removeEventListener("pointerleave", handlePointerLeave);
      coreGeo.dispose();
      coreMat.dispose();
      shellGeo.dispose();
      shellMat.dispose();
      auroraGeo.dispose();
      auroraMat.dispose();
      floorGeo.dispose();
      floorMat.dispose();
      particleGeo.dispose();
      particleMat.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  if (webglFailed) {
    return (
      <div
        role="img"
        aria-label={STATE_LABELS[visualState]}
        data-orb-state={visualState}
        className={`relative flex items-center justify-center overflow-hidden bg-[#02060c] ${className}`}
      >
        <div
          className={`relative h-44 w-44 rounded-full border border-cyan-300/60 bg-[radial-gradient(circle_at_35%_30%,rgba(224,250,255,0.65),rgba(34,211,238,0.35)_38%,rgba(37,99,235,0.22)_70%,transparent_100%)] shadow-[0_0_70px_rgba(34,211,238,0.45),inset_0_0_32px_rgba(45,212,191,0.5)] transition-all duration-500 ${
            visualState === "speaking" || visualState === "listening"
              ? "scale-105 opacity-100"
              : visualState === "offline" || visualState === "error"
              ? "scale-95 opacity-45"
              : "animate-pulse opacity-90"
          }`}
        />
        <div className="pointer-events-none absolute bottom-6 h-12 w-72 rounded-full bg-[radial-gradient(ellipse_at_center,rgba(34,211,238,0.35),transparent_70%)] blur-md" />
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={STATE_LABELS[visualState]}
      data-orb-state={visualState}
      className={`relative overflow-hidden bg-[#02060c] ${className}`}
    />
  );
}
