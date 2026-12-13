export function fitSize(w: number, h: number, max = 1600): { w: number; h: number } {
  const long = Math.max(w, h);
  if (long <= max) return { w, h };
  const k = max / long;
  return { w: Math.round(w * k), h: Math.round(h * k) };
}

type Drawable = HTMLVideoElement | ImageBitmap;

export function toJpeg(src: Drawable, srcW: number, srcH: number): Promise<Blob> {
  const { w, h } = fitSize(srcW, srcH);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const g = canvas.getContext("2d");
  if (!g) return Promise.reject(new Error("Photo could not be prepared."));
  g.drawImage(src, 0, 0, w, h);
  return new Promise((res, rej) =>
    canvas.toBlob((b) => (b ? res(b) : rej(new Error("Photo could not be prepared."))), "image/jpeg", 0.85));
}

export async function fileToJpeg(file: File): Promise<Blob> {
  const bmp = await createImageBitmap(file);
  try { return await toJpeg(bmp, bmp.width, bmp.height); } finally { bmp.close(); }
}
