export type Photo = { preview: string; data: string };

/** compressPhoto — уменьшает фото еды перед отправкой в чат или в каталог продуктов. Рисует JPEG не длиннее maxSide и отдаёт превью плюс base64 без префикса. */
export async function compressPhoto(file: File, maxSide: number, quality: number): Promise<Photo> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const dataUrl = canvas.toDataURL("image/jpeg", quality);
  return { preview: dataUrl, data: dataUrl.slice(dataUrl.indexOf(",") + 1) };
}
