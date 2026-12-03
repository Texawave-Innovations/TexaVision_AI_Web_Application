// The ONE coordinate system shared by AI detection boxes and seat regions: normalized (0-1) coordinates of the
// VIDEO FRAME, mapped onto the letterboxed `object-fit: contain` video. Fallback 16:9 until the video has a size.
export function videoContentRect(W, H, vw, vh) {
  vw = vw || 16; vh = vh || 9
  const s = Math.min(W / vw, H / vh), dw = vw * s, dh = vh * s
  return { ox: (W - dw) / 2, oy: (H - dh) / 2, dw, dh }
}
export const clamp01 = (v) => Math.min(1, Math.max(0, v))
