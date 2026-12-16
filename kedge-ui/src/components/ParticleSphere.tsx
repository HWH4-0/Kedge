"use client";

import { useEffect, useRef } from "react";

interface Particle {
  x: number;
  y: number;
  z: number;
  isHot: boolean;
  phase: number;
}

export function ParticleSphere() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const size = 360;
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    ctx.scale(dpr, dpr);

    // Fibonacci sphere distribution for even 3D particle spacing
    const count = 210;
    const particles: Particle[] = [];
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));

    for (let i = 0; i < count; i++) {
      const y = 1 - (i / (count - 1)) * 2;
      const radiusAtY = Math.sqrt(1 - y * y);
      const theta = goldenAngle * i;
      const x = Math.cos(theta) * radiusAtY;
      const z = Math.sin(theta) * radiusAtY;

      particles.push({
        x,
        y,
        z,
        isHot: i % 9 === 0, // ~11% warm orange "memory scar" nodes
        phase: (i * 0.43) % (Math.PI * 2),
      });
    }

    let angleY = 0;
    let angleX = 0.22;
    let targetTiltX = 0.22;
    let targetTiltY = 0;
    let rafId = 0;

    function handleMouseMove(e: MouseEvent) {
      if (!canvas) return;
      const rect = canvas.getBoundingClientRect();
      const nx = (e.clientX - rect.left) / rect.width - 0.5;
      const ny = (e.clientY - rect.top) / rect.height - 0.5;
      targetTiltX = 0.22 + ny * 0.45;
      targetTiltY = nx * 0.45;
    }

    canvas.addEventListener("mousemove", handleMouseMove);

    function render(time: number) {
      if (!ctx) return;
      ctx.clearRect(0, 0, size, size);

      angleY += 0.004;
      angleX += (targetTiltX - angleX) * 0.05;
      const effectiveY = angleY + targetTiltY;

      const cosY = Math.cos(effectiveY);
      const sinY = Math.sin(effectiveY);
      const cosX = Math.cos(angleX);
      const sinX = Math.sin(angleX);

      const cx = size / 2;
      const cy = size / 2;
      const sphereRadius = 132;

      const projected = particles.map((p) => {
        // Rotate Y
        const x1 = p.x * cosY - p.z * sinY;
        const z1 = p.z * cosY + p.x * sinY;
        // Rotate X
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = z1 * cosX + p.y * sinX;

        const scale = 320 / (320 - z2 * sphereRadius * 0.55);
        return {
          sx: cx + x1 * sphereRadius * scale,
          sy: cy + y2 * sphereRadius * scale,
          z: z2,
          scale,
          isHot: p.isHot,
          phase: p.phase,
        };
      });

      // Subtle connecting lines between front-facing hot nodes
      const hotNodes = projected.filter((p) => p.isHot && p.z > -0.1);
      ctx.lineWidth = 0.75;
      for (let i = 0; i < hotNodes.length; i++) {
        for (let j = i + 1; j < hotNodes.length; j++) {
          const dx = hotNodes[i].sx - hotNodes[j].sx;
          const dy = hotNodes[i].sy - hotNodes[j].sy;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 115) {
            const alpha = (1 - dist / 115) * 0.22;
            ctx.strokeStyle = `rgba(234, 88, 12, ${alpha})`;
            ctx.beginPath();
            ctx.moveTo(hotNodes[i].sx, hotNodes[i].sy);
            ctx.lineTo(hotNodes[j].sx, hotNodes[j].sy);
            ctx.stroke();
          }
        }
      }

      // Draw back-to-front
      projected.sort((a, b) => a.z - b.z);

      for (const p of projected) {
        const depth = (p.z + 1) / 2; // 0 (back) to 1 (front)
        if (p.isHot) {
          const pulse = 0.65 + 0.35 * Math.sin(time * 0.003 + p.phase);
          const r = (2.2 + depth * 1.8) * pulse;
          ctx.fillStyle = `rgba(234, 88, 12, ${0.35 + depth * 0.65})`;
          ctx.beginPath();
          ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
          ctx.fill();
        } else {
          const r = 1.0 + depth * 1.1;
          ctx.fillStyle = `rgba(24, 24, 27, ${0.12 + depth * 0.42})`;
          ctx.beginPath();
          ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      rafId = requestAnimationFrame(render);
    }

    rafId = requestAnimationFrame(render);

    return () => {
      cancelAnimationFrame(rafId);
      canvas.removeEventListener("mousemove", handleMouseMove);
    };
  }, []);

  return (
    <div className="relative flex items-center justify-center">
      <div className="pointer-events-none absolute h-64 w-64 rounded-full bg-orange-500/10 blur-3xl" />
      <canvas
        ref={canvasRef}
        className="relative h-[320px] w-[320px] sm:h-[360px] sm:w-[360px] cursor-grab active:cursor-grabbing"
        aria-label="Interactive 3D Hindsight incident memory sphere"
      />
    </div>
  );
}
