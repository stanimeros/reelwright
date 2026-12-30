// tinyasr (WebAssembly) runner for _tinyasr.py:
//   node _tinyasr.mjs <wasm> <model.tzf.gz> <vad.onnx.gz> <lang> <audio.f32>…
// audio = 16 kHz mono float32; prints one JSON line per file: [{"text","start","end"}] in seconds.
import fs from "node:fs";
import zlib from "node:zlib";

const [wasm, model, vad, lang, ...files] = process.argv.slice(2);
const env = { now: () => performance.now() / 1000 };
const { instance } = await WebAssembly.instantiate(fs.readFileSync(wasm), { env });
const x = instance.exports;
const mem = () => new Uint8Array(x.memory.buffer);
const put = (b) => {
  const p = x.tinyasr_alloc(b.length);
  mem().set(b, p);
  return [p, b.length];
};
const free = ([p, n]) => x.tinyasr_dealloc(p, n);
const cstr = (s) => put(Buffer.from(s + "\0"));
const str = (p) => {
  const m = mem();
  let e = p;
  while (m[e]) e++;
  return Buffer.from(m.subarray(p, e)).toString();
};

const err = put(Buffer.alloc(512));
const a = put(zlib.gunzipSync(fs.readFileSync(model)));
const v = put(zlib.gunzipSync(fs.readFileSync(vad)));
const m = x.tinyasr_load(a[0], a[1], v[0], v[1], err[0], err[1]);
if (!m) throw new Error(str(err[0]));
free(a);
free(v);
const l = cstr(lang);

const CHUNK = 16000 * 4;
for (const f of files) {
  // beam 1 = greedy: the default beam search loses whole sentences of fast speech (tinyasr issues #91, #92)
  const h = x.tinyasr_file_new(m, l[0], 1, err[0], err[1]);
  if (!h) throw new Error(str(err[0]));
  const words = [];
  const drain = () => {
    for (let r; (r = x.tinyasr_file_next(h)); ) words.push(...JSON.parse(str(r)));
  };
  const pcm = fs.readFileSync(f);
  for (let i = 0; i < pcm.length; i += CHUNK) {
    const c = put(pcm.subarray(i, i + CHUNK));
    x.tinyasr_file_push(h, c[0], c[1] / 4);
    free(c);
    drain();
  }
  x.tinyasr_file_finish(h);
  drain();
  x.tinyasr_file_free(h);
  console.log(JSON.stringify(words));
}
