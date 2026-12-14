// World <-> minimap transform, shared by the 2D and (later) 3D views.
//
// Source 2 world units (inches), Z-up. The minimap image is a square covering
// [-radius, radius] on both axes, centered on (0, 0), with +y pointing up on screen.
// Verified on match 152127157 (game v6909): 98.4% of hero positions land on floor pixels.

/** World (x, y) -> fraction of the minimap image (0..1, origin top-left). */
export function worldToMinimap(x, y, radius) {
  return [(x + radius) / (2 * radius), (radius - y) / (2 * radius)];
}

/** Source yaw (degrees, 0 = +x, counter-clockwise) -> screen-space unit vector (y down). */
export function yawToScreenDir(yawDeg) {
  const r = (yawDeg * Math.PI) / 180;
  return [Math.cos(r), -Math.sin(r)];
}
