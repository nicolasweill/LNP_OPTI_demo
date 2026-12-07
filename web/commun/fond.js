/* Fond animé de la maquette : particules reliées, repris tel quel (canvas #fond-lnp). */
(function () {
  const c = document.getElementById('fond-lnp');
  if (!c || !c.getContext) return;
  const x = c.getContext('2d');
  const D = Math.min(devicePixelRatio || 1, 2);
  let W, H, P, raf;
  let graine = 9;
  const al = () => (graine = (graine * 16807) % 2147483647) / 2147483647;

  const redimensionner = () => {
    W = c.width = innerWidth * D;
    H = c.height = innerHeight * D;
    const n = Math.min(260, Math.round(innerWidth * innerHeight / 11000));
    P = Array.from({ length: n }, () => ({
      x: al() * W, y: al() * (H + 300 * D), z: al(),
      vx: (al() - .5) * .18 * D, vy: (al() - .5) * .18 * D
    }));
  };
  redimensionner();
  addEventListener('resize', redimensionner);

  let dernier = 0;
  const dessiner = (t) => {
    raf = requestAnimationFrame(dessiner);
    if (t - dernier < 32) return;              // 30 images par seconde : deux fois moins de travail
    dernier = t;
    x.clearRect(0, 0, W, H);
    const sy = scrollY * .3 * D, HH = H + 300 * D, m = 130 * D, Q = [];
    for (const p of P) {
      p.x += p.vx; p.y += p.vy;
      if (p.x < 0 || p.x > W) p.vx *= -1;
      if (p.y < 0 || p.y > HH) p.vy *= -1;
      Q.push([p.x, (((p.y - sy) % HH) + HH) % HH - 150 * D, p.z]);
    }
    for (let i = 0; i < Q.length; i++) {
      for (let j = i + 1; j < Q.length; j++) {
        const dx = Q[i][0] - Q[j][0]; if (dx > m || dx < -m) continue;
        const dy = Q[i][1] - Q[j][1]; if (dy > m || dy < -m) continue;
        const d = Math.hypot(dx, dy);
        if (d < m) {
          x.strokeStyle = 'rgba(90,220,230,' + (1 - d / m) * .18 + ')';
          x.lineWidth = D;
          x.beginPath(); x.moveTo(Q[i][0], Q[i][1]); x.lineTo(Q[j][0], Q[j][1]); x.stroke();
        }
      }
    }
    for (const q of Q) {
      x.fillStyle = q[2] > .7 ? 'rgba(201,166,255,.45)' : 'rgba(111,227,238,.4)';
      x.beginPath(); x.arc(q[0], q[1], (1.2 + q[2] * 2.4) * D, 0, 6.283); x.fill();
    }
  };
  raf = requestAnimationFrame(dessiner);
  addEventListener('beforeunload', () => cancelAnimationFrame(raf));
})();
